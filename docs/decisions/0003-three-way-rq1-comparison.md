# ADR-0003 — Three-way RQ1 comparison: A, A+ and B

- Status: **Proposed** (requires human acceptance)
- Date: 2026-12-04
- Decision owner: Human project owner
- Related: ADR-0002 (Proposed; numeric policy and the RQ1 scoring rule), `experiments/V-001/PLAN.md`, `tasks/BACKLOG.md` (V-004 and the 2026-12-04 stronger-control item), `experiments/V-001/harness/README.md`
- Owner input this ADR builds on: on 2026-12-04 the owner approved "in principle" a stronger C++ control as part of the eventual RQ1 pass/fail criteria, and asked for this ADR before any formal benchmark. **No timing measurement has been taken.** Every number below is an input definition or an analytic prediction.

## Context

RQ1 asks whether a hand-tuned memory plan (version B: rolling buffers, fused stages) beats an optimized idiomatic staged program (version A) by enough to be worth automating. The PR #3 review identified a confound. Version A's runtime includes costs that are not the size or locality of its temporaries:

- `std::vector` value-initialization zero-fills every temporary, which the stages then overwrite;
- each call makes fresh large allocations, which page-fault on first touch;
- the counting allocator does a few integer updates per allocation.

If B is compared only with A, part of any speedup could come from skipping zero-fill rather than from the memory plan. ADR-0002's rule (B vs A) stays as recorded. This ADR proposes a third implementation, A+, and how it enters the scoring.

## Proposed decision

### 1. Three implementations per kernel

| | Memory plan | Temporary initialization | Allocations per call | Source |
|---|---|---|---|---|
| **A** | staged; every intermediate a full image (K1: `hs`; K2: `s1`, `s2`, `s3`, each freed after its last consumer) | value-initialized (zero-filled), as idiomatic `std::vector<float>(n)` code does | K1: 1, K2: 3 | `kernels_a.cpp`, **unchanged** from PR #3 |
| **A+** | identical to A: same stages, same loop structure, same row helpers, same allocation and release points | **default-initialized**: no zero-fill; every element is written before it is read | K1: 1, K2: 3 | `kernels_aplus.cpp` |
| **B** | rolling buffers: K1 keeps k rows of `hs`, K2 keeps 3 rows of `s1`; K2 fuses the vertical blur, affine map and lane sums per output row | default-initialized, like A+ | K1: 1, K2: 1 | `kernels_b.cpp` |

A+ differs from A **only** in the allocator's `construct` (default- instead of value-initialization). A test checks this textually: `kernels_aplus.cpp` must equal `kernels_a.cpp` after renaming the kernel functions and the vector type. B uses the same default-initializing allocator as A+, so B vs A+ compares memory plans with initialization held equal.

Not part of this decision: reusing temporaries across calls, which would remove page-fault and allocation cost too. That would be a further control (A++) and changes what "a call" means. It is listed as an open option below.

### 2. Fairness rules (all three versions)

1. **Numeric contract unchanged** (ADR-0002, PLAN.md section 4). Every output element is computed by the same sequence of rounded binary32 operations in A, A+ and B. Outputs must be bit-identical (any NaN matches any NaN).
2. **Shared code.** Per-row stage code comes from the same helpers in `v001.hpp`. B adds one fused K2 helper built from the same element-level operations; a self-test checks that it equals the unfused row-helper chain bitwise.
3. **Same build.** One compiler, one flag set (PLAN.md section 6) and one link for all three kernels. Each version is its own translation unit, and the driver is another, so no version can be inlined into the timing loop. No LTO or PGO.
4. **Same workload.** Same input image (SplitMix64, `seed`, `H`, `W`), same output buffers (allocated by the harness outside the timed region), same process.
5. **Plain portable C++20** for all three: no intrinsics, no `__restrict`, no threads (PLAN.md section 0).

### 3. Instrumentation controls

1. **Same accounting for all versions.** All temporaries go through the same counting allocator; A's value-initializing and A+/B's default-initializing allocators share the counting code. The measured peak must equal the analytic formula (section 6) on every call. Allocation counts per call are recorded and must match the table above.
2. **The instrumentation cost differs by allocation count** (A, A+: 3 for K2; B: 1). This per-call constant is reported, not hidden. Proposed follow-up, report only: an "uncounted" build variant that compiles the counters out, to bound their cost. Its rows cannot validate peaks, so they are never scored.
3. **Poisoned allocation, correctness runs only.** `run --poison` and `compare --poison` fill every fresh temporary with `0xFF` bytes (a NaN pattern) before the kernel sees it. Any read of a not-yet-written element would then propagate NaN into an output and fail the bit-exact checks. This is the uninitialized-read detector for A+ and B. Neither MSan nor Valgrind is available in this environment. `time` refuses `--poison`.
4. **Minor page faults** (`getrusage`) are recorded per call for every version.
5. **Sanitizer builds never time** (PR #3 review item 1). Native builds are reported separately and never scored.

### 4. Correctness requirements (before any timing)

Everything in PLAN.md section 5 applies to **each** of A, A+ and B. Level 3 (A ≡ B) becomes **A ≡ A+ ≡ B**, checked:

- in full at every gate and report shape (S, M, L, N) and at all small shapes, by the harness's `compare` command (in-process, element by element, under the equivalence rule);
- again inside every timing run: an untimed equivalence call of every version runs before the first timed row. The run aborts with no rows if any output differs, and the final outputs are compared again after the last call. A mismatch marks every row of the run `valid=0` with `invalid_reason=output_mismatch`.

Added for this ADR: the poison runs (section 3.3); the ring-schedule audit (`selftest`: every slot read by output row `y` holds input row `y + dy`, and a slot is overwritten only after the last output row that reads it); boundary shapes (`k = H`, `k = W`, `r = 0`, non-square, the 4097 × 4097 large window); and a source-level check that A+ equals A except for initialization.

### 5. Timing order and protocol for three versions

ABBA (PLAN.md section 6) balances order and first-order carry-over for two versions. For three, the proposed design is a **Williams design** for n = 3. It cycles through six blocks:

`(A, A+, B)`, `(A+, B, A)`, `(B, A, A+)`, `(B, A+, A)`, `(A, B, A+)`, `(A+, A, B)`

Each version occupies each position in a block twice, and each ordered pair of versions is adjacent within a block exactly twice per cycle. Balance needs whole cycles, so **the proposed number of timed calls per version is 24** (4 cycles) instead of PLAN.md's 21. The harness rejects three-version timing runs whose call count is not a multiple of 6. Warm-up stays at 3 blocks and launches at 3. Pinning, timer, and A/B comparisons within one session only are unchanged. Carry-over across block boundaries is not balanced; it is reported as a limitation.

### 6. Statistics

For each (kernel, shape, compiler) and each version pair (X, Y), compute `ρ(X/Y) = median(X) / median(Y)` over all timed calls. The 95 % CI comes from a percentile bootstrap with 10,000 resamples, resampling calls within each (version, launch) stratum, bootstrap seed 20261202. This is ADR-0002 and PLAN.md section 6 applied pairwise, with no change to method, thresholds or seed. Three ratios are reported:

- `ρ(B/A)`: the historical comparison;
- `ρ(B/A+)`: the memory plan with initialization held equal;
- `ρ(A+/A)`: the initialization-and-allocation component.

No multiple-comparison correction is applied, because the decision rule below requires *both* B comparisons to pass (an intersection-union test, which needs no correction). This is stated so it is not added after the fact.

### 7. Proposed RQ1 acceptance criteria

The historical rule is preserved verbatim. ADR-0002 decision 3, the owner's 2026-12-03 decision: RQ1 succeeds only if at least one preselected kernel meets the runtime criterion for B vs A (CI upper bound of `ρ(B/A)` ≤ 0.90, every launch's median ratio ≤ 0.90, at both M and L, with both clang++ 18 and g++ 13).

Proposed addition (agent proposal on the owner's in-principle approval):

1. **RQ1 succeeds only if, for at least one preselected kernel, B meets the runtime criterion against both A and A+.** Both `ρ(B/A)` and `ρ(B/A+)` must satisfy the ADR-0002 runtime criterion (same 0.90 threshold, same CI and per-launch rule, both gate shapes, both primary compilers), on the same kernel.
2. **Memory** is reported for B vs A and B vs A+. A+ has A's peak by construction (section 8). As under ADR-0002, the memory criterion alone does not make RQ1 a success.
3. **Not a success** when no kernel passes rule 1. Following the ADR-0002 proposal, it is reported as *falsified* when every relevant result is conclusive, or *inconclusive* when a non-passing kernel has any `ρ(B/A)` or `ρ(B/A+)` CI wider than 0.10.
4. **Also reported, never scored:** `ρ(A+/A)` with its CI; any case where A+ is slower than A (CI lower bound > 1), which is flagged as a control anomaly to investigate, not a reason to drop A+; regressions; S, N, other radii, native builds.
5. **Interpretation limits.** A B-over-A+ speedup is evidence that this hand-written memory plan helps on this host. It is not evidence that a compiler can find the plan; that is RQ2/RQ3. A speedup of B over A+ still includes B's fewer allocations and page faults, which are part of its memory plan. It must not be described as purely cache locality.

### 8. Analytic memory comparison (predictions, not measurements)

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

The thresholds (10 % runtime with the CI rule, 20 % memory), gate shapes (M, L), compilers, statistics, seed and the call schedule above are fixed **before** any formal measurement. They must not be changed in response to observed results. Any later change needs a new ADR that states which results had been seen at the time, and the analysis under the original rules is still reported alongside.

## Alternatives considered

- **Replace A with A+** (score only B vs A+). Rejected: it would discard the historical rule the owner set. Keeping both is stricter.
- **Control = the faster of A and A+ per configuration.** This is equivalent to rule 7.1 (B must beat both) but chosen after looking at data. Rejected in that form.
- **A+ with buffers reused across calls (A++).** Removes page-fault and allocation costs too, but changes the program model (state carried between calls). Left as an open option for the owner.
- **Keep 21 calls with a partial Williams cycle.** Leaves 3 of 6 sequences over-represented. Rejected in favour of 24.
- **Detect uninitialized reads with MSan or Valgrind.** Not available here (MSan needs an instrumented C++ library; Valgrind is not installed and would be a new dependency). The poison method is used instead; its limits are in Consequences.

## Consequences and risks

- The scoring becomes stricter: B must beat two controls. A negative RQ1 is more likely, and that is an acceptable outcome.
- 24 calls per version instead of 21 lengthens each run by about 14 %.
- The poison check only detects uninitialized reads that change a checked output. A read whose value is later overwritten or masked would escape it. All kernels here propagate NaN through `+` and `*`, so a read that reaches an output is detected.
- Three translation units can differ in code alignment, and alignment can move timings by a few percent on its own. Mitigations: two compilers, and reporting `ρ(A+/A)` (A and A+ have near-identical code, so it also bounds alignment noise). Not eliminated.
- A+ and B rely on "every element is written before it is read". Poison runs and the textual A/A+ check guard this; a future kernel change must keep it.

## Validation

`tests/test_v004_aplus_b.py` checks: A+ textual equivalence to A; A ≡ A+ ≡ B ≡ reference at all small shapes and radii, and sampled plus `compare` at S and N; poison runs; allocation counts; peak formulas against the Python oracle; the ring-schedule audit; the Williams order; three-version CSV validity and the `output_mismatch` path. Mutation checks (scratch copies) are recorded in the PR. **No timing measurements have been taken; none may be taken for RQ1 until this ADR is accepted.**

## Open questions for the owner

1. Accept rule 7.1 (B must beat both A and A+ on the same kernel), or score B vs A+ only?
2. Accept 24 timed calls per version for three-version runs?
3. Should A++ (temporaries reused across calls) be added as a reported-only control?
4. Should the "uncounted" instrumentation-cost variant (section 3.2) be built before the first formal run?
