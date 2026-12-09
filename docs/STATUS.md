# Project Velocity — status

Updated: 2026-12-08 (`CLAUDE.md` is now the single source of truth for roles, task selection, PR scope and review handoff, in a docs-only PR; PR #5's integration-branch policy is merged into integration; V-004 slices 1–2 are in integration, not `main`; no benchmarks; ADR-0003 still Proposed; V-001b still blocked on source access)

## Verified completed

- Project charter and initial hypothesis drafted.
- Repository operating contract, backlog and automation prompt drafted.
- Basic structural checks provided (not a compiler).
- `V-001` research matrix (`docs/RESEARCH_MATRIX.md`) merged to `main` via PR #1 (merge commit `1912b23`). The backlog checkbox is the owner's to tick after verification.
- `V-002` experiment plan (`experiments/V-001/PLAN.md`, `experiments/V-001/reference.py`, ADR-0002 *Proposed*) merged to `main` via PR #2 (merge commit `831b56d`). The backlog checkbox is the owner's to tick; ADR-0002 is still *Proposed*.
- `V-003` C++ harness with version A (`experiments/V-001/harness/`) merged to `main` via PR #3 (merge commit `cbf6165`), after the owner's 8-item review. The backlog checkbox is the owner's to tick.

- **Landing states (verified 2026-12-08):** V-001, V-002 and V-003 are in `main`. V-004 slices 1–2 (PR #4's head `81b1968`) and the PR #5 integration-branch policy (`8d9c66e`) are in `petra/velocity-integration`, not `main`. The full table is in `tasks/BACKLOG.md`; `CLAUDE.md` § "Task selection" defines the states.

## In progress (awaiting owner review; not merged)

- `V-004` on branch `claude/V-004-aplus-b` (draft PR). The owner approved a stronger C++ control "in principle" as part of the eventual RQ1 criteria and asked for an ADR, A+ and B implementations, and validation, with **no formal benchmarking until the ADR is approved**.
  - **ADR-0003 (Proposed)**, `docs/decisions/0003-three-way-rq1-comparison.md`. It defines three implementations (A unchanged; A+ = A without zero-fill; B = rolling buffers), plus fairness rules, instrumentation controls (same counting allocator, allocation counts checked, poisoned allocations in correctness runs), and A ≡ A+ ≡ B correctness. It proposes a Williams design with 24 calls per version, the pairwise bootstrap statistics, and RQ1 criteria. The historical B-vs-A rule is kept verbatim, and B must also beat A+ by the same criterion on the same kernel. Thresholds are pre-registered. It also contains the analytic memory tables.
  - **Code:** `kernels_aplus.cpp`, `kernels_b.cpp`, a default-initializing allocator, `RingCursor`, and the fused K2 helper in `v001.hpp`. In the driver: a `compare` command (level 3), `--poison`, a per-call allocation-count check, the three-version timing order with untimed equivalence pre- and post-checks, and raw schema `v001-raw-3`. `check.py` covers levels 1–5 for every version.
  - Version A is unchanged in source and in object code.
  - **Owner review of PR #4 (2026-12-04).** Approved: the A / A+ / B strategy, K1 rolling buffers, K2 fusion and the unchanged A. Approved in principle: rule 7.1, 24 Williams-design calls per version per launch, an uncounted instrumentation variant, and A++ deferred outside the gate. All 8 requested changes are applied in PR #4:
    1. pre-check validity enforced, with no rows written on failure;
    2. paired, launch-stratified circular block bootstrap (runs of one schedule cycle) pre-registered;
    3. Bonferroni over the two kernels for rule 7.1, with the historical 95 % rule kept and also required;
    4. poisoning confined to a correctness-only binary `v001_check`, so the timing binary `v001_harness` uses the library's allocation functions;
    5. Valgrind memcheck (`memcheck.sh`) as independent uninitialized-read validation; MSan not feasible here; a CI step proposed;
    6. `experiments/V-001/analysis/analyze.py` with synthetic-data tests;
    7. block orders rearranged so carry-over is balanced across block boundaries, launch rotation, and a launch-major run order;
    8. `build.sh --uncounted` (supplementary only).
  - **Owner review of revision 2 (2026-12-05).** Approved in principle: the paired circular block bootstrap with six-block runs, Bonferroni 97.5 % intervals, keeping the historical 95 % rule, the schedule and launch rotation, the uncounted variant, deferring A++, and Valgrind as a correctness-only CI dependency. Six safeguards were requested, all applied in PR #4 revision 3:
    1. `analyze.py` re-checks raw accounting against independent formulas and refuses inconsistent rows;
    2. the pre-registered input seed 1 is enforced everywhere;
    3. the gate classification and the statistical interpretation are reported separately;
    4. CI installs Valgrind, cannot skip the Valgrind test, and runs a full memcheck job;
    5. synthetic regression tests for these checks;
    6. `experiments/V-001/run_formal.py` and `results/CHECKLIST.md` (prepared, refuses until ADR-0003 is Accepted, not executed).
  - **No benchmarks have been run.** ADR-0003 is still *Proposed*; formal measurement waits for the owner's final authorization.

## Blocked

- `V-001b` (Mojo/MLIR source-level novelty check). Scheduled runs cannot pin a commit, file and line in `modular/modular`: GitHub tree pages are robots-blocked for the web-fetch tool, URLs not returned by search need a live approval that an unattended run cannot get, and this session's GitHub access is scoped to the Velocity repository only. No MLIR sources or tools are installed locally, and CLAUDE.md forbids unreviewed installs. Found so far: the `modular/modular` README lists the Mojo compiler under `/Mojo` "(since August 2026)"; a secondary diagram site lists `Mojo/lib/Compiler/Pipeline/Pipeline.cpp`. Neither is pinned to a commit. See the backlog for the smallest next action.

## Key findings to carry forward

- Halide and Futhark are the closest prior art (see the matrix). Velocity should not claim novelty for joint fusion/storage scheduling or uniqueness-based reuse as such.
- MLIR's `-one-shot-bufferize` already analyzes in-place buffer reuse (matrix R30). Whether ownership reaches plan selection in Mojo or MLIR is still open (V-001b).
- **[H]** For any fusion-based hand-tuned version with a rolling buffer, peak temporary bytes are fixed by design. Both preselected RQ1 kernels meet the 20 % memory criterion analytically (K1 at M: 16,744,448 → 40,880 bytes; K2 at M: 33,505,296 → 24,552 bytes). Runtime is the informative RQ1 measurement.
- **[L]** Version A's measured peak live temporary bytes (counting allocator) equal the PLAN.md section 3 formulas at S, M, L and N for both kernels and both compilers (2026-12-04). This confirms the accounting, not any runtime effect.
- **[L]** A, A+ and B give bit-identical outputs, equal to the reference, at all small, boundary and non-square shapes, at S, M, L and N, with NaN/Inf and the k = 4097 window, with both compilers. Their measured peaks equal the formulas: at M, K1 r = 2 is 16,744,448 bytes for A and A+ and 40,880 for B; K2 is 33,505,296 and 24,552 (2026-12-04). Correctness and accounting only; nothing about speed.
- **[L]** CI (`ubuntu-latest`, observed 2026-12-05) builds and checks with g++ 15.2.0, clang 21.1.8 and Valgrind 3.26.0, not the gate compilers (g++ 13.3.0, clang 18.1.3), so its correctness checks complement, and do not replace, the checks the formal runner makes with the gate toolchain. All tests and memcheck passed there too.
- **[L]** Cloud hardware differs between sessions (2.30 GHz Xeon on 2026-11-25, 2.10 GHz Xeon with AVX-512 and 260 MiB L3 on 2026-12-02). A/B comparisons must stay within one session.

## Next recommended task

- Review and merge the docs-only `CLAUDE.md` source-of-truth PR (2026-12-08). While it is open, it is the one open Claude PR, so scheduled runs pause on it.
- After that, the next scheduled run will find **no unambiguously actionable item**: V-001b is blocked, V-004 slice 3 waits for Henry, V-005 is held (owner direction 2026-12-04), and whether Phase 1 (V-006) may start before RQ1 is undecided. It will report this rather than guess, unless Henry lifts the V-005 hold or opens V-006.
- Owner's final review of PR #4 revision 3, acceptance (or not) of ADR-0003, and merge. Then, only with the owner's authorization, the formal run: `python experiments/V-001/run_formal.py --label <label> --authorize "<note>"` on a quiet machine, following `experiments/V-001/results/CHECKLIST.md`.
- V-001b resumes once the owner unblocks source access (see backlog).

## Open decisions for the human owner

- Approve the 2026-12-08 `CLAUDE.md` rules: one open Claude PR at a time, landing-state verification before choosing work, one verifiable outcome per PR, and draft → ready only after the required and acceptance checks pass.
- Whether the V-005 hold ("Do not start V-005", 2026-12-04) still applies, and whether Phase 1 (V-006) may start before the RQ1 result.
- The live scheduled-task prompt still restates rules that now live in `CLAUDE.md`. Shorten it to point here once this PR is merged; it was deliberately not edited yet.
- Accept, modify or reject ADR-0001 and ADR-0002 (both Proposed).
- RQ1 scoring rule: **settled by the owner 2026-12-03** (runtime criterion on at least one kernel; memory reported for both). Still to confirm: the agent-proposed falsified/inconclusive split in PLAN.md section 7.
- Confirm K2 as the second preselected kernel, and the conservative gate (both M and L, both compilers).
- How to unblock V-001b: attach `modular/modular` read-only to the scheduled task's repository scope (or approve a pinned shallow clone), or run V-001b in an attended session where web-fetch approvals can be granted.
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).
- V-003 version A loop structure: **approved by the owner 2026-12-04** (PR #3 review).
- ADR-0003 revision 3 (Proposed): final acceptance and formal-run authorization. Its methodology was approved in principle on 2026-12-05. Still open: keep or rename the falsified/inconclusive gate labels, now that the statistical interpretation is reported alongside them.

## Last agent run

- 2026-12-08, attended Claude Code session (Henry's request: one docs-only PR; no implementation task started).
  - Earlier that day the scheduled run paused on PR #5, which was then merged into integration (`8d9c66e`, by the `Honrrii` account). PR #4's head `81b1968` is still included in integration (compare `behind`, `ahead_by` 0; `merge-base --is-ancestor` OK), and no other Claude PR was open.
  - `CLAUDE.md` restructured as the single source of truth:
    - roles: Claude never merges; Petra may merge reviewed PRs into integration after the required checks pass; Henry alone controls `main`, ADR acceptance and formal benchmarks;
    - one open Claude PR at a time, with the PR #4 exception unchanged in substance;
    - landing-state verification (done / in main / in integration / in review / blocked / held / actionable) before choosing work, with commands;
    - one verifiable outcome per PR;
    - draft → ready only after the required and acceptance checks pass.
  - `AUTOMATION_PROMPT.md`, `tasks/BACKLOG.md` and `README.md` now point to `CLAUDE.md` instead of restating rules. The backlog has a verified landing-state snapshot.
  - Tests: `python -m unittest discover -s tests -v` → 162 tests, all passed, none skipped. Docs only; no code, workflow, schedule or settings changes.
  - Revision 2026-12-09 (Henry's review of PR #6, three fixes to `CLAUDE.md`):
    1. Required checks: `structure-checks` and `memcheck` must both be present and successful on the current head. Missing or pending keeps the PR in draft. A `jq` command that prints `true` only then was checked against the live head `15c0f56` and against synthetic missing, pending and skipped cases.
    2. Squash or rebase merges: file existence is no longer evidence. Instead the run checks the merge commit, `git cherry`, a reverse-applied diff, or a rerun of the acceptance check on the destination. The reverse-apply command was checked with PR #5's diff: it applies on integration and is refused on `main`.
    3. Precedence: Henry's direct, explicit instructions in the session win; `CLAUDE.md` is the default for scheduled runs and for every other source.
    - The PR was converted back to draft before the push. The live schedule and all project holds are unchanged.
  - Revision 2026-12-09, second fix (Henry's request): the required-checks command now asks for `filter=all&per_page=100` and prints `false` if `total_count` exceeds the runs returned. Both checks must still be present and every returned run must be `completed`/`success`. The `jq` expression extracted from `CLAUDE.md` gave these results:
    - `false` for a truncated response (4 of 5 returned), a failed earlier run followed by a successful re-run, a missing `memcheck` and a queued run;
    - `true` for a complete, all-passing response;
    - live on `7d73e02` with `filter=all`, `total_count` 4 = 4 returned, so `true`; with `per_page=1`, the truncated response gave `false`.

## Earlier agent runs

- 2026-12-05, Claude Code session (review of PR #4 revision 3: five ways malformed input could still reach `success`; no benchmarks, no V-005, ADR-0003 left Proposed).
  - All five reproduced first:
    1. blank build ids with a "clang 18.not-a-version" label gave `success`;
    2. a reversed CSV gave `success`;
    3. one consistent `temp_leak` row gave `invalid` but historical `pass`;
    4. times near 9e307 overflowed the median and gave `success`;
    5. a malformed quoted field was accepted.
  - Fixes in `analyze.py`:
    - build id and compiler label formats are checked, and gate compilers matched by parsed major version;
    - the row order is verified as written, with exactly one CSV;
    - invalid gate data is not scored at all;
    - medians use an overflow-safe midpoint, and every ratio must be finite and positive;
    - CSV parsing is strict.
  - After the fixes: 1, 2 and 5 are refused; 3 reports *no conclusion* everywhere; 4 gives ρ ≈ 0.978, so the gate is not met.
  - Tests: `V001_REQUIRE_VALGRIND=1 python -m unittest discover -s tests` → 162 tests, all passed (16 new regression tests). The synthetic generator now writes launch-major order, as the runner does, and one harness integration test was reordered to match.
  - Kernel code, numeric contract, thresholds and historical rules unchanged.

## Earlier agent runs

- 2026-12-05, Claude Code session (owner review of PR #4 revision 2, safeguards 1–6; no benchmarks, no V-005, ADR-0003 left Proposed).
  - Tests: `python -m unittest discover -s tests -v` → 146 tests, all passed (about 2 min); with `V001_REQUIRE_VALGRIND=1`, as in CI, none skipped. Added 16 analysis tests (accounting, numerics, seeds, interpretation), 10 runner tests and 1 workflow test; extended 2 harness tests. Every earlier synthetic test passes unchanged, except that its data now carry formula-consistent accounting fields, and the one invalid-row case now also sets a peak that matches its stated reason.
  - CI now installs Valgrind (an approved correctness-only dependency) and runs a full memcheck job; the Valgrind test cannot skip there.
  - Formal runner dry run on this host: all environment checks pass except "ADR-0003 accepted" and (while editing) "git tree clean"; a formal run is refused (exit 2) and nothing is written. **No measurement was taken.**
  - Kernel code, numeric contract, thresholds and historical rules unchanged.

- 2026-12-04, Claude Code session (owner review of PR #4, items 1–8; no benchmarks, no V-005, ADR not accepted on the owner's behalf).
  - Tests: `python -m unittest discover -s tests -v` → 119 tests, all passed, none skipped locally (about 2 min). The 87 earlier tests had 2 V-003 tests adapted: one for the new command count; one so that its mutations fail from the second call, because a failure in the pre-check now aborts the run. Added: 6 regression tests in `tests/test_v004_aplus_b.py` and 26 in `tests/test_v004_analysis.py`.
  - Correctness on fresh builds: `check.py --shapes S,M,L,N` → 2,163 passed, 0 failed on `v001_check` (poisoned) and on `v001_harness`, for clang++ 18.1.3 (`f3a2eb8b19b72cf6`) and g++ 13.3.0 (`ebef36d6e79cfbf0`). Default checks: 2,099 each on both native builds, both uncounted builds and the g++ sanitizer build; level 3 at M on the sanitizer build: 852. `selftest` ok on all seven builds.
  - Valgrind memcheck (`memcheck.sh`, 68 runs) clean on both primary `v001_harness` binaries. It detects the A+ and B uninitialized-read mutants without poisoning.
  - Audits: 0 FMA and 0 integer divisions in every kernel object. The A, A+ and B kernel objects are byte-identical to PR #4 revision 1, and A to `main`. `v001_harness` defines no `operator new`.
  - Mutation sweep (scratch copies, g++, correctness binary): 15 mutants, all caught. That is the 14 earlier ones plus reverting the schedule to revision 1, which `selftest` caught.
  - Limitations: MSan is unavailable (no runtime, no instrumented C++ library). Valgrind is not in CI (the test skips there). The bootstrap captures serial dependence only up to 6 blocks and only within a session. The timing schedule and analysis have been verified on synthetic data and smoke runs only.

- 2026-12-04, Claude Code session (owner request: V-004 phases 1–3; no formal benchmarking; no V-005).
  - ADR-0003 drafted (Proposed). A+ and B implemented for K1 and K2; harness, `check.py`, docs and tests extended.
  - Tests: `python -m unittest discover -s tests -v` → 87 tests, all passed (70 before + 17 in `tests/test_v004_aplus_b.py`; 3 V-003 tests updated for schema `v001-raw-3` and the new build layout).
  - Correctness: `check.py --shapes S,M,L,N` → 2,163 passed, 0 failed, for each of the clang++ 18.1.3 (build id `cf125965a1151846`) and g++ 13.3.0 (`f799217602a72dfa`) primary builds. Default checks: 2,099 each for `clang++-native`, `g++-native` and `g++-sanitize` (no sanitizer reports); level 3 at M on the sanitizer build passed 852. `selftest` passed for all five builds.
  - Code audits: 0 FMA and 0 integer divisions in every kernel object. Version A's disassembly is identical to `main` with both compilers. A has exactly 4 more `memset` references than A+ (the 4 value-initialized temporaries).
  - Mutation checks (scratch copies, g++): 14 injected defects in A+ and B were all caught. They cover ring prologue, overwrite slot, read slot, input row, both cursor wraps, K2 row order, FMA, tail lane, ring size, total order, missing release, and two A+ skipped rows. One further mutant first written for the cursor was equivalent (no behavioural change) and was replaced by a real off-by-one, which was caught.
  - Limitations: the clang++ sanitizer build cannot link here. The poison check only detects uninitialized reads that reach a checked output. The post-timing output check and the timing protocol were tested only with mutated kernels and smoke runs.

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
