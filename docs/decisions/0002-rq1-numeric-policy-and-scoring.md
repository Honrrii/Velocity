# ADR-0002 — Numeric policy and RQ1 go/no-go scoring for experiment V-001

- Status: **Proposed** (requires human acceptance)
- Date: 2026-12-02 (revised 2026-12-03 with the owner's scoring decision from the PR #2 review)
- Decision owner: Human project owner
- Related: ADR-0001 (Proposed); `experiments/V-001/PLAN.md` (task V-002); `docs/RESEARCH_MATRIX.md` RQ1

## Context

RQ1 asks whether a hand-tuned version of a kernel beats an optimized idiomatic version enough to be worth automating. The owner proposed thresholds on 2026-11-30 (backlog V-002). The backlog notes that, if the thresholds become binding scoring rules, they must be recorded in an ADR. CLAUDE.md requires an ADR and explicit approval for benchmark-scoring decisions. The comparison is meaningful only if both versions compute the same values, so the numeric policy belongs in the same decision.

## Proposed decision

1. **Numeric policy for V-001 kernels:** IEEE-754 binary32; round-to-nearest-even; no FTZ/DAZ; no FMA contraction (`-ffp-contract=off`); no fast-math; a fixed per-output operation order, as specified in PLAN.md section 1 and executable in `experiments/V-001/reference.py`. Every operand is a binary32 value: integers converted to floating point (the K1 divisor `k·k`) are rounded to binary32 first, as C++'s `(float)` conversion does. Under this policy, versions A and B must be **bit-identical** (any NaN matches any NaN; ±0 are distinct). An equivalence failure invalidates a run.
2. **Scoring (owner's thresholds, with the noise rule made precise):** a kernel meets the *memory* criterion if B's measured peak live temporary bytes are ≥ 20 % below A's. It meets the *runtime* criterion if the 95 % bootstrap CI upper bound of `median(B)/median(A)` is ≤ 0.90, every launch's median ratio is also ≤ 0.90, and this holds at both gate shapes (M, L) with both primary compilers (clang++ 18, g++ 13). The full protocol is in PLAN.md section 6.
3. **RQ1 succeeds only if at least one preselected kernel (K1 or K2) meets the runtime criterion** (owner decision, 2026-12-03). Memory savings are measured and reported for both kernels, but the memory criterion alone does not make RQ1 a success. If no kernel meets the runtime criterion, RQ1 is not a success: it is reported as falsified, or as inconclusive if a non-passing kernel's result was too noisy (PLAN.md section 7; this falsified/inconclusive split is an agent proposal). All metrics, regressions and inconclusive results are reported for every kernel regardless.

## Owner decision on the scoring rule (2026-12-03)

The 2026-11-30 proposal passed RQ1 if at least two kernels met the memory criterion *or* the runtime criterion. Both preselected kernels meet the memory criterion analytically, so that rule could pass RQ1 even if both hand-tuned versions ran slower. In the PR #2 review the owner chose to report memory savings for both kernels and to require at least 10 % lower runtime, beyond measurement noise, on at least one kernel (option (b) of the draft). Decision 3 above records this. The ADR as a whole stays *Proposed* until the owner accepts it.

## Alternatives

- Scoring options not chosen by the owner: (a) keep the "or" rule, which RQ1 passes on memory alone; (c) require the runtime criterion on both kernels.
- Tolerance-based equivalence instead of bit-identity. Rejected for RQ1: both versions use the same operation order, so bit-identity is achievable, and it is a stricter, simpler check. A tolerance becomes necessary only for reordered variants (for example a running-sum box filter), which are out of RQ1's scope.
- Allowing `-ffast-math` in both versions. Rejected: results would then depend on compiler choices, and the comparison would partly measure reassociation rather than the memory plan.
- A single gate shape or compiler. Rejected as easier to pass by chance; recorded as a conservative choice the owner can relax.

## Consequences and risks

- Forbidding contraction and reassociation may make both versions slower than a fast-math build would be. RQ1 measures the memory plan under fixed semantics, not peak achievable speed.
- Requiring both shapes and both compilers makes the runtime criterion harder to meet. A negative result may partly reflect this strictness, so it will be reported per shape and compiler.
- Cloud hardware varies between sessions, so comparisons are valid only within one session.

## Validation

`tests/test_v001_reference.py` checks that the reference oracle implements the policy: A and B are bit-identical, the affine step is not fused, the reduction order matches an independent implementation, the tracked temporary bytes match the formulas, and the K1 divisor is rounded to binary32 (regression tests for `k = 4097`, checked against clang++ 18 and g++ 13). No measurements have been taken.
