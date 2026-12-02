# Research log

Every finding should include date, citation/link or reproducible local evidence, interpretation, open question and next experiment. State when an idea is established prior art versus a proposed Velocity contribution.

## 2026-11-24 — initial project framing

- Hypothesis: preserve high-level array/dependency and memory-lifetime information to support joint execution/memory planning.
- No literature matrix completed, no experiments run, no measured advantages demonstrated.
- Next: V-001.

## 2026-11-25 — V-001 comparative review (agent, draft PR)

- Output: `docs/RESEARCH_MATRIX.md` (citations R1–R27; claims labelled [C]/[L]/[K]/[H]/[?]). Bibliographic details and key quotes were cross-checked by a separate audit pass in the same session. Corrections applied: MLIR preprint title, R18 venue, MLIR dealloc loop-restriction wording, Halide beam-search wording.
- **Established prior art (not Velocity contributions):** joint fusion/storage/recomputation scheduling for image pipelines (Halide [R6], autoschedulers [R7], PolyMage [R20]); safe memory reuse from array semantics plus uniqueness types (Futhark [R8, R9]); value-to-buffer lowering with in-place analysis and ownership-based deallocation (MLIR [R3]); ownership with exclusivity and ASAP destruction in a native language on MLIR (Mojo [R11, R12, R27]).
- **Local evidence [L]** (static codegen probes, not benchmarks; `experiments/probes/V-001/`): clang 18.1.3's default `-O3` pipeline lacks `loop-fusion`; probe loops were not fused; a function-local temporary was kept by clang/gcc `-O3` and rustc `opt-level=3`; rustc lowers slice references to `noalias`.
- **Interpretation [H]:** Velocity's candidate contribution is *not* fusion or buffer reuse per se. It is (a) joint rather than phase-ordered decisions (RQ2) and (b) ownership facts used as planner input (RQ3), on CPU, in a native language. This holds only if there is measurable headroom (RQ1).
- **Open questions:** Does Mojo's open-source compiler already plan array-level buffers (proposed V-001b)? Halide's default FP policy? Why did LLVM `loop-fusion` decline probe P2?
- **Next experiment:** V-002 plan; RQ1 is measured via V-003/V-004 baselines.


## 2026-11-30 — V-001 revision after owner review (agent, PR #1)

- **Primary sources added [C]:** Modular, "Modular 26.5: Mojo 1.0 is here!", 2026-08-11 (R28): "Today, the Mojo language officially reaches 1.0". Modular, "ModCon 2026: Open source, open cloud, open silicon", 2026-08-18 (R29): the compiler and all tooling are open source under Apache 2.0. R29 names no Mojo-specific repository, so V-001b must pin one.
- **Unverified [K]:** the owner's pointer that MLIR already analyzes buffer reuse (MLIR Passes page, R30). The page could not be fetched this session (permission prompt unanswered). This matters for novelty: "avoided a copy" is not sufficient evidence for RQ3.
- **Owner decisions/proposals recorded (not measurements):** G1–G4 stay open hypotheses until a named workload shows what an existing compiler does. RQ1 is the first experiment (idiomatic optimized C++ vs a hand-tuned version of the same algorithm). Proposed go/no-go: ≥ 2 preselected kernels with ≥ 20 % fewer peak live temporary bytes or ≥ 10 % less runtime, beyond noise, both metrics reported for every kernel. RQ2 compares the same planner choosing fusion and reuse jointly vs in sequence, under equal transformations and search budget. RQ3 compares the same planner with ownership facts supplied vs withheld. V-001b is approved with one deliverable.
- **Interpretation [H]:** the moving-average kernel meets the memory criterion analytically (rolling buffer ≈ window rows / image rows of the full temporary). Its informative outcome is therefore runtime, and the second preselected kernel should not be decided by construction.
- **Next:** V-001b (backlog order), then V-002 PLAN.md.

## 2026-12-02 — V-001 citation fixes (agent, PR #1, owner-requested)

- **R29 replaced [C]:** Modular, "Mojo🔥 is now open source!", 2026-08-18 (<https://www.modular.com/blog/mojo-open-source>), replaces the ModCon recap. It names `modular/modular` as the source repository for the compiler and tooling, gives the compiler build target `KGEN:mojo`, and states Apache 2.0 with LLVM exceptions. This supersedes the 2026-11-30 note that Modular named no repository. Commit, file and line are still unpinned (V-001b).
- **R30 upgraded [K] → [C]:** the MLIR pass docs (`-one-shot-bufferize`) were fetched. The pass "first performs an inplacability analysis on SSA use-def chains of tensor values" and can "reuse the buffer of a tensor OpOperand for a tensor OpResult". This supersedes the 2026-11-30 note that the page could not be fetched.
- **Still open [?]:** whether ownership information reaches the code that selects a plan, in Mojo or MLIR (V-001b).
