# Project Velocity — status

Updated: 2026-11-25 (V-001 draft PR, scheduled agent run)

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
- No executable Velocity compiler exists yet. **No benchmarks have been run.**

## Key findings to carry forward (see matrix for labels and sources)

- Halide (joint fusion/storage/recomputation scheduling, with autoschedulers) and Futhark (uniqueness types plus safe memory short-circuiting) are the closest prior art. Velocity should not claim novelty for those mechanisms as such.
- Mojo reached 1.0 and was fully open-sourced (Apache 2.0) in Aug 2026. It already combines ownership, exclusivity and ASAP destruction on MLIR. No automatic array-level joint planner was found in its docs, but its source was not examined.
- Locally observed (clang 18.1.3, gcc 13.3.0, rustc 1.97.0; toy kernels): `loop-fusion` is not in clang's default `-O3` pipeline, two producer/consumer loops were not fused, and a function-local temporary buffer was kept.

## Next recommended task

- If V-001 is accepted: `V-002`. Define the experiment pipeline and numeric semantics, using matrix section 6 as input (candidate: separable 3×3 blur → pointwise → reduction over `f32`; explicit FMA-contraction and reduction-order policy).

## Open decisions for the human owner

- Accept, modify or reject proposed ADR-0001.
- Review the V-001 draft PR, especially the candidate gaps (section 4) and research questions (section 5).
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).
- Whether to add the proposed novelty-check task `V-001b` (Mojo/MLIR source-level check) before Phase 2.

## Last agent run

- 2026-11-25, scheduled Claude Code run. Task: V-001. Result: **draft PR opened for review** (see PR list).
- Tests: `python -m unittest discover -s tests -v` → 12 tests, all passed.
- Probes: `experiments/probes/V-001/run_probes.sh`; output recorded in `experiments/probes/V-001/README.md` and `docs/EXPERIMENT_LOG.md`.
- Not done: no benchmarks; Mojo compiler source not inspected; LLVM `loop-fusion` refusal on the probe not diagnosed.
