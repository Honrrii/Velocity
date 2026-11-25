# Project Velocity prioritized backlog

**Rule:** One bounded task per agent run. A checkbox is checked only after a human merges and validates the work. Any open agent draft PR blocks starting a new one.

## Phase 0 — Evidence and comparison

- [ ] **V-001 (P0):** Build a sourced comparative review of LLVM/MLIR, Rust, Halide, Futhark, Mojo, and relevant optimization research. **Acceptance:** `docs/RESEARCH_MATRIX.md` compares capabilities, limitations, candidate gaps, and primary citations; labels uncertain claims; proposes 2–3 falsifiable research questions.
  - *Progress 2026-11-25 (agent):* draft in `docs/RESEARCH_MATRIX.md` on branch `claude/V-001-research-matrix` (draft PR). It covers all six systems plus related research, with evidence labels, gaps G1–G4 and RQ1–RQ3. Static probes are in `experiments/probes/V-001/`. Awaiting owner review; not complete until merged and verified.
- [ ] **V-001b (P0, proposed by agent — owner to accept or reject):** Novelty check before Phase 2. Inspect the open-source Mojo compiler and current MLIR `linalg` fusion/bufferization for existing automatic array-level joint fusion + buffer planning; update matrix section 3.6 and gaps G2/G3. **Acceptance:** findings cite source files or commits; no performance claims.
- [ ] **V-002 (P0):** Define experiment V-001 and numeric semantics. **Acceptance:** `experiments/V-001/PLAN.md` specifies exact pipeline, input generation, shapes, float semantics, correctness oracle, measurement requirements, and failure criteria. No benchmark claims.
  - *Input from V-001 (proposal):* matrix section 6 suggests a pipeline expressible in C++, Rust and Halide (e.g. separable 3×3 blur → pointwise → reduction, `f32`), and an explicit FMA-contraction/reduction-order policy. RQ1 (headroom) should be answerable from V-003/V-004.
- [ ] **V-003 (P0):** Build a lightweight baseline harness (C++ first). **Acceptance:** versioned source, deterministic inputs, reproducible build/run commands, output correctness tests, and raw-results format; CI compiles if toolchain available.
- [ ] **V-004 (P0):** Add an equivalent optimized hand-fused C++ baseline, with documented options/flags and correctness tests. **Acceptance:** compare memory behavior without claiming a speedup until measured.
- [ ] **V-005 (P1):** Add an equivalent Rust baseline. **Acceptance:** output compatibility under documented numerical rules, reproducible optimized build and test commands.

## Phase 1 — Compiler feasibility

- [ ] **V-006 (P1):** Propose front-end syntax/types and MVP grammar in `docs/VELOCITY_SPEC.md`; include representative test programs and ambiguous-case policy. Requires human design approval before major implementation.
- [ ] **V-007 (P1):** Implement minimal source tokenizer and parser with unit tests; do not imply language implementation is complete.
- [ ] **V-008 (P1):** Implement typed AST and semantic checks for scalar arithmetic/functions; add negative tests.
- [ ] **V-009 (P1):** Emit first native executable through a justified backend path; record toolchain setup and smoke tests.

## Phase 2 — Planner research (later)

- [ ] **V-010 (P2):** Structured array IR and data-dependency representation; design review first.
- [ ] **V-011 (P2):** Correct basic fusion transformation and equivalence tests.
- [ ] **V-012 (P2):** Safe buffer-lifetime/reuse planning with aliasing constraints and negative cases.
- [ ] **V-013 (P2):** Compare planner outputs with expert baselines under benchmark protocol.

## Found during runs (unprioritised; owner to triage)

- *(2026-11-25, V-001)* Diagnose why LLVM 18's explicit `loop-fusion` pass did not fuse probe P2 (`experiments/probes/V-001/two_loops.c`). This informs whether "let LLVM fuse" is a viable baseline for RQ2.
- *(2026-11-25, V-001)* Extend the review to omitted systems listed in the matrix's "Limitations of this review" (e.g. XLA buffer assignment, Polly, other Halide autoschedulers) if the owner wants broader coverage.
