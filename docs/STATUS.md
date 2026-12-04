# Project Velocity — status

Updated: 2026-12-04 (V-003 merged as PR #3; V-004 phases 1–3 — ADR-0003 Proposed, versions A+ and B, validation — in a draft PR; no benchmarks; V-001b still blocked on source access)

## Verified completed

- Project charter and initial hypothesis drafted.
- Repository operating contract, backlog and automation prompt drafted.
- Basic structural checks provided (not a compiler).
- `V-001` research matrix (`docs/RESEARCH_MATRIX.md`) merged to `main` via PR #1 (merge commit `1912b23`). The backlog checkbox is the owner's to tick after verification.
- `V-002` experiment plan (`experiments/V-001/PLAN.md`, `experiments/V-001/reference.py`, ADR-0002 *Proposed*) merged to `main` via PR #2 (merge commit `831b56d`). The backlog checkbox is the owner's to tick; ADR-0002 is still *Proposed*.
- `V-003` C++ harness with version A (`experiments/V-001/harness/`) merged to `main` via PR #3 (merge commit `cbf6165`), after the owner's 8-item review. The backlog checkbox is the owner's to tick.

## In progress (awaiting owner review; not merged)

- `V-004` on branch `claude/V-004-aplus-b` (draft PR). The owner approved a stronger C++ control "in principle" as part of the eventual RQ1 criteria and asked for an ADR, A+ and B implementations, and validation, with **no formal benchmarking until the ADR is approved**.
  - **ADR-0003 (Proposed)**, `docs/decisions/0003-three-way-rq1-comparison.md`. It defines three implementations (A unchanged; A+ = A without zero-fill; B = rolling buffers), plus fairness rules, instrumentation controls (same counting allocator, allocation counts checked, poisoned allocations in correctness runs), and A ≡ A+ ≡ B correctness. It proposes a Williams design with 24 calls per version, the pairwise bootstrap statistics, and RQ1 criteria. The historical B-vs-A rule is kept verbatim, and B must also beat A+ by the same criterion on the same kernel. Thresholds are pre-registered. It also contains the analytic memory tables.
  - **Code:** `kernels_aplus.cpp`, `kernels_b.cpp`, a default-initializing allocator, `RingCursor`, and the fused K2 helper in `v001.hpp`. In the driver: a `compare` command (level 3), `--poison`, a per-call allocation-count check, the three-version timing order with untimed equivalence pre- and post-checks, and raw schema `v001-raw-3`. `check.py` covers levels 1–5 for every version.
  - Version A is unchanged in source and in object code.
  - **No benchmarks have been run.** The bootstrap statistics script is the next slice.

## Blocked

- `V-001b` (Mojo/MLIR source-level novelty check). Scheduled runs cannot pin a commit, file and line in `modular/modular`: GitHub tree pages are robots-blocked for the web-fetch tool, URLs not returned by search need a live approval that an unattended run cannot get, and this session's GitHub access is scoped to the Velocity repository only. No MLIR sources or tools are installed locally, and CLAUDE.md forbids unreviewed installs. Found so far: the `modular/modular` README lists the Mojo compiler under `/Mojo` "(since August 2026)"; a secondary diagram site lists `Mojo/lib/Compiler/Pipeline/Pipeline.cpp`. Neither is pinned to a commit. See the backlog for the smallest next action.

## Key findings to carry forward

- Halide and Futhark are the closest prior art (see the matrix). Velocity should not claim novelty for joint fusion/storage scheduling or uniqueness-based reuse as such.
- MLIR's `-one-shot-bufferize` already analyzes in-place buffer reuse (matrix R30). Whether ownership reaches plan selection in Mojo or MLIR is still open (V-001b).
- **[H]** For any fusion-based hand-tuned version with a rolling buffer, peak temporary bytes are fixed by design. Both preselected RQ1 kernels meet the 20 % memory criterion analytically (K1 at M: 16,744,448 → 40,880 bytes; K2 at M: 33,505,296 → 24,552 bytes). Runtime is the informative RQ1 measurement.
- **[L]** Version A's measured peak live temporary bytes (counting allocator) equal the PLAN.md section 3 formulas at S, M, L and N for both kernels and both compilers (2026-12-04). This confirms the accounting, not any runtime effect.
- **[L]** A, A+ and B give bit-identical outputs, equal to the reference, at all small, boundary and non-square shapes, at S, M, L and N, with NaN/Inf and the k = 4097 window, with both compilers. Their measured peaks equal the formulas: at M, K1 r = 2 is 16,744,448 bytes for A and A+ and 40,880 for B; K2 is 33,505,296 and 24,552 (2026-12-04). Correctness and accounting only; nothing about speed.
- **[L]** Cloud hardware differs between sessions (2.30 GHz Xeon on 2026-11-25, 2.10 GHz Xeon with AVX-512 and 260 MiB L3 on 2026-12-02). A/B comparisons must stay within one session.

## Next recommended task

- Owner review of the V-004 PR and of ADR-0003. Then the next V-004 slice: the bootstrap statistics script (ADR-0003 section 6) with tests on synthetic data, with no measurements. A formal RQ1 run only after ADR-0003 is accepted, following `experiments/V-001/results/README.md`.
- V-001b resumes once the owner unblocks source access (see backlog).

## Open decisions for the human owner

- Accept, modify or reject ADR-0001 and ADR-0002 (both Proposed).
- RQ1 scoring rule: **settled by the owner 2026-12-03** (runtime criterion on at least one kernel; memory reported for both). Still to confirm: the agent-proposed falsified/inconclusive split in PLAN.md section 7.
- Confirm K2 as the second preselected kernel, and the conservative gate (both M and L, both compilers).
- How to unblock V-001b: attach `modular/modular` read-only to the scheduled task's repository scope (or approve a pinned shallow clone), or run V-001b in an attended session where web-fetch approvals can be granted.
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).
- V-003 version A loop structure: **approved by the owner 2026-12-04** (PR #3 review).
- Stronger C++ control: **approved in principle by the owner 2026-12-04** as part of the eventual RQ1 criteria. ADR-0003 (Proposed) now asks:
  1. Accept rule 7.1 (B must beat both A and A+ on the same kernel)?
  2. Accept 24 timed calls per version for three-version runs?
  3. Add A++ (temporaries reused across calls), reported only?
  4. Build an "uncounted" instrumentation-cost variant first?

## Last agent run

- 2026-12-04, Claude Code session (owner request: V-004 phases 1–3; no formal benchmarking; no V-005).
  - ADR-0003 drafted (Proposed). A+ and B implemented for K1 and K2; harness, `check.py`, docs and tests extended.
  - Tests: `python -m unittest discover -s tests -v` → 87 tests, all passed (70 before + 17 in `tests/test_v004_aplus_b.py`; 3 V-003 tests updated for schema `v001-raw-3` and the new build layout).
  - Correctness: `check.py --shapes S,M,L,N` → 2,163 passed, 0 failed, for each of the clang++ 18.1.3 (build id `cf125965a1151846`) and g++ 13.3.0 (`f799217602a72dfa`) primary builds. Default checks: 2,099 each for `clang++-native`, `g++-native` and `g++-sanitize` (no sanitizer reports); level 3 at M on the sanitizer build passed 852. `selftest` passed for all five builds.
  - Code audits: 0 FMA and 0 integer divisions in every kernel object. Version A's disassembly is identical to `main` with both compilers. A has exactly 4 more `memset` references than A+ (the 4 value-initialized temporaries).
  - Mutation checks (scratch copies, g++): 14 injected defects in A+ and B were all caught. They cover ring prologue, overwrite slot, read slot, input row, both cursor wraps, K2 row order, FMA, tail lane, ring size, total order, missing release, and two A+ skipped rows. One further mutant first written for the cursor was equivalent (no behavioural change) and was replaced by a real off-by-one, which was caught.
  - Limitations: the clang++ sanitizer build cannot link here. The poison check only detects uninitialized reads that reach a checked output. The post-timing output check and the timing protocol were tested only with mutated kernels and smoke runs.

## Earlier agent runs

- 2026-12-04, Claude Code session (owner review of PR #3, items 1–8). Applied on PR #3 only; V-004 not started; no benchmarks; numeric contract unchanged.
  - Tests: `python -m unittest discover -s tests -v` → 70 tests, all passed (58 before + 12 new regression tests; about 30 s).
  - Correctness after the changes: `check.py --shapes S,M,L,N` → 429 passed, 0 failed for both clang++ and g++ primary builds. `clang++-native`, `g++-native` and `g++-sanitize` builds each passed 413 default checks. `selftest` passed for all five builds. `objdump` showed 0 FMA instructions and 0 integer divisions in `k1_a` for all four primary and native builds (before the item 6 change, there were 2 integer divisions with clang++ and 3 with g++).
  - Mutation checks (scratch copies, g++): the 10 earlier mutations and one new one (removing the K1 helper's wrap) were each caught; the new one only by `selftest`, because version A never wraps.
  - Limitations: the clang++ sanitizer build still cannot link here (the ASan runtime is missing). clang++ `-march=native` warns about an AVX10.1 feature combination on this host. Sizes that are representable but exceed available memory are not rejected before allocation.

- 2026-12-04 (earlier), scheduled Claude Code session. No open PRs; V-002 was merged as PR #2. V-001b is still blocked: this session's GitHub scope is still `Honrrii/Velocity` only. Took the next unblocked P0 item, **V-003**, and implemented version A of the C++ harness (details above).
  - Tests: `python -m unittest discover -s tests -v` → 58 tests, all passed (45 existing + 13 new; about 14 s, most of it building with both compilers).
  - Correctness, beyond the unit tests: `check.py --levels 1,2,4,5,large --shapes S,M,L,N` → 429 checks passed for both the clang++ and g++ primary builds. The `--native` builds of both compilers and a g++ ASan/UBSan build passed the default checks (413 each). `objdump` found no FMA instructions in any kernel object.
  - Mutation checks (scratch copies, g++): 10 injected defects were each caught by `check.py`: binary64 divisor, reciprocal multiply, short window, FMA in the affine map, sequential lane combine, wrong tail lane, s1 not released (peak mismatch), reversed total, wrong generator constant, swapped sample draw.
  - Not done: version B, level 3, statistics, any timing measurement. The `time` command was smoke-tested only; no numbers are reported.

## Earlier agent runs

- 2026-12-03, Claude Code session (the scheduled run paused on PR #2; the owner then gave two review items in that session). Applied both on PR #2 only; no new task started.
  - Item 1 (oracle rounding): reproduced the owner's case. For an all-ones image with r = 2048 (k = 4097, k·k = 16,785,409 > 2^24), the old oracle gave `0x3F7FFFFF`; `acc / (float)(k*k)` gives `0x3F800000` with clang++ 18.1.3 and g++ 13.3.0 (`-O3 -ffp-contract=off -fno-fast-math`) and with numpy float32. Fixed via `k1_divisor(k) = f32(k·k)`, used by all three K1 paths. Added 5 tests (pinned regression, end-to-end through `k1_element`, divisor vs independent integer rounding, all K1 paths use the divisor, constants are binary32) and 1 doc test for the scoring rule.
  - Item 2 (scoring): PLAN.md section 7, ADR-0002 (still Proposed) and the matrix RQ1 entry now require the runtime criterion on at least one kernel.
  - Tests: `python -m unittest discover -s tests -v` → 45 tests, all passed (about 2 s, due to the end-to-end case). Mutation checks: reverting the divisor rounding failed 3 tests (13 failures, 11 of them subtests); making `k1_full` bypass `k1_divisor` failed the routing test.
  - Not done: no benchmarks, no C++ harness.

- 2026-12-02, scheduled Claude Code session. No open PRs; V-001 was merged. Next in order, V-001b, was attempted and found **blocked** on source access (details above). Took the next unblocked P0 item, **V-002**, and produced PLAN.md, reference.py, tests and ADR-0002 (Proposed).
- Tests: `python -m unittest discover -s tests -v` → 39 tests, all passed (14 existing + 25 new). The five mutations tried on `reference.py` (ring-buffer off-by-one, lane-combine order, fused affine, K2 A not freeing `s1`, 4 lanes instead of 8) each made at least one test fail; the original file was restored and re-tested.
- Not done: no benchmarks, no C++ code, no probes re-run.

## Previous agent runs

- 2026-12-02 (earlier), Claude Code session: R29/R30 citation fixes on PR #1 (owner-requested). Tests passed (results in PR #1).
- 2026-11-30, Claude Code session: V-001 revised on PR #1 after owner review. 14 tests passed.
- 2026-11-25, scheduled run: V-001 draft PR opened. 12 tests passed. Probes in `experiments/probes/V-001/`.
