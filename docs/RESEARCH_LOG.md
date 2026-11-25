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

