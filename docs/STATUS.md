# Project Velocity — status

Updated: 2026-12-04 (V-002 merged; V-003 C++ harness, version A, in draft PR #3, revised after the owner's review; V-001b still blocked on source access)

## Verified completed

- Project charter and initial hypothesis drafted.
- Repository operating contract, backlog and automation prompt drafted.
- Basic structural checks provided (not a compiler).
- `V-001` research matrix (`docs/RESEARCH_MATRIX.md`) merged to `main` via PR #1 (merge commit `1912b23`). The backlog checkbox is the owner's to tick after verification.
- `V-002` experiment plan (`experiments/V-001/PLAN.md`, `experiments/V-001/reference.py`, ADR-0002 *Proposed*) merged to `main` via PR #2 (merge commit `831b56d`). The backlog checkbox is the owner's to tick; ADR-0002 is still *Proposed*.

## In progress (awaiting owner review; not merged)

- `V-003` C++ baseline harness, on branch `claude/V-003-cpp-harness` (draft PR), in `experiments/V-001/harness/`:
  - Version A of K1 and K2 (staged; every intermediate a full image), the SplitMix64 generator, and a counting `std::vector` allocator that measures peak live temporary bytes. Every run checks the measured peak against the PLAN.md section 3 formula.
  - `build.sh` builds with the PLAN.md flags for clang++ 18.1.3 and g++ 13.3.0 and writes a `BUILD_INFO.txt` flag-audit record. `check.py` implements PLAN.md section 5 levels 1, 2, 4 and 5 plus the k = 4097 divisor case against `reference.py`.
  - Raw-results CSV format `v001-raw-2` and a `time` command, **smoke-tested only**. Level 3 (A ≡ B) and the statistics wait for version B (V-004).
  - Owner review of PR #3 (2026-12-04): approved the row-wise version A, x-innermost traversal, shared row helpers, early temporary release and standard-library-only dependencies. Requested 8 changes, all applied in the PR: build variant and build id in every raw row, with sanitizer builds unable to time; per-call peak and live-byte validation (`valid`, `invalid_reason`); `experiments/V-001/results/` tracked; checked size arithmetic; timing only on the reproducible SplitMix64 input; K1 vertical helper without modulo; quoted Bash arrays; documented initialization and instrumentation costs, with a stronger-control backlog item.
  - **No benchmarks have been run.** No executable Velocity compiler exists yet.

## Blocked

- `V-001b` (Mojo/MLIR source-level novelty check). Scheduled runs cannot pin a commit, file and line in `modular/modular`: GitHub tree pages are robots-blocked for the web-fetch tool, URLs not returned by search need a live approval that an unattended run cannot get, and this session's GitHub access is scoped to the Velocity repository only. No MLIR sources or tools are installed locally, and CLAUDE.md forbids unreviewed installs. Found so far: the `modular/modular` README lists the Mojo compiler under `/Mojo` "(since August 2026)"; a secondary diagram site lists `Mojo/lib/Compiler/Pipeline/Pipeline.cpp`. Neither is pinned to a commit. See the backlog for the smallest next action.

## Key findings to carry forward

- Halide and Futhark are the closest prior art (see the matrix). Velocity should not claim novelty for joint fusion/storage scheduling or uniqueness-based reuse as such.
- MLIR's `-one-shot-bufferize` already analyzes in-place buffer reuse (matrix R30). Whether ownership reaches plan selection in Mojo or MLIR is still open (V-001b).
- **[H]** For any fusion-based hand-tuned version with a rolling buffer, peak temporary bytes are fixed by design. Both preselected RQ1 kernels meet the 20 % memory criterion analytically (K1 at M: 16,744,448 → 40,880 bytes; K2 at M: 33,505,296 → 24,552 bytes). Runtime is the informative RQ1 measurement.
- **[L]** Version A's measured peak live temporary bytes (counting allocator) equal the PLAN.md section 3 formulas at S, M, L and N for both kernels and both compilers (2026-12-04). This confirms the accounting, not any runtime effect.
- **[L]** Cloud hardware differs between sessions (2.30 GHz Xeon on 2026-11-25, 2.10 GHz Xeon with AVX-512 and 260 MiB L3 on 2026-12-02). A/B comparisons must stay within one session.

## Next recommended task

- After V-003 merges: `V-004`, version B of K1 and K2 (ring buffers) in a `kernels_b.cpp` built with the same command as `kernels_a.cpp`, reusing the row helpers in `v001.hpp`; enable level 3 (A ≡ B) and `--versions AB` (ABBA order) in `time`; add the bootstrap statistics of PLAN.md section 6. Only then may a timing comparison be run, within one session.
- V-001b resumes once the owner unblocks source access (see backlog).

## Open decisions for the human owner

- Accept, modify or reject ADR-0001 and ADR-0002 (both Proposed).
- RQ1 scoring rule: **settled by the owner 2026-12-03** (runtime criterion on at least one kernel; memory reported for both). Still to confirm: the agent-proposed falsified/inconclusive split in PLAN.md section 7.
- Confirm K2 as the second preselected kernel, and the conservative gate (both M and L, both compilers).
- How to unblock V-001b: attach `modular/modular` read-only to the scheduled task's repository scope (or approve a pinned shallow clone), or run V-001b in an attended session where web-fetch approvals can be granted.
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).
- V-003 version A loop structure: **approved by the owner 2026-12-04** (PR #3 review).
- Triage the stronger C++ control (backlog, review item 8): reported only, or part of the RQ1 gate (the latter is a scoring change and needs an ADR).

## Last agent run

- 2026-12-04, Claude Code session (owner review of PR #3, items 1–8). Applied on PR #3 only; V-004 not started; no benchmarks; numeric contract unchanged.
  - Tests: `python -m unittest discover -s tests -v` → 70 tests, all passed (58 before + 12 new regression tests; about 30 s).
  - Correctness after the changes: `check.py --shapes S,M,L,N` → 429 passed, 0 failed for both clang++ and g++ primary builds. `clang++-native`, `g++-native` and `g++-sanitize` builds each passed 413 default checks. `selftest` passed for all five builds. `objdump` showed 0 FMA instructions and 0 integer divisions in `k1_a` for all four primary and native builds (before the item 6 change, there were 2 integer divisions with clang++ and 3 with g++).
  - Mutation checks (scratch copies, g++): the 10 earlier mutations and one new one (removing the K1 helper's wrap) were each caught; the new one only by `selftest`, because version A never wraps.
  - Limitations: the clang++ sanitizer build still cannot link here (the ASan runtime is missing). clang++ `-march=native` warns about an AVX10.1 feature combination on this host. Sizes that are representable but exceed available memory are not rejected before allocation.

## Earlier agent runs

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
