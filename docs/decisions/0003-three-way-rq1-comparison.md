# ADR-0003 — Three-way RQ1 comparison: A, A+ and B

- Status: **Proposed** (requires human acceptance)
- Date: 2026-12-04. Revision 2, same day, after the owner's review of PR #4 (items 1–8). Revision 3, 2026-12-05, after the owner's review of revision 2 (safeguards 1–6).
- Decision owner: Human project owner
- Related: ADR-0002 (Proposed; numeric policy and the RQ1 scoring rule), `experiments/V-001/PLAN.md`, `tasks/BACKLOG.md` (V-004), `experiments/V-001/harness/README.md`, `experiments/V-001/analysis/analyze.py` (the executable form of sections 5–7)
- Owner input this ADR builds on:
  - 2026-12-04: the owner approved "in principle" a stronger C++ control as part of the eventual RQ1 pass/fail criteria, and asked for this ADR before any formal benchmark.
  - PR #4 review, same day: the owner approved the A / A+ / B strategy, B's rolling buffers and K2 fusion, and keeping A unchanged. The owner approved in principle rule 7.1, 24 timed calls per version per launch in a Williams design, an uncounted instrumentation-control variant before formal benchmarking, and deferring A++ as a supplementary experiment outside the gate. Eight changes were requested; revision 2 addressed them.
  - Review of revision 2 (2026-12-05): the owner approved in principle the paired, launch-stratified circular block bootstrap with six-block runs; the Bonferroni-adjusted 97.5 % intervals; keeping the historical 95 % rule; the revised schedule and launch rotation; the uncounted supplementary variant; deferring A++; and **adding Valgrind as a correctness-only CI dependency**. Six safeguards were requested before final merge and benchmark authorization; revision 3 addresses them. **This ADR stays Proposed until the owner's final authorization.**
- **No timing measurement has been taken.** Every number below is an input definition or an analytic prediction.

## Context

RQ1 asks whether a hand-tuned memory plan (version B: rolling buffers, fused stages) beats an optimized idiomatic staged program (version A) by enough to be worth automating. The PR #3 review identified a confound. Version A's runtime includes costs that are not the size or locality of its temporaries:

- `std::vector` value-initialization zero-fills every temporary, which the stages then overwrite;
- each call makes fresh large allocations, which page-fault on first touch;
- the counting allocator does a few integer updates per allocation.

If B is compared only with A, part of any speedup could come from skipping zero-fill rather than from the memory plan. ADR-0002's rule (B vs A) stays as recorded. This ADR adds a third implementation, A+, and specifies how it enters the scoring.

## Proposed decision

### 1. Three implementations per kernel

| | Memory plan | Temporary initialization | Allocations per call | Source |
|---|---|---|---|---|
| **A** | staged; every intermediate a full image (K1: `hs`; K2: `s1`, `s2`, `s3`, each freed after its last consumer) | value-initialized (zero-filled), as idiomatic `std::vector<float>(n)` code does | K1: 1, K2: 3 | `kernels_a.cpp`, **unchanged** from PR #3 |
| **A+** | identical to A: same stages, loop structure, row helpers, allocation and release points | **default-initialized**: no zero-fill; every element is written before it is read | K1: 1, K2: 3 | `kernels_aplus.cpp` |
| **B** | rolling buffers: K1 keeps k rows of `hs`, K2 keeps 3 rows of `s1`; K2 fuses the vertical blur, affine map and lane sums per output row | default-initialized, like A+ | K1: 1, K2: 1 | `kernels_b.cpp` |

A+ differs from A only in the allocator's `construct` (default- instead of value-initialization). A test checks this textually: `kernels_aplus.cpp` must equal `kernels_a.cpp` after renaming the kernel functions and the vector type. B uses the same default-initializing allocator as A+, so B vs A+ compares memory plans with initialization held equal.

**A++** (temporaries reused across calls, removing allocation and page-fault cost) is deferred, per the owner, as a future supplementary experiment. It is not part of the current scoring gate.

### 2. Fairness rules (all three versions)

1. **Numeric contract unchanged** (ADR-0002, PLAN.md section 4). Every output element is computed by the same sequence of rounded binary32 operations in A, A+ and B. Outputs must be bit-identical (any NaN matches any NaN).
2. **Shared code.** Per-row stage code comes from the same helpers in `v001.hpp`. B adds one fused K2 helper built from the same element-level operations; a self-test checks that it equals the unfused row-helper chain bitwise.
3. **Same build.** One compiler, one flag set (PLAN.md section 6) and one link for all three kernels. Each version is its own translation unit, and the driver is another, so no version can be inlined into the timing loop. No LTO or PGO.
4. **Same workload.** Same input image (SplitMix64, `seed`, `H`, `W`), same output buffers (allocated by the harness outside the timed region), same process.
5. **Plain portable C++20** for all three: no intrinsics, no `__restrict`, no threads (PLAN.md section 0).

### 3. Instrumentation controls

1. **Same accounting for all versions.** All temporaries go through the same counting allocator; A's value-initializing and A+/B's default-initializing allocators share the counting code. On every call, the measured peak must equal the analytic formula (section 8), no temporary may still be live, and the allocation count must match section 1.
2. **Uncounted instrumentation-control variant** (revision 2, owner item 8). `build.sh --uncounted` builds variant `uncounted`: the primary flags plus `-DV001_UNCOUNTED=1`, which compiles the counter updates out of the allocators. Its rows carry `build_variant=uncounted` and `na` in the accounting columns; output equivalence is still checked. It exists to bound the instrumentation cost: the ratio of uncounted to counted medians per version, measured in the same session. It is **supplementary evidence only**. It does not replace the counted builds, its rows never enter the gate (section 7), and the analysis script reports it separately.
3. **Poisoned allocation, correctness-only binary** (revision 2, owner item 4). `build.sh` links two binaries from the same object files:
   - `v001_harness` uses the C++ library's ordinary `operator new` and `delete`, and is the only binary that may time;
   - `v001_check` additionally links `poison_alloc.cpp`, which replaces the global allocation functions. Under `--poison` they fill every fresh temporary with `0xFF` bytes (a NaN pattern), so a read before write propagates NaN into a checked output. `v001_check` refuses `time`.

   Tests check that `v001_harness` defines no `operator new` and that its link uses `poison_none.o`. The kernel object files are identical in both binaries.
4. **Minor page faults** (`getrusage`) are recorded per call for every version.
5. **Sanitizer builds never time** (PR #3 review). Native and uncounted builds are reported separately and never scored.
6. **Independent uninitialized-memory validation** (revision 2, owner item 5). NaN poisoning is a heuristic. ASan and UBSan do not detect uninitialized reads. Neither is treated as exhaustive. `experiments/V-001/harness/memcheck.sh` runs Valgrind memcheck on the ordinary `v001_harness` binary over all versions:
   - 68 runs: `run --dump` for each version, and `compare`, at small, boundary, non-square and medium shapes, with NaN/Inf;
   - flags `--track-origins=yes`, error exit code, definite leaks counted as errors;
   - it fails on any use of an uninitialized value. Valgrind tracks definedness per bit through the computation; on 2026-12-04 it detected the uninitialized-read mutants of A+ and B without poisoning.

   MemorySanitizer is not feasible in this environment: clang 18's MSan runtime is not installed, and MSan would also need an MSan-instrumented C++ standard library. Valgrind 3.22.0 is present as a system tool. **CI (approved by the owner 2026-12-05, added in revision 3):** both CI jobs install Ubuntu's `valgrind` package. The test job sets `V001_REQUIRE_VALGRIND=1`, so the Valgrind test *fails* instead of skipping if Valgrind is missing. A separate `memcheck` job builds the primary harness and runs the full `memcheck.sh` (68 runs) on the g++ and clang++ `v001_harness`; any Memcheck error, or a missing Valgrind, fails the job. Valgrind does not support AVX-512, so it runs on baseline-ISA builds only.

### 4. Correctness requirements (before any timing)

Everything in PLAN.md section 5 applies to **each** of A, A+ and B, run on both `v001_check` (with poisoning) and `v001_harness` (without). Level 3 (A ≡ B) becomes **A ≡ A+ ≡ B**, checked:

- in full at every gate and report shape (S, M, L, N) and at all small and boundary shapes, by the harness's `compare` command (in-process, element by element, under the equivalence rule);
- inside every timing run, by an **untimed pre-check** before the first timed row. Every version's pre-check call must pass all of its validity checks (peak, live bytes and allocation count; revision 2, owner item 1), and all outputs must agree. Otherwise the run aborts with exit status 3 and writes no rows. The final outputs are compared again after the last call; a mismatch marks every row of the run `valid=0` with `invalid_reason=output_mismatch`.

Also required:
- the Valgrind memcheck run (section 3.6);
- the ring-schedule audit (`selftest`: every slot read by output row `y` holds input row `y + dy`, and a slot is overwritten only after the last output row that reads it);
- the boundary shapes (`k = H`, `k = W`, `r = 0`, non-square, the 4097 × 4097 large window);
- the source-level check that A+ equals A except for initialization.

### 5. Timing order and protocol for three versions

ABBA (PLAN.md section 6) balances order and first-order carry-over for two versions. For three versions, the proposed design (revision 2, owner item 7) is a **Williams design** for n = 3, with its six block orders arranged in this sequence:

`(A, A+, B)`, `(A+, B, A)`, `(B, A, A+)`, `(B, A+, A)`, `(A+, A, B)`, `(A, B, A+)`

- **Within blocks:** each version occupies each position twice per cycle, and each ordered pair of versions is adjacent twice per cycle.
- **Across block boundaries** (revision 2): the six orders are arranged so that the whole 18-call cycle, taken cyclically, has every ordered pair of different versions adjacent **exactly 3 times**, and no version ever follows itself. First-order carry-over is therefore balanced over the full call stream, not just within blocks. Over 24 timed blocks (72 calls) per launch, every ordered pair occurs 12 times (cyclically). Revision 1's arrangement was balanced only within blocks: its boundaries included A→A and B→B. This arrangement was found by exhaustive search over the 120 arrangements that keep `(A, A+, B)` first; 6 satisfy the condition, and the one used is the first found when enumerating permutations of revision 1's order. `selftest` and the tests check the property.
- **Launch rotation:** launch L's block b uses order `(b + L) mod 6`. Launches 0, 1 and 2 therefore start with A, A+ and B respectively, so no version is always the first call after process start.
- **Launch order across configurations:** pre-registered as launch-major. All configurations (kernel × shape × compiler) run launch 0 first, then all run launch 1, then launch 2, each pass in the same fixed configuration order. A configuration's three launches are thus spread over the session rather than adjacent, so slow drift is not confounded with launch index. The order is recorded in `commands.txt` (`experiments/V-001/results/README.md`).
- **Numbers:** 24 timed calls per version per launch (4 cycles), 3 warm-up blocks, 3 launches. The harness rejects three-version runs whose call count is not a multiple of 6, and the analysis refuses data that deviates from this schedule. Pinning, the timer, and comparisons within one session only are unchanged.
- **Remaining limits:** higher-order carry-over is not balanced. Three launches give only three process-level replicates.

### 6. Statistics (revision 2, owner item 2)

For each (kernel, shape, compiler) and each version pair (X, Y): `ρ(X/Y) = median(X) / median(Y)` over all timed calls of the three launches. Three ratios are reported: `ρ(B/A)` (historical comparison), `ρ(B/A+)` (memory plan with initialization held equal), `ρ(A+/A)` (initialization-and-allocation component).

**Selected method: paired, launch-stratified circular block bootstrap.** The resampling unit is a *measurement block*: one call of each version, adjacent in time, so the three versions stay paired. Within each launch (stratum), the 24 timed measurement blocks are resampled as 4 runs of 6 consecutive blocks (one schedule cycle), with circular wrap-around and uniformly drawn start positions. The resampled blocks of the three launches are pooled, the medians are recomputed, and the ratios formed. There are 10,000 resamples; the RNG is Python `random.Random`, seeded with the string `"20261202:<configuration>"`, with draws in the order coded in `analyze.py`.

Assumptions and reasons:
- **Pairing.** Versions measured in the same block share whatever slow state the machine is in (frequency, thermal, background load). Resampling whole blocks keeps that shared component inside each resample, so it cancels in the ratio instead of inflating its variance. A synthetic test (large shared block noise, stable within-block ratio) shows the paired interval more than 3 times narrower than the unpaired one.
- **Serial dependence.** Consecutive blocks may be correlated (drift, turbo and thermal state, cache and TLB state left by the previous call). Runs of 6 consecutive blocks keep dependence up to that range, and each run is one full schedule cycle, so a resample keeps the schedule's balance. Dependence longer than 6 blocks is not captured. With only 24 blocks per launch, the run length cannot be much longer without making the bootstrap degenerate (4 runs per launch).
- **Launches as strata.** Process-level effects (memory layout, page placement, frequency at start) differ between launches. Stratifying keeps each launch's share fixed. The per-launch median rule (section 7) separately requires every launch to agree.
- **Limits.** These are percentile intervals for a ratio of medians from 72 calls per version; they are approximate. The bootstrap treats the three launches as fixed, not as a sample of possible launches. The interval does not reflect between-session variation (cloud hosts differ). Results are claims about this host and session only.

The historical method is retained: ADR-0002's unpaired bootstrap (calls resampled within each (version, launch) stratum), used for the historical rule in section 7. It is reported alongside but is not the ADR-0003 method.

### 7. Proposed RQ1 acceptance criteria (revision 2, owner item 3)

**The historical rule is preserved verbatim** (ADR-0002 decision 3, the owner's 2026-12-03 decision). RQ1 succeeds only if at least one preselected kernel meets the runtime criterion for B vs A: the CI upper bound of `ρ(B/A)` ≤ 0.90, every launch's median ratio ≤ 0.90, at both M and L, with both clang++ 18 and g++ 13. The CI is ADR-0002's 95 % interval from its own (unpaired) bootstrap, evaluated on the A and B rows of the three-version runs. It is computed and **required** unchanged.

Added by this ADR, approved in principle by the owner as rule 7.1:

1. **For the same kernel, B must also meet the runtime criterion against both A and A+ under the selected method.** Both `ρ(B/A)` and `ρ(B/A+)` must have an upper decision bound ≤ 0.90 from the paired block bootstrap, with every launch's median ratio ≤ 0.90, at both gate shapes and with both primary compilers. The effect-size threshold, 0.90, is unchanged.
2. **Multiplicity treatment, pre-registered.**
   - Requiring B to beat A *and* A+, at M *and* L, with both compilers, and in every launch is an intersection-union rule. Each component must pass on its own, so these requirements need no correction.
   - Letting *either* K1 *or* K2 satisfy RQ1 is a union over two kernels. Without correction this inflates the chance of a false success up to about twice the per-kernel rate.
   - Treatment: **Bonferroni over the two kernels**, for rule 7.1. Each kernel is tested at α = 0.05 / 2. The decision interval is the two-sided 97.5 % percentile interval, [1.25 %, 98.75 %], and its upper bound must be ≤ 0.90.
   - Bonferroni is valid under any dependence between the kernels' results; with two kernels, Holm's procedure is identical. Only the confidence level changes; the 0.90 effect threshold does not.
   - The historical rule keeps its original 95 % interval (preserved, not re-derived). Because both rules are required, the overall gate is at least as strict as either.
3. **Kernel pass:** the historical rule and rule 7.1 (for A and A+) pass in all four of the kernel's gate configurations. **RQ1 success:** at least one kernel passes.
4. **Memory** is reported for B vs A and B vs A+. A+ has A's peak by construction (section 8). As under ADR-0002, the memory criterion alone does not make RQ1 a success.
5. **Not a success.**
   - *Inconclusive:* no kernel passes, and some decision interval of a non-passing kernel (paired 97.5 % for `ρ(B/A)` or `ρ(B/A+)`, or historical 95 % for `ρ(B/A)`) is wider than 0.10.
   - *Falsified:* no kernel passes, and none of those intervals is wider than 0.10.
   - **Gate classification vs statistical interpretation** (revision 3, owner safeguard 3). The labels above are the **gate classification**, kept as historically proposed; *falsified* in this sense means only "the RQ1 gate was not met, and every decision interval is at most 0.10 wide". It does **not** by itself show that the hypothesized improvement is absent. For example, a narrow interval such as [0.88, 0.93] fails the gate but is still compatible with a ≥ 10 % improvement.

     The analysis therefore reports, separately, a **statistical interpretation** for each comparison, each kernel and RQ1 as a whole:
     - each decision interval *meets* the threshold (upper bound ≤ 0.90), *excludes* it (lower bound > 0.90), or *straddles* it;
     - a kernel reads **improvement supported** if it passes the gate; **improvement excluded** if some required interval in one of its gate configurations lies wholly above 0.90, since then the kernel cannot meet the ≥ 10 % criterion everywhere; otherwise **undetermined**;
     - RQ1 reads *supported* if any kernel is supported, *excluded* only if every kernel is excluded, and *undetermined* otherwise.

     Reports must state both lines and must not call an *undetermined* reading a falsification of the hypothesis.
   - *Invalid:* any gate configuration contains a row with `valid=0`; no conclusion is drawn (PLAN.md section 7).
   - The analysis **refuses** input with integrity or schedule errors: wrong schema, sanitizer rows, mixed build ids for one compiler and variant, duplicate rows, missing launches or gate configurations, or any deviation from section 5's schedule.
   - **Input seed** (revision 3, owner safeguard 2): every timing row, in every configuration and with every compiler, must use the pre-registered input seed **1** (PLAN.md section 2). Any other seed, even a consistent one, is refused.
   - **Raw accounting is re-checked, not trusted** (revision 3, owner safeguard 1). For every row:
     - `expected_peak_temp_bytes` and `expected_temp_allocations` must equal the analytic formulas in `analyze.py`, which are independent of the harness and tested against `reference.py`;
     - in counted builds, the measured peak, live bytes and allocation count must be non-negative integers and must imply **exactly** the row's reasons: `peak_mismatch`, `temp_leak` and `alloc_count_mismatch`, plus `output_mismatch`, which must then cover the whole launch;
     - `valid=1` only with no reason, and `valid=0` only with at least one known reason;
     - uncounted rows must carry `na` in the measured fields and may report only `output_mismatch`;
     - minor faults must be non-negative integers; times must be positive and finite; the radius must fit the shape.

     Any inconsistency refuses the input. A consistent `valid=0` row makes the outcome *invalid*.
   - **Input hardening** (after the review of revision 3). The input is refused when:
     - the CSV is malformed (strict parsing, e.g. stray quotes; reported with file and line) or not ASCII;
     - a build id is not 16 lowercase hexadecimal digits, or a compiler label is not `clang X.Y.Z` or `gcc X.Y.Z`. Gate compilers are matched by parsed family and major version (clang 18, gcc 13), never by text prefix;
     - the analysis is given more than one CSV: the formal analysis takes exactly the one session CSV;
     - the rows are not in the order the harness and runner write them, checked on the file as read, before any regrouping: each configuration's launch must be one contiguous run in block and position order, launches must be launch-major (all launch 0, then 1, then 2), and every launch pass must list the configurations in the same order;
     - a derived median ratio is not finite and positive. Medians use an overflow-safe midpoint.
   - **Invalid runs are not scored.** If any gate configuration contains a `valid=0` row, the analysis computes no statistics at all: the gate outcome is *invalid*, and the historical rule and the statistical interpretation both report *no conclusion*. Only per-configuration diagnostics are reported (invalid row counts and reasons). An invalid supplementary run gets diagnostics only.
6. **Also reported, never scored:** `ρ(A+/A)` with its intervals; any case where A+ is slower than A (lower bound > 1), flagged as a control anomaly; regressions; the historical-rule result on its own; S, N and other radii; native and uncounted builds.
7. **Interpretation limits.** A B-over-A+ speedup is evidence that this hand-written memory plan helps on this host. It is not evidence that a compiler can find the plan; that is RQ2/RQ3. A speedup of B over A+ still includes B's fewer allocations and page faults, which are part of its memory plan, so it must not be described as purely cache locality.

### 8. Analytic memory comparison (predictions; measured and checked on every call)

Peak live temporary bytes from the PLAN.md section 3 formulas (`reference.k1_peak_temp_bytes`, `k2_peak_temp_bytes`). A+ equals A. The zero-filled column is what A writes before computing; A+ and B zero-fill nothing.

K1 (box filter), r = 2:

| Shape | A, A+ peak | B peak | B / A | A zero-filled per call |
|---|---|---|---|---|
| S 256×256 | 258,048 | 5,040 | 1.953 % | 258,048 |
| M 2048×2048 | 16,744,448 | 40,880 | 0.244 % | 16,744,448 |
| L 8192×8192 | 268,304,384 | 163,760 | 0.061 % | 268,304,384 |
| N 1999×3001 | 23,964,012 | 59,940 | 0.250 % | 23,964,012 |

K1 at M with other radii: r = 1: 16,760,832 vs 24,552 (0.146 %); r = 8: 16,646,144 vs 138,176 (0.830 %).

K2 (blur → affine → sum):

| Shape | A, A+ peak | B peak | B / A | A, A+ bytes allocated per call (`s1`+`s2`+`s3`) | A zero-filled per call |
|---|---|---|---|---|---|
| S | 518,160 | 3,048 | 0.588 % | 776,224 | 776,224 |
| M | 33,505,296 | 24,552 | 0.073 % | 50,249,760 | 50,249,760 |
| L | 536,674,320 | 98,280 | 0.018 % | 804,978,720 | 804,978,720 |
| N | 47,936,016 | 35,988 | 0.075 % | 71,892,028 | 71,892,028 |

Formulas: K1 A/A+ `4·H·(W−k+1)`, K1 B `4·k·(W−k+1)`; K2 A/A+ peak `4·(2H−2)·(W−2)`, K2 B `4·3·(W−2)`; K2 A/A+ total allocated `4·(H·(W−2) + 2·(H−2)·(W−2))`. B meets the 20 % memory criterion against both A and A+ at every shape by construction, as ADR-0002 already noted for A.

### 9. Pre-registration

The following are fixed **before** any formal measurement:
- the thresholds (10 % runtime with the CI and per-launch rules, 20 % memory) and the interval-width rule (0.10);
- the gate shapes (M, L) and compilers;
- the schedule (section 5);
- the statistical method, confidence levels, Bonferroni family, number of resamples and seed (sections 6–7).

The executable form is `experiments/V-001/analysis/analyze.py`, tested on synthetic data covering:
- success, failure and inconclusive results;
- missing launches, duplicates, mixed builds, invalid rows and schedule errors;
- inconsistent accounting fields, invalid numeric values and inconsistent seeds;
- intervals crossing or lying above 0.90.

Formal runs follow `experiments/V-001/run_formal.py` and `experiments/V-001/results/CHECKLIST.md` (revision 3, owner safeguard 6). The runner refuses to measure unless this ADR's status is Accepted and an owner authorization note is given. The commit at which the owner accepts this ADR identifies the pre-registered analysis. None of this may be changed in response to observed results. Any later change needs a new ADR that states which results had been seen at the time, and the analysis under the original rules is still reported alongside.

## Alternatives considered

- **Replace A with A+** (score only B vs A+). Rejected: it would discard the historical rule the owner set. Keeping both is stricter.
- **Control = the faster of A and A+ per configuration.** This is equivalent to rule 7.1 (B must beat both), but chosen after looking at data. Rejected in that form.
- **Unpaired bootstrap for everything** (ADR-0002's method). Kept only for the historical rule. It ignores the block pairing the schedule creates, so it is less efficient and less faithful to the design.
- **Paired i.i.d. block bootstrap (run length 1).** It ignores serial dependence between consecutive blocks. Rejected in favour of cycle-length runs.
- **Permutation test within blocks.** Exact for "no difference" but not for "at least 10 % faster", which is the pre-registered effect-size criterion. Not chosen.
- **No multiplicity correction across kernels.** Rejected: "K1 or K2" is a union and inflates false success.
- **Holm instead of Bonferroni.** Identical for a family of two.
- **Keep 21 calls with a partial Williams cycle.** Rejected in favour of 24 whole-cycle calls.
- **Poisoning in the allocator, or a global replacement in the timing binary** (revision 1). Replaced by the separate correctness binary, so formal timing uses the ordinary allocation functions.
- **MSan** for uninitialized reads. Not feasible here (no runtime, no instrumented C++ library). Valgrind memcheck is used instead.

## Consequences and risks

- The scoring becomes stricter: B must beat two controls, at a Bonferroni-adjusted level, and the historical rule must pass as well. A negative RQ1 is more likely, and that is an acceptable outcome.
- 24 calls per version instead of 21 lengthens each run by about 14 %.
- Poisoning detects only uninitialized reads that reach a checked output. Valgrind's bit-precise tracking covers the cases it runs. Neither covers code paths that no test exercises.
- Three translation units can differ in code alignment, which can move timings by a few percent on its own. Mitigations: two compilers, and reporting `ρ(A+/A)` (A and A+ have near-identical code, so it also bounds alignment noise). Not eliminated.
- The bootstrap captures dependence only up to 6 measurement blocks, within one session; between-host variation is not covered.
- A+ and B rely on "every element is written before it is read". Poison runs, Valgrind, and the textual A/A+ check guard this; any future kernel change must keep it.

## Validation

- `tests/test_v004_aplus_b.py`:
  - A+ textual equivalence to A, and A's source hash;
  - A ≡ A+ ≡ B ≡ reference on both binaries;
  - peaks and allocation counts;
  - the ring audit;
  - the schedule: within- and across-block balance, and launch rotation;
  - the pre-check abort;
  - the binary split;
  - the uncounted variant;
  - Valgrind memcheck on clean and mutated builds;
  - mutation tests.
- `tests/test_v004_analysis.py`: the analysis on synthetic data.

**No timing measurements have been taken; none may be taken for RQ1 until this ADR is accepted.**

## Open questions for the owner

1. Final acceptance of this ADR (revision 3) and authorization of the formal run. Revision 3 adds:
   - the accounting re-checks and the seed rule (section 7.5);
   - the separate statistical interpretation (section 7.5);
   - the Valgrind CI step (section 3.6);
   - the formal runner and checklist (section 9).
2. The falsified/inconclusive gate labels (agent proposal since ADR-0002): keep them as they are, now with the statistical interpretation reported alongside, or rename them?
