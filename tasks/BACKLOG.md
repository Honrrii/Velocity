# Project Velocity prioritized backlog

**Rule:** One bounded task per agent run. A checkbox is checked only after a human merges and validates the work. Any open agent draft PR blocks starting a new one.

## Phase 0 — Evidence and comparison

- [ ] **V-001 (P0):** Build a sourced comparative review of LLVM/MLIR, Rust, Halide, Futhark, Mojo, and relevant optimization research. **Acceptance:** `docs/RESEARCH_MATRIX.md` compares capabilities, limitations, candidate gaps, and primary citations; labels uncertain claims; proposes 2–3 falsifiable research questions.
  - *Progress 2026-11-25 (agent):* draft in `docs/RESEARCH_MATRIX.md` on branch `claude/V-001-research-matrix` (draft PR). It covers all six systems plus related research, with evidence labels, gaps G1–G4 and RQ1–RQ3. Static probes are in `experiments/probes/V-001/`. Awaiting owner review; not complete until merged and verified.
  - *Revision 2026-11-30 (agent, applying the owner's review of PR #1 given in a Claude session):* Mojo 1.0 (2026-08-11) and the compiler/toolchain open-sourcing (2026-08-18) now cite Modular's own posts [R28, R29]. G1–G4 are kept open until a named workload shows what an existing compiler does. RQ1–RQ3 are restated to the owner's designs. The owner requested the Modular citations before merge; they are now in.
- [ ] **V-001b (P0, scope approved by owner 2026-11-30 in PR #1 review):** Source-level novelty check before Phase 2. **Single deliverable:** a pinned source location (repository + commit + file/line) and a small example showing **whether ownership information reaches the code that selects a plan** (in Mojo; and in MLIR bufferization where relevant). Start from Modular's announcements (matrix R28, R29). R29 names the repository, `modular/modular`, and the compiler build target, `KGEN:mojo`; step 1 is to pin the relevant commit, file and line. "We avoided a copy" alone does not settle novelty, because MLIR's `-one-shot-bufferize` already analyzes when an op can reuse a buffer in place (R30, cited [C]). Update matrix section 3.6 and gaps G2/G3. **Acceptance:** the deliverable above, with citations to source files at a pinned commit; no performance claims.
- [ ] **V-002 (P0):** Define experiment V-001 and numeric semantics. **Acceptance:** `experiments/V-001/PLAN.md` specifies exact pipeline, input generation, shapes, float semantics, correctness oracle, measurement requirements, and failure criteria. No benchmark claims.
  - *Input from V-001 (proposal):* matrix section 6 suggests a pipeline expressible in C++, Rust and Halide (e.g. separable 3×3 blur → pointwise → reduction, `f32`), and an explicit FMA-contraction/reduction-order policy. RQ1 (headroom) should be answerable from V-003/V-004.
  - *Owner proposal (2026-11-30; proposed decision thresholds, nothing measured yet):* RQ1 is the first experiment, comparing optimized idiomatic C++ with a hand-tuned version of the same algorithm on the same CPU. Proceed past RQ1 if, on **≥ 2 preselected CPU kernels**, the hand-tuned version has **≥ 20 % fewer peak live temporary bytes** or **≥ 10 % less runtime** than the optimized baseline. Check output equivalence first. Repeat the timings so the difference can be shown to exceed run-to-run noise. Report both metrics for every kernel.
  - *First kernel (owner proposal):* a separable moving-average image pipeline, using the same separable algorithm in both versions. A writes a full intermediate image of horizontal sums; B keeps only the rows the vertical pass still needs (a rolling buffer). Research target: can the compiler discover when it is safe and worthwhile to replace a full-image temporary with a rolling buffer?
  - *For PLAN.md to settle:* (a) the noise criterion; (b) the equivalence rule (bit-identical output is achievable if both versions sum in the same order); (c) the second preselected kernel. Agent note [H]: the box-filter kernel meets the 20 % memory criterion by construction, so under the "or" rule the second kernel should be one where the memory outcome is not decided analytically. If these thresholds are to become binding scoring rules, record them in an ADR (status *Proposed*) per CLAUDE.md.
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
