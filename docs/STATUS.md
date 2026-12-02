# Project Velocity — status

Updated: 2026-11-30 (V-001 draft PR revised after owner review)

## Verified completed

- Project charter and initial hypothesis drafted.
- Repository operating contract, backlog and automation prompt drafted.
- Basic structural checks provided (not a compiler).

## In progress (awaiting owner review; not merged)

- `V-001` research matrix: `docs/RESEARCH_MATRIX.md` on branch `claude/V-001-research-matrix`.
  - Compares LLVM, MLIR, Rust, Halide, Futhark and Mojo, plus fusion/storage/scheduling research (Kennedy & McKinley, Darte, lattice-based allocation, Pluto, PolyMage, TVM, Tiramisu, Weld, Exo).
  - Each claim is labelled [C] cited / [L] locally observed / [K] unverified background / [H] hypothesis / [?] unknown.
  - Proposes candidate gaps G1–G4 and research questions RQ1–RQ3, each with a falsification criterion.
  - Static compiler probes (not benchmarks) in `experiments/probes/V-001/`.
  - Revised 2026-11-30 per the owner's review: Modular primary citations for Mojo, gaps kept open, RQ1–RQ3 restated to the owner's designs, owner-proposed RQ1 thresholds and first kernel recorded (not measured).
- No executable Velocity compiler exists yet. **No benchmarks have been run.**

## Key findings to carry forward (see matrix for labels and sources)

- Halide (joint fusion/storage/recomputation scheduling, with autoschedulers) and Futhark (uniqueness types plus safe memory short-circuiting) are the closest prior art. Velocity should not claim novelty for those mechanisms as such.
- Modular announced Mojo 1.0 on 2026-08-11 and stated on 2026-08-18 that the compiler and all tooling are open source under Apache 2.0 (matrix R28, R29). Modular names `modular/modular` as the compiler and toolchain repository, with compiler build target `KGEN:mojo` (R29). Commit, file and line are still to be pinned in V-001b. MLIR's `-one-shot-bufferize` already analyzes in-place buffer reuse (R30). Mojo already combines ownership, exclusivity and ASAP destruction on MLIR. No automatic array-level joint planner was found in its docs, but its source was not examined.
- Locally observed (clang 18.1.3, gcc 13.3.0, rustc 1.97.0; toy kernels): `loop-fusion` is not in clang's default `-O3` pipeline, two producer/consumer loops were not fused, and a function-local temporary buffer was kept.

## Next recommended task

- After V-001 merges, the next task in backlog order is `V-001b`: a source-level novelty check with one deliverable (a pinned source location and a small example showing whether ownership information reaches plan selection). `V-002` follows, with the owner-proposed RQ1 thresholds and the moving-average first kernel as input. If the owner wants V-002 first, reorder the backlog.

## Open decisions for the human owner

- Accept, modify or reject proposed ADR-0001.
- Merge, or request further changes to, the revised V-001 draft PR.
- Confirm the RQ1 "or" rule. The moving-average kernel meets the 20 % memory criterion by construction, so the second kernel matters (backlog V-002 note).
- Whether V-001b runs before V-002 (the current backlog order) or after it.
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).

## Last agent run

- 2026-12-02, Claude Code session. Two owner-requested documentation fixes on PR #1: (1) R29 now cites Modular's dedicated open-source announcement, which names `modular/modular` and the `KGEN:mojo` target; (2) the One-Shot Bufferize claim is upgraded to [C], citing the `-one-shot-bufferize` pass docs (R30, fetched this session). The V-001b question of whether ownership information reaches plan selection stays open. Tests: `python -m unittest discover -s tests -v` (results in the PR).
- Earlier, 2026-11-30, Claude Code session (the scheduled run of 2026-11-27 paused on PR #1; the owner then replied in that session with review comments). Task: revise V-001 on PR #1 only; no new task started.
  - Verified this session: Modular's posts dated 2026-08-11 (Mojo 1.0) and 2026-08-18 (open-sourcing, Apache 2.0) were read and quoted. The MLIR Passes page (R30) could not be fetched that day; it was fetched and cited on 2026-12-02.
  - Tests: `python -m unittest discover -s tests -v` → 14 tests, all passed (12 existing + 2 new). Both new tests were mutation-checked and failed as expected when their condition was broken.
  - Not done: no benchmarks; no probes re-run (unchanged); Mojo source not inspected (V-001b).

## Previous agent run

- 2026-11-25, scheduled Claude Code run. Task: V-001. Result: **draft PR opened for review** (see PR list).
- Tests: `python -m unittest discover -s tests -v` → 12 tests, all passed.
- Probes: `experiments/probes/V-001/run_probes.sh`; output recorded in `experiments/probes/V-001/README.md` and `docs/EXPERIMENT_LOG.md`.
- Not done: no benchmarks; Mojo compiler source not inspected; LLVM `loop-fusion` refusal on the probe not diagnosed.
