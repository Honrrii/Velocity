# Experiment V-001 plan: RQ1 headroom, kernels and numeric semantics

- Task: **V-002** (P0). Status: **Proposed**, draft for owner review. Nothing here is binding until the owner accepts it (and ADR-0002, which records the scoring and numeric rules).
- Date: 2026-12-02. Author: Claude Code (scheduled run). Revised 2026-12-03 after the owner's review of PR #2: the K1 divisor is rounded to binary32 (sections 1 and 4), and the RQ1 success rule requires a measured speedup (section 7).
- Serves: RQ1 in `docs/RESEARCH_MATRIX.md` section 5 ("Is there room to improve?"), with the owner's proposals of 2026-11-30 (`tasks/BACKLOG.md`, V-002).
- Executable specification: `experiments/V-001/reference.py`, a bit-exact pure-Python oracle, tested by `tests/test_v001_reference.py`. Where this text and the reference disagree, that is a bug to fix before any measurement.
- **No measurements have been taken.** Every number below is either an input definition or an analytic prediction from the formulas in the reference. None is a timing.

Labels follow the research matrix: **[C]** cited, **[L]** locally observed this session, **[H]** hypothesis or interpretation, **Proposed** = a design choice awaiting owner approval.

## 0. What RQ1 compares

For each kernel, two C++ implementations of **the same algorithm with the same per-element operation sequence**:

- **Version A (idiomatic, optimized):** straightforward staged code. Each stage writes a full intermediate image held in a `std::vector<float>`. Compiled with the optimization flags in section 6.
- **Version B (hand-tuned):** the same operations, restructured so that intermediates are kept only while still needed (a rolling ring buffer of rows) and stages are fused per row.

Rules for both versions (Proposed):

1. Plain portable C++20. No intrinsics, no inline assembly, no OpenMP, no threads. The only intended difference is the memory plan and loop structure, not instruction selection by hand.
2. Loops may be reordered, interchanged, split or fused freely **as long as the sequence of rounded operations that produces each output value is exactly the one specified in section 1**. (Example: computing a horizontal-sum row as `hs[x] = 0; for dx: for x: hs[x] += row[x+dx]` is allowed, because each `hs[x]` still sees `((0 + a0) + a1) + …`.)
3. Input and output buffers are allocated by the harness, outside the timed region. Temporaries are allocated by the kernel, inside the timed region, as a real program would.
4. Input, output and temporaries never alias. The harness asserts non-overlap.

## 1. Pipelines

All values are IEEE-754 binary32 (`float`). `H × W` is the input shape, row-major, no padding. "Valid" boundary handling: outputs are produced only where the whole stencil lies inside the input, so there is no boundary policy to disagree on.

### K1 — separable moving average (box filter), owner's first kernel

Parameter: radius `r ≥ 0`, window `k = 2r + 1`, requires `k ≤ H` and `k ≤ W`. Output shape `(H − k + 1) × (W − k + 1)`.

- Horizontal sums, for every input row `y` and `x < W − k + 1`: `hs[y][x] = (((0 + in[y][x]) + in[y][x+1]) + …) + in[y][x+k−1]`, left to right, starting from `+0.0f`.
- Vertical sums and normalization: `out[y][x] = ((((0 + hs[y][x]) + hs[y+1][x]) + …) + hs[y+k−1][x]) / (float)(k·k)`, top to bottom, then **one division** (not a multiplication by a rounded reciprocal). The divisor is `k·k` **converted to binary32** (round-to-nearest-even), exactly what `(float)(k·k)` does in C++. It is exact for `k ≤ 4096`. For `k ≥ 4097` (`r ≥ 2048`), `k·k > 2^24` and is generally rounded: for example `k = 4097` gives `k·k = 16,785,409`, which becomes `16,785,408.0f`. Compute `k·k` in a 64-bit integer before converting, because a 32-bit `int` overflows for `k ≥ 46,341`. The reference implements this as `k1_divisor`.
- Direct summation in both passes. The incremental running-sum ("add the entering value, subtract the leaving one") is a **different algorithm** with different rounding. It is excluded from RQ1 and may be a later variant with a tolerance.
- **A:** materializes `hs` for all `H` rows. **B:** ring buffer of `k` rows of `hs`; input row `y` occupies slot `y mod k`; a slot is overwritten only after the last output row that reads it.
- Primary parameter: **r = 2 (5 × 5 window)**. Also run r = 1 and r = 8 at shape M, reported but not used for the gate (section 7).

### K2 — separable 3 × 3 binomial blur → affine map → sum (proposed second kernel)

Output: one scalar `total`, plus the vector of per-row sums (exported by the harness for checking). Requires `H ≥ 3`, `W ≥ 3`. Inner shape `(H − 2) × (W − 2)`.

- `s1[y][x] = (in[y][x] + 2·in[y][x+1]) + in[y][x+2]` for all `H` rows. Multiplication by 2 is exact.
- `s2[y][x] = ((s1[y][x] + 2·s1[y+1][x]) + s1[y+2][x]) · 0.0625` (1/16, exact power-of-two scaling).
- `p[y][x] = (s2[y][x] · 1.5) + (−0.25)`, with **two roundings** (product, then sum). This statement is where FMA contraction would change results, which is why it is in the kernel.
- Row sum with **8 interleaved lanes**: element `x` goes to lane `x mod 8`; each lane starts at `+0.0f` and adds its elements in increasing `x`; lanes combine as `((l0 + l1) + (l2 + l3)) + ((l4 + l5) + (l6 + l7))`. This order is legal to vectorize 8-wide (or as 2 × 4-wide SSE) without reassociation.
- `total = (((0 + row[0]) + row[1]) + …) + row[H−3]`, sequential over rows.
- **A:** materializes `s1`, `s2`, `p` as full images and releases each one right after its last consumer, so its peak is `s1 + s2` live together. Releasing early is the conservative choice: it gives A the smallest peak an idiomatic staged program can have, so B's advantage is not inflated. **B:** ring buffer of 3 rows of `s1`; blur, affine map and lane sums fused per output row.

**Why K2 (rationale; Proposed).** It is the candidate already named in matrix section 6. It is expressible in C++, Rust and Halide, so later baselines (V-005, a possible Halide baseline) can compute the same values. It adds what K1 lacks: an affine map that exercises the FMA policy and a reduction that exercises the reduction-order policy. Alternatives considered: a 1-D pointwise chain with a reduction (rejected because it has no stencil, so it does not test the rolling-buffer question), and a column-sum after a pointwise map (rejected because it removes the temporary entirely and has no reuse window).

**Honest note on the memory criterion [H].** The agent note on the backlog asked for a second kernel whose memory outcome is not settled by construction. This plan does not achieve that. For K2, as for K1, B's peak temporary is a fixed number of rows, so the memory criterion is met analytically (section 3). I did not find a natural fusion-based kernel where it is not. Under any fixed pair of implementations, peak temporary bytes are a design property, computable before running. Runtime is therefore the informative RQ1 measurement. The owner settled how scoring treats this on 2026-12-03: memory savings are reported for both kernels, and success requires the runtime criterion on at least one kernel (section 7).

## 2. Input generation

- Generator: **SplitMix64** (Steele, Lea & Flood 2014). State `s` starts at the seed; each step: `s += 0x9E3779B97F4A7C15`, `z = s`, `z = (z ^ (z >> 30)) · 0xBF58476D1CE4E5B9`, `z = (z ^ (z >> 27)) · 0x94D049BB133111EB`, output `z ^ (z >> 31)`, all modulo 2^64. **[C]** The constants and the test vector for seed 1234567 (first five outputs 6457827717110365317, 3203168211198807973, 9817491932198370423, 4593380528125082431, 16408922859458223821) match Rosetta Code's "Pseudo-random numbers/Splitmix64" task (P1). **[L]** `reference.py` reproduces that vector (test `test_splitmix64_reference_vector`).
- Value mapping: `v = (z >> 40) · 2^−24`, the top 24 bits as a fraction. Every value is an integer multiple of 2^−24 in `[0, 1)` and **exactly representable in binary32**, so C++, Rust, Halide and Python all start from bit-identical inputs. (This differs from Rosetta Code's `z / 2^64` mapping on purpose; that mapping is not exact in binary32.)
- Fill order: row-major, one generator stream per image, row 0 first.
- Seeds: **1** for timing; **1, 2, 3** for correctness checks. Golden values for seed 1 are pinned in `tests/test_v001_reference.py` so the C++ harness (V-003) can check its generator first.
- Inputs used for timing are finite and non-negative. NaN and ±Inf appear only in the correctness tests of section 5.

## 3. Shapes

| ID | H × W | Purpose | One input image |
|---|---|---|---|
| S | 256 × 256 | cache-resident; overhead check | 262,144 B |
| M | 2048 × 2048 | gate shape 1 | 16,777,216 B |
| L | 8192 × 8192 | gate shape 2 (large; exceeds typical desktop LLCs) | 268,435,456 B |
| N | 1999 × 3001 | odd, non-power-of-two; exercises vector remainders and stride aliasing | 23,995,996 B |

The gate uses **M and L** (section 7); S and N are reported. Shapes are fixed here, before any run, so they cannot be chosen after seeing results.

**Predicted peak live temporary bytes** (analytic, from `k1_peak_temp_bytes` / `k2_peak_temp_bytes` in the reference; K1 at r = 2):

| Shape | K1 A | K1 B | K1 reduction | K2 A | K2 B | K2 reduction |
|---|---|---|---|---|---|---|
| S | 258,048 | 5,040 | 98.05 % | 518,160 | 3,048 | 99.41 % |
| M | 16,744,448 | 40,880 | 99.76 % | 33,505,296 | 24,552 | 99.93 % |
| L | 268,304,384 | 163,760 | 99.94 % | 536,674,320 | 98,280 | 99.98 % |
| N | 23,964,012 | 59,940 | 99.75 % | 47,936,016 | 35,988 | 99.93 % |

Formulas: K1 A = `4·H·(W−k+1)`, K1 B = `4·k·(W−k+1)`; K2 A = `4·(2H−2)·(W−2)`, K2 B = `4·3·(W−2)`. These are predictions; section 6 requires measuring them.

Host memory needed at L: K1 A ≈ input + temporary + output ≈ 0.8 GB; K2 A ≈ input + `s1` + `s2` ≈ 0.8 GB. The current cloud session has about 8 GB **[L]**.

## 4. Floating-point semantics

Proposed numeric policy (recorded as ADR-0002, status *Proposed*):

1. IEEE-754 binary32 for every stored and computed value; round-to-nearest-even; default MXCSR (no flush-to-zero, no denormals-are-zero).
2. **No FMA contraction**: C++ is compiled with `-ffp-contract=off` (clang's default for C++ allows contraction within an expression, so the flag is required **[K]**). Rust does not contract unless `mul_add` is called (matrix 3.3, **[K]**).
3. **No fast-math** of any kind (`-fno-fast-math`; no `-ffast-math`, `-Ofast`, `-fassociative-math`, `-freciprocal-math`). No reassociation, no reciprocal substitution.
4. **Fixed operation order** per output value, exactly as in section 1, including the starting `+0.0f` of every sum.
   - **Every operand is a binary32 value.** Literal constants (2, 1/16, 1.5, −0.25) are exactly representable. Integers converted to floating point, such as the K1 divisor `k·k`, are rounded to binary32 **before** they are used, never kept in a wider format. (Fixed 2026-12-03: the reference previously divided by the unrounded binary64 `k·k`, which differs by one ulp for `k = 4097` on an all-ones image; regression tests `test_large_window_*`.)
5. With 1–4, versions A and B perform identical rounded operations, so their outputs must be **bit-identical**. Equivalence rule: equal 32-bit patterns, except that any NaN matches any NaN (NaN payloads may legitimately differ when a compiler commutes operands). `+0.0` and `−0.0` are different.
6. Overflow: impossible for timing inputs. K1 sums at most `k²` values below 1. The K2 total is bounded by about `1.25·(H−2)(W−2)`, at most about 8.4 × 10^7 at L, far below the binary32 maximum.
7. Accuracy is **not** a goal of K2's reduction. At L, the sequential row accumulation loses precision (first-order relative bound about `(⌈(W−2)/8⌉ + 3 + (H−2))·2^−24`, roughly 5.5 × 10^−4). That is acceptable because equivalence is bitwise and the kernel is a workload, not a numerical method. A more accurate order would be a different kernel.

**Why the Python oracle is bit-exact [C].** `reference.py` computes each operation in binary64 and rounds once to binary32. Double rounding gives the correctly rounded result for addition when the wider format has at least `2p + 1` significand bits, and for multiplication and division at least `2p` (Martin-Dorel, Melquiond & Muller, BIT 2013, attributing the conditions to Figueroa; P2). Binary64 has 53 ≥ 2·24 + 1 bits. The reference never uses square root or FMA.

## 5. Correctness oracle

Every check below must pass before any timing is recorded. A failure makes the run **invalid**, not a negative result.

1. **Generator check.** The harness's first values for seed 1 equal the golden values in `tests/test_v001_reference.py`.
2. **Full bit-exact check at small shapes.** For shapes 9 × 9, 12 × 17, 23 × 31, 31 × 8 and 64 × 64, seeds 1–3, all radii that fit (K1), A and B outputs equal `reference.py` under the equivalence rule. The harness writes outputs as hexadecimal bit patterns; a short Python script compares them.
3. **A ≡ B at every shape.** A and B outputs are compared under the equivalence rule at S, M, L and N, every run.
4. **Sampled reference check at every shape.** K1: 1,000 positions drawn with SplitMix64 seed `0xC0FFEE` (`y = z mod H_out`, `x = (z >> 32) mod W_out`), each compared with `k1_element`. K2: 64 rows drawn the same way (`y = z mod (H−2)`), each compared with `k2_row`. The total is recomputed with `k2_total` from the harness's exported row sums and must match bitwise.
5. **Special values.** At a small shape, inject a NaN and a +Inf. A and B must match, and NaN/Inf must appear exactly at the outputs whose windows cover them (mirrors `test_nan_and_inf_propagate_identically`).
6. **Sanity against binary64.** The reference stays within a first-order rounding bound of a binary64 computation (tests `test_within_rounding_bound_of_binary64*`). This guards against A and B being identically wrong.
7. **Flag audit.** Version A and B object files are built with identical flags. The build log is kept.

## 6. Measurement requirements

These extend `docs/BENCHMARK_PROTOCOL.md`; nothing here relaxes it.

**Environment record (every run).** `lscpu`, kernel version, compiler versions, full build commands, CPU governor (or "not exposed", as in the current container **[L]**), core pinning, memory. **[L]** Cloud sessions are not on stable hardware: the 2026-11-25 probe ran on an "Intel Xeon @ 2.30 GHz", and this session's container reports an "Intel(R) Xeon(R) Processor @ 2.10GHz" (2 vCPU, L2 4 MiB per core, L3 260 MiB, AVX-512). Therefore **A and B are compared only within one session**, never across sessions, and absolute times are not compared between machines.

**Builds (Proposed).** Primary: `clang++` 18.1.3 and `g++` 13.3.0 with `-std=c++20 -O3 -ffp-contract=off -fno-fast-math` (baseline x86-64 ISA). Secondary, reported only: the same plus `-march=native`. A and B always use identical flags and compiler.

**Timing.** Single-threaded, pinned with `taskset -c 1`. Timer `std::chrono::steady_clock` around one kernel call. Input is generated and output allocated once per process, outside the timed region. Per (kernel, shape, compiler): **3 separate process launches**; in each, 3 warm-up calls per version, then **21 timed calls per version** in ABBA-interleaved order to cancel drift. Raw per-call times are written to CSV and committed with the run.

**Memory.**
- *Peak live temporary bytes (primary).* Kernels allocate temporaries through a counting allocator (a custom `std::vector` allocator in the harness) that records current and peak bytes. The measured peak must **equal** the section 3 formula; a mismatch makes the run invalid.
- *Process peak RSS (secondary).* `getrusage(RUSAGE_SELF).ru_maxrss`, from separate processes per version, because RSS is coarse and includes input and output. Minor page faults (`ru_minflt`) per call are recorded as well, because a fresh large temporary in A is page-faulted on each call and that cost should be visible, not hidden.

**Statistics (Proposed noise criterion).**
- Per (kernel, shape, compiler): the ratio of medians `ρ = median(B) / median(A)` over all 63 timed calls per version.
- 95 % confidence interval for `ρ` by percentile bootstrap: 10,000 resamples, resampling calls within each (version, launch) stratum, bootstrap seed 20261202.
- "**≥ 10 % less runtime, beyond noise**" means the CI upper bound is ≤ 0.90 **and** each launch's own median ratio is ≤ 0.90.
- "**B is slower**" (a regression; always reported) means the CI lower bound is > 1.00.
- **Inconclusive** if the CI is wider than 0.10. An inconclusive result is not a pass. Re-run on a quieter machine, or report as inconclusive.
- Also reported: median, interquartile range and min of each version's times, compile time (separately), and the S and N shapes and K1 radii 1 and 8 at M.

## 7. Failure criteria

**Run validity.** A run is invalid (no conclusion drawn) if any section 5 check fails, a measured peak differs from its formula, or A and B were built differently.

**Per kernel, per the owner's proposed thresholds (2026-11-30; proposed decision thresholds, not measured results):**
- *Memory criterion:* B's measured peak live temporary bytes are ≥ 20 % below A's. By section 3, this is predicted to hold for both kernels at every shape.
- *Runtime criterion:* the section 6 "≥ 10 % less runtime, beyond noise" holds at **both** gate shapes M and L, with **both** primary compilers. Requiring both shapes and both compilers is a Proposed conservative choice: a result that holds for only one compiler would be evidence about that compiler's code generation, not about the temporary.

**RQ1 outcome (owner decision, 2026-12-03, PR #2 review).** This replaces the earlier proposal of 2026-11-30, under which RQ1 passed if at least two kernels met the memory criterion *or* the runtime criterion. Both kernels meet the memory criterion by construction (section 1, honest note), so under that rule RQ1 could pass even if both versions B ran slower.
- **RQ1 succeeds only if at least one preselected kernel (K1 or K2) meets the runtime criterion**, that is, at least 10 % lower runtime beyond measurement noise as defined in section 6.
- *Memory:* the memory criterion is measured and **reported for both kernels**, but meeting it does not by itself make RQ1 a success.
- *Not a success:* no kernel meets the runtime criterion. Proposed reporting detail (agent, not part of the owner's decision): call RQ1 **falsified** when every kernel's runtime result is conclusive and none passes, and **inconclusive** when a non-passing kernel has any (shape, compiler) result with a CI wider than 0.10. Inconclusive is not a pass.
- *Always reported:* every regression (B slower), every inconclusive result, and the S, N and secondary-flag results, whether or not they help.

## 8. Complexity, ownership and aliasing

- K1: A and B both do `O(H·W·k)` additions. A's temporary is `O(H·W)` floats, B's `O(k·W)`. K2: both do `O(H·W)` work. A's temporaries are `O(H·W)`, B's `O(W)`.
- Ownership: the harness owns input and output. Each kernel exclusively owns its temporaries and frees them before returning. Nothing is shared between calls.
- Aliasing: input, output and temporaries are pairwise disjoint, and the harness asserts it. B's ring slot for input row `y` is overwritten only by row `y + k` (K1) or `y + 3` (K2), after every output row that reads row `y` is complete. `reference.py` implements exactly this schedule, and the bit-identity tests confirm it on small shapes.
- Failure cases to expect: the ring buffer adds index arithmetic (`mod k`) that may cost more than it saves when the temporary already fits in cache (shape S). At L, A pays page faults for a fresh 256 MiB temporary per call, which may dominate its time; this is a real cost of the idiomatic code, but it is allocator-dependent and is reported via `ru_minflt`.
- Attribution (added 2026-12-04, owner review of PR #3): a B-over-A speedup can come from avoided zero-initialization of the temporaries, fewer allocations and page faults, and the counting allocator's per-allocation bookkeeping, as well as from cache locality. A result is therefore not to be attributed solely to memory planning. A stronger C++ control that keeps A's full-image plan without redundant initialization is a backlog item for owner triage (`tasks/BACKLOG.md`). This adds no scoring rule and changes no numeric rule.

## 8a. Addendum (2026-12-04): version A+ and the three-way comparison (ADR-0003, Proposed)

This addendum does not change sections 1–8; it records what ADR-0003 proposes on top of them, pending owner acceptance.

- **A+** is version A with temporaries default-initialized instead of zero-filled. Same stages, loops, helpers and allocation points; same operation order and therefore bit-identical outputs. It isolates the cost of zero-filling.
- **B** is implemented as section 1 specifies: K1 keeps a ring of k rows of horizontal sums; K2 keeps 3 rows of `s1` and fuses blur, affine map and lane sums per output row. B uses the same default-initializing allocator as A+.
- Level 3 of section 5 becomes **A ≡ A+ ≡ B**, checked element by element in-process (`v001_harness compare`) and inside every timing run. Correctness runs also use poisoned allocations (correctness-only binary `v001_check`) and Valgrind memcheck to expose uninitialized reads.
- For three versions, the call order is a Williams design (6 block orders), arranged so carry-over is balanced across block boundaries too and rotated by launch, with **24** timed calls per version instead of 21, so that whole cycles are balanced.
- Proposed scoring: the historical rule (section 7; ADR-0002, its own bootstrap and 95 % interval) is kept and required. In addition, B must meet the same runtime criterion against A and A+ on the same kernel, using a paired, launch-stratified circular block bootstrap with a Bonferroni adjustment over the two kernels (97.5 % interval). The thresholds, gate shapes and compilers are unchanged. All of this is fixed before any measurement, in `experiments/V-001/analysis/analyze.py`.
- **No timing measurements have been taken**, and none may be taken for RQ1 before the owner accepts ADR-0003.

## 9. What this plan does not do

- No C++ code (V-003 builds the harness and A; V-004 adds B). No Rust (V-005), no Halide or Futhark (new dependencies, need owner approval).
- No timing, and no claim about which version is faster.
- No change to RQ2 or RQ3.

## Sources

- **[P1]** Rosetta Code, "Pseudo-random numbers/Splitmix64" (task text with constants and the seed-1234567 test vector). Accessed 2026-12-02. <https://rosettacode.org/wiki/Pseudo-random_numbers/Splitmix64>
- **[P2]** É. Martin-Dorel, G. Melquiond, J.-M. Muller. "Some issues related to double rounding." *BIT Numerical Mathematics* 53(4):897–924, 2013. Accessed 2026-12-02. <https://core.ac.uk/download/52311178.pdf>
- SplitMix64's origin, G. L. Steele Jr., D. Lea, C. H. Flood, "Fast splittable pseudorandom number generators", OOPSLA 2014, is background **[K]**; the paper itself was not read this session.
