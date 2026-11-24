# Project Velocity prioritized backlog

**Rule:** One bounded task per agent run. A checkbox is checked only after a human merges and validates the work. Any open agent draft PR blocks starting a new one.

## Phase 0 — Evidence and comparison

- [ ] **V-001 (P0):** Build a sourced comparative review of LLVM/MLIR, Rust, Halide, Futhark, Mojo, and relevant optimization research. **Acceptance:** `docs/RESEARCH_MATRIX.md` compares capabilities, limitations, candidate gaps, and primary citations; labels uncertain claims; proposes 2–3 falsifiable research questions.
- [ ] **V-002 (P0):** Define experiment V-001 and numeric semantics. **Acceptance:** `experiments/V-001/PLAN.md` specifies exact pipeline, input generation, shapes, float semantics, correctness oracle, measurement requirements, and failure criteria. No benchmark claims.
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
