# V-001 research matrix: memory-aware execution planning, prior art and gaps

- Task: V-001 (P0). Status: **draft for owner review**.
- Date: 2026-11-25. Author: Claude Code (scheduled run).
- Revised 2026-11-30 after the owner's review of PR #1. The Mojo release claims now cite Modular directly. Gaps G1–G4 are kept open as hypotheses. RQ1–RQ3 are restated as the owner specified. V-002 has owner-proposed decision thresholds and a first kernel. V-001b's deliverable is defined.
- Inputs: primary papers and official documentation listed in [References](#references), plus local compiler probes in `experiments/probes/V-001/`.
- This document makes **no performance claim**. No benchmark has been run.

## How to read this document: evidence labels

Every substantive claim carries one label:

| Label | Meaning |
|-------|---------|
| **[C]** | **Cited.** Stated in the referenced primary source, and the source's existence and wording were checked this session (read directly, or bibliographic details confirmed by search). |
| **[L]** | **Locally observed** this session with `experiments/probes/V-001/run_probes.sh` (static code inspection, one toolchain version, toy kernels). Not a performance measurement. |
| **[K]** | **Background knowledge**, not re-verified this session. Treat as *uncertain* until checked against a primary source. |
| **[H]** | **Hypothesis or interpretation** by the Velocity project. Not established fact. |
| **[?]** | **Unknown.** Looked for evidence and found none. |

The review is deliberately narrow. It covers the systems named in the backlog (LLVM, MLIR, Rust, Halide, Futhark, Mojo) and the research lines that most directly address fusion, temporary-buffer elimination, storage reuse and scheduling. It is **not** an exhaustive survey. Known omissions are listed in [Limitations of this review](#limitations-of-this-review).

## 1. Question this review serves

Hypothesis V-001 (charter, unproven): jointly considering **data dependencies, memory lifetimes and execution scheduling** can improve selected numerical pipelines relative to defined conventional baselines, with less manual effort.

For each system, the review asks:

1. At what level of abstraction does it see the computation (scalar IR, loops, arrays or tensors, a pipeline of stages)?
2. Does it **fuse** producer/consumer computations, and who decides (compiler heuristic, cost model, user schedule)?
3. Does it **eliminate or reuse temporary buffers**, and what proves that safe (alias info, lifetimes, ownership, index analysis)?
4. What **floating-point** policy does fusion or reordering respect?
5. What does that leave open for Velocity, and what prior art already covers it?

## 2. Summary matrix

Labels for each cell are given in the per-system sections (section 3). This table is a compressed view.

| System | Abstraction where planning happens | Producer/consumer fusion | Temporary elimination / buffer reuse | Safety information used | Who chooses the plan | CPU (x86-64) relevance | Main limitation *for Velocity's question* |
|---|---|---|---|---|---|---|---|
| **LLVM** | Low-level SSA IR, loops over memory | `loop-fusion` pass exists but is **not** in the default `-O3` pipeline; did not fuse the probe kernel | Did not remove a function-local heap temporary in the probe | Alias analysis, `noalias`/`restrict`, type-based aliasing | Fixed pass pipeline + heuristics | Primary | Array-level intent (lifetimes, whole-buffer producer/consumer structure) is mostly lost by the time LLVM sees the code |
| **MLIR** | Multi-level, extensible dialects (tensor → buffer → loops → LLVM) | Available as transformations (e.g. linalg) in user-assembled pipelines | One-Shot Bufferize decides in-place vs copy; separate ownership-based deallocation pass | Value-semantics tensors before bufferization; ownership indicators for deallocation | Pipeline author / transform scripts | Yes, via LLVM | An infrastructure, not a policy: joint fusion + memory decisions must still be designed |
| **Rust** | Source-level ownership/borrowing; codegen via LLVM | Lazy iterator chains form one loop; no fusion across materialized `collect()` | `collect()` temporary kept at `opt-level=3` in the probe | Ownership/borrowing; `&mut`/`&` lowered to LLVM `noalias` | Programmer | Primary | Ownership information feeds alias analysis but not an array-level buffer planner |
| **Halide** | Image-processing pipelines of stages (functions over grids) | Yes, selected per stage by the **schedule** | Yes, through storage placement in the schedule (compute/store granularity) | Pure functional algorithm + bounds inference | User schedule or autoscheduler | Yes (CPU and GPU) | Domain-specific embedded DSL; pipeline-boundary buffers are user-managed; not a general ownership-typed language |
| **Futhark** | Purely functional data-parallel arrays (nested parallelism) | Yes (compiler) | Short-circuiting writes results directly into destination memory; maps different arrays to one block | Uniqueness types + LMAD index-function non-interference proofs | Compiler | Memory work evaluated on GPUs; multicore CPU backend exists | Closest prior art for safe memory reuse; the published memory evaluation is GPU-focused |
| **Mojo** | General-purpose language built on MLIR [R27]; ownership + ASAP destruction | [?] No automatic array-level fusion found in the docs read | ASAP destruction after last use (value lifetimes, not array-level planning) | Argument exclusivity for mutable references | Programmer (libraries) | Yes | No documented array-level joint planner found; compiler and toolchain open-sourced only on 2026-08-18 [R29] |

## 3. Per-system notes

### 3.1 LLVM

- **[C]** LLVM is a compilation framework built around a typed, SSA-based low-level IR, designed for analysis and transformation across a program's lifetime [R1].
- **[L]** With Ubuntu clang 18.1.3, the `loop-fusion` pass is available in `opt` but is **absent from the default `-O3` pipeline** (probe P1). `loop-distribute` (the opposite transformation) *is* listed.
- **[L]** Two `restrict`-qualified producer/consumer loops (`b[i]=a[i]*2; c[i]=b[i]+1`) were vectorized separately at `-O3`, and were still not fused by an explicit `loop-fusion` pipeline (probe P2). **Why** the explicit pass declined was not diagnosed. Legality or canonical-form requirements are a plausible cause **[H]**.
- **[L]** A function-local `malloc`'d temporary between two stages was **kept** by clang 18.1.3 and gcc 13.3.0 at `-O3` (probe P3). Keeping it is correct. The probe only shows that the compilers did not remove it here.
- **[K]** Floating-point reassociation and FMA contraction are permitted per instruction via fast-math flags and front-end options (`-ffp-contract`). This determines whether fusion is bit-preserving.
- **Relevance [H]:** LLVM is a credible **backend** (the README already names it as a candidate). The array-level facts a joint planner needs, such as "this buffer is dead after stage k" and "stage k+1 reads only a stencil window of stage k", are not first-class in LLVM IR. They would have to be computed before lowering.

### 3.2 MLIR

- **[C]** MLIR is reusable, extensible compiler infrastructure. It supports multiple levels of abstraction ("dialects") within one IR, to reduce the cost of building domain-specific compilers [R2].
- **[C]** In upstream MLIR, One-Shot Bufferize allocates buffers but does not free them. A separate `-ownership-based-buffer-deallocation` pass inserts deallocations, tracking per-buffer ownership "conceptually similar to `std::unique_ptr`" [R3].
- **[C]** Documented assumptions of that pass include: interfaces implemented correctly, loops only via structured control flow ("No explicit control-flow loops are present"; `cf.cond_br` is allowed), no pre-existing deallocation ops, and that a MemRef passed as a function argument never transfers ownership [R3].
- **[K]** The `linalg` dialect offers elementwise fusion and tile-and-fuse transformations. Tensors have value semantics before bufferization.
- **[C]** `-one-shot-bufferize` analyzes tensor uses to determine when an operation can reuse a destination buffer in place. Per the pass documentation, it "first performs an inplacability analysis on SSA use-def chains of tensor values", and for such ops "it is possible to reuse the buffer of a tensor OpOperand for a tensor OpResult". Operands that cannot bufferize in place get a new allocation and a copy. "The analysis is greedy and ops that are analyzed earlier are more likely to bufferize in-place" [R30].
- **Consequence for Velocity [H]:** showing that Velocity "avoided a copy" does not establish novelty, because MLIR may avoid the same copy. Whether *ownership* information reaches the code that selects a plan remains open for V-001b. See RQ3.
- **Relevance [H]:** MLIR already provides most of the *mechanism* Velocity would need: a tensor-level IR, fusion transforms, in-place bufferization and deallocation. What it does not prescribe is a *policy* that decides fusion, recomputation and buffer reuse together. Fusion and bufferization are typically separate, ordered passes. Whether that ordering loses good plans is an open question for Velocity (RQ2). Adopting MLIR is a toolchain decision requiring an ADR.

### 3.3 Rust

- **[C]** Rust's safety rests on ownership and borrowing. RustBelt gives a machine-checked semantic soundness proof for a realistic Rust subset and for important libraries that use `unsafe` internally [R4].
- **[L]** rustc 1.97.0 lowers `&mut [f32]` and `&[f32]` slice parameters to LLVM `noalias` pointers (probe P4). Ownership and borrowing therefore reach LLVM as alias facts.
- **[L]** `a.iter().map(..).collect::<Vec<_>>()` followed by a second loop **kept** the heap allocation at `opt-level=3`. A hand-chained single iterator had no allocation (probe P3).
- **[K]** Iterator adaptors are lazy, so a chain of `map`/`zip`/`filter` compiles to one loop after inlining. Fusion across a materialized `collect()` is not performed automatically. Rust does not contract `a*b+c` into an FMA unless asked (`mul_add`).
- **Relevance [H]:** Rust shows that ownership and exclusivity can be checked statically and passed to the optimizer, but only as *alias* facts. It does not use them to plan array-level buffer reuse across operations. That combination (ownership-typed source plus array-level memory planning) is a candidate Velocity niche, though Futhark (3.5) covers much of it in a functional setting.

### 3.4 Halide

- **[C]** Halide separates the *algorithm* (what each stage computes) from the *schedule* (where and when each stage is computed and stored). The schedule explicitly trades off parallelism, locality and recomputation across a pipeline of image-processing stages [R6].
- **[C]** Adams et al.'s 2019 autoscheduler uses tree search (a beam-search variant) with a learned cost model trained on random programs. It reports schedules "on average almost twice as fast as the existing Halide autoscheduler without autotuning", and was "the first automatic scheduling algorithm to significantly outperform human experts on average" on its benchmark suite [R7].
- **[K]** Scheduling primitives (`compute_at`, `store_at`, `compute_root`, `inline`) let intermediate stages live in small, folded or sliding-window buffers. Bounds inference computes the region of each producer that is required.
- **[C]** Halide has a `strict_float` target feature that turns off "all non-IEEE floating-point optimization" (currently LLVM targets only) [R25]. Its *default* floating-point policy was **not** verified this session and must be pinned down before Halide is used as a baseline (V-002).
- **Relevance [H]:** Halide is the strongest prior art for **joint fusion, storage placement and recomputation** on CPU, and its autoschedulers already automate that choice within the image-pipeline domain. Velocity should **not** claim novelty for joint fusion-and-storage scheduling of stencil pipelines as such. Any Velocity contribution must be either (a) a different domain or programming model (ownership-typed native language, non-image array programs), or (b) measurably better plans than Halide's autoscheduler on a stated workload. Halide is therefore a mandatory specialist baseline wherever the workload is expressible in it.

### 3.5 Futhark

- **[C]** Futhark is a purely functional, data-parallel array language. It targets GPUs and supports nested parallelism and **in-place array updates made safe by uniqueness types** [R8].
- **[C]** Munksgaard et al. (SC22) introduce a memory representation, based on LMAD index functions, that allows a "graceful transition to an unsafe IR". That IR is then optimized to (1) mix reads and writes to the same array inside a parallel construct and (2) **map semantically different arrays to the same memory block**. The optimization the paper describes as the most important use of this representation, *array short-circuiting* (described in the body text), constructs a result directly in the memory of its destination, after proving the construction does not interfere with other uses. The work is "aimed at GPU execution", and the abstract reports 1.1×–2× impact, with results competitive to hand-written code on benchmarks such as Rodinia NW, LUD and Hotspot [R9].
- **[C]** A 2022 project blog post states that the external SMT solver (Z3) used for the analysis was removed to avoid dependencies. As a result, the NW example did not work in the version merged at the time [R10]. Current status is [?].
- **[C]** Futhark also has a multicore CPU backend: `futhark multicore` "translates a Futhark program to multithreaded C code" [R26]. The SC22 evaluation used only NVIDIA A100 and AMD MI100 GPUs [R9]. Whether the memory optimizations apply and pay off on the CPU backend was **not** verified.
- **Relevance [H]:** Futhark is the **closest prior art** for *provably safe* buffer reuse from high-level array semantics, with uniqueness types playing the role that ownership would play in Velocity. Velocity must show what, if anything, it adds: CPU focus, joint rather than post-hoc memory decisions, an imperative or ownership surface language, or a different cost model. Otherwise it risks reproducing Futhark. Futhark should be a specialist baseline where feasible (requires owner approval of the dependency).

### 3.6 Mojo

- **[C]** Mojo's argument conventions include the default (immutable reference), `mut`, `var` (ownership), `ref`, `out` and `deinit`. Mojo "enforces *argument exclusivity* for mutable references": a mutable reference may not alias other references, except for register-passable trivial types [R11].
- **[C]** Mojo uses an "as-soon-as-possible" (ASAP) destruction policy: "At compile time, Mojo determines the last use of each value", and destroys it then [R12].
- **[C]** Modular announced Mojo 1.0 on **2026-08-11**: "Today, the Mojo language officially reaches 1.0" [R28]. That post says the standard library was already open source and that Modular would "open source the Mojo compiler and toolchain in 2026" [R28].
- **[C]** On **2026-08-18**, Modular's dedicated announcement "Mojo🔥 is now open source!" states that the "source code for the Mojo compiler, tooling" is in the `modular` GitHub repository, **`modular/modular`** (<https://github.com/modular/modular>), licensed under "the Apache 2.0 license (with LLVM exceptions)" [R29].
- **[C]** The same post gives **`KGEN:mojo`** as the compiler build target: `./bazelw run --config=build-mojo KGEN:mojo -- run hello.mojo` [R29]. The V-001b source review below pins the relevant commit, files and lines [R31].
- **[C, secondary]** News reports corroborate these dates [R13, R14, R15]. Two of them also report that Qualcomm acquired Modular, Mojo's developer [R13, R14].
- **[C, secondary]** Mojo is described as "the first language fully built on MLIR" by an independent ORNL evaluation [R27]. This was not confirmed from a primary Modular source this session.
- **[C, source inspection]** At `modular/modular@3c78c10`, the [pipeline](https://github.com/modular/modular/blob/3c78c10e2ae5d611d0851362842984695fb80219/Mojo/lib/Compiler/Pipeline/Pipeline.cpp#L26-L50) runs borrow and lifetime checks before LIT lowering; [LowerLIT](https://github.com/modular/modular/blob/3c78c10e2ae5d611d0851362842984695fb80219/Mojo/lib/LowerLIT/LowerLIT.cpp#L204-L219) removes explicit ownership markers. The compiler does use ownership conventions elsewhere: [argument lowering](https://github.com/modular/modular/blob/3c78c10e2ae5d611d0851362842984695fb80219/Mojo/lib/Transforms/LowerArgConventions.cpp#L249-L297) can turn eligible owned or deinit memory arguments into owned register arguments. That is an ownership-aware lowering decision, not evidence of whole-pipeline planning [R31].
- **[C, upstream test expectation]** The inspected [stack reuse decision](https://github.com/modular/modular/blob/3c78c10e2ae5d611d0851362842984695fb80219/Mojo/lib/Transforms/StackReuse.cpp#L319-L359) uses tracked aliases, value equivalence and dominance (whether the reusable allocation is available on every path to the use), without directly querying those explicit ownership marker operations. The [`load_through_reused_copy` case](https://github.com/modular/modular/blob/3c78c10e2ae5d611d0851362842984695fb80219/Mojo/test/kgen/transforms/stack-reuse.mlir#L27-L43) expects three slots to reduce to one. This is one path; earlier ownership-aware lowering may still affect it indirectly. The upstream test was read, not rerun [R31].
- **Relevance [H]:** Neither this path nor its test establishes whether Mojo chooses among whole-pipeline fusion/storage plans using ownership facts. Velocity must still demonstrate a workload and differentiate against existing work; a slot elimination alone is not evidence of novelty.

### 3.7 Related research on fusion, storage and scheduling

| Work | What it contributes **[C]** unless marked | Bearing on Velocity [H] |
|---|---|---|
| Kennedy & McKinley, LCPC 1993 [R16] | Loop fusion and distribution to maximize parallelism and improve data locality; the abstract includes "a proof that performing fusion to maximize data locality is NP-hard". | Classical foundation; fusion legality and profitability are long-studied, and optimal fusion for locality is hard. |
| Darte, *Parallel Computing* 2000 [R17] | Analyses the computational complexity of loop-fusion optimization problems [C]; that several formulations are NP-complete is [K] (full text not readable this session). | Optimal joint planning is unlikely to be cheap. Expect heuristics, search or restricted domains, and report planning time separately. |
| Darte, Schreiber & Villard, lattice-based memory allocation [R18] | Modular (lattice-based) mappings that reuse memory for array elements whose live ranges do not overlap (an approach often called array contraction). | Prior art for the *storage* half of joint planning. Velocity should reuse this theory rather than reinvent it. |
| Bondhugula et al. (Pluto), PLDI 2008 [R19] | Automatic polyhedral transformation for tiling and fusion, for parallelism and locality. | Affine-loop alternative to Halide-style scheduling; Polly brings related techniques to LLVM [K]. |
| Mullapudi, Vasista & Bondhugula (PolyMage) [R20] | Automatic grouping, fusion and tiling of image-processing pipelines (ASPLOS 2015). | Automatic stage-grouping heuristic; an early automated alternative to hand-written Halide schedules. |
| Chen et al. (TVM), OSDI 2018 [R21] | End-to-end compiler for deep learning, addressing "high-level operator fusion" and "memory latency hiding". | Shows cost-model-driven scheduling at scale for tensor workloads. Domain is ML operators, not general native programs. |
| Baghdadi et al. (Tiramisu), CGO 2019 [R22] | Polyhedral compiler whose scheduling language separates algorithms, loop transformations, data layouts and communication. | Explicit data-layout and communication scheduling. User-directed rather than automatic. |
| Palkar et al. (Weld), CIDR 2017 [R23] | Common runtime IR for fusing across data-analytics libraries [K for details]. | Fusion *across library boundaries*, a problem a native language with libraries also faces. |
| Ikarashi et al. (Exo), PLDI 2022 [R24] | User-schedulable language for hardware accelerators ("exocompilation"). | Counterpoint design: expose the schedule to experts rather than automate it. |

## 4. Candidate gaps (all **[H]**)

Each gap lists the closest prior art and what would show that the gap is **not** real.

**Status rule (owner review, 2026-11-30):** all four gaps stay **open hypotheses**. A gap may be confirmed or rejected only after (1) a specific workload has been named and (2) evidence shows what an existing compiler actually does with that workload. The V-001 probes are toy kernels. They do not meet this bar for any gap.

**G1. Temporaries in general-purpose native code.** In mainstream native toolchains, staged array code that materializes intermediate buffers keeps them, and producer/consumer loops are not fused by default (probes P1–P3 [L]). DSLs and IR frameworks solve this inside their own domains (Halide, PolyMage, Futhark, TVM, MLIR/linalg).
- *Closest prior art:* Halide, Futhark, MLIR bufferization.
- *Not real if:* hand-fused C++ shows no measurable runtime or peak-memory benefit over idiomatic staged C++ on the selected workloads (RQ1). In that case there is no headroom to capture.

**G2. Phase ordering of fusion and memory decisions.** Several systems decide fusion first and memory later (MLIR fusion → bufferization → deallocation; Futhark's short-circuiting is an automated pass over memory-annotated IR [R9]; that it runs *after* fusion is an inference, not stated in the paper). Halide's schedule couples them, but the user or autoscheduler must choose within Halide's model.
- *Closest prior art:* Halide autoschedulers [R7], PolyMage [R20]. At `llvm/llvm-project@c13b748` (MLIR 18.1.3), [One-Shot’s in-place decision](https://github.com/llvm/llvm-project/blob/c13b7485b87909fcf739f62cfa382b55407433c0/mlir/lib/Dialect/Bufferization/Transforms/OneShotAnalysis.cpp#L1000-L1016) chooses out-of-place on a write to a non-writable buffer or a read-after-write conflict. In the [upstream conflict example](https://github.com/llvm/llvm-project/blob/c13b7485b87909fcf739f62cfa382b55407433c0/mlir/test/Dialect/Bufferization/Transforms/one-shot-bufferize.mlir#L100-L119), a later read of the original tensor forces a copy. [Ownership-based deallocation](https://github.com/llvm/llvm-project/blob/c13b7485b87909fcf739f62cfa382b55407433c0/mlir/docs/Bufferization.md#L293-L325) is downstream in the documented pipeline. This is a source inspection and upstream expectation, not a local test or a claim about every possible MLIR pass pipeline [R32].
- *Not real if:* a phase-ordered planner matches a joint planner within measurement uncertainty on all selected workloads (RQ2), or Halide's autoscheduler already matches the best plan found.

**G3. Ownership as planner input, not just alias input.** Futhark’s uniqueness types already support in-place updates and memory reuse. Mojo uses ownership conventions in argument lowering, but the inspected stack-reuse decision does not directly query explicit ownership markers (section 3.6). The open question is whether ownership facts change the choice among legal whole-pipeline plans when other analysis inputs are held fixed.
- *Closest prior art:* Futhark [R8, R9], Mojo [R31] and MLIR bufferization [R32].
- *Not real if:* ownership facts enable no buffer eliminations beyond what `restrict`/`noalias` already gives LLVM on the test corpus, or Futhark's analysis already covers every corpus case (RQ3).

**G4. Explicit numeric contract for planner transformations.** Fusion can change floating-point results when it enables FMA contraction across formerly separate statements, and reordering changes reduction results. A planner needs an explicit, testable policy for what it may change.
- *Closest prior art:* per-instruction fast-math flags in LLVM [K]; Halide `strict_float` [R25].
- *Status:* a requirement for V-002, not a research contribution by itself.

## 5. Proposed falsifiable research questions

The experimental designs below follow the owner's review of 2026-11-30. All of them follow `docs/BENCHMARK_PROTOCOL.md`: medians with variability, raw data kept, compile time reported separately from run time. **No measurements have been taken against any threshold here.**

### RQ1 — Is there room to improve? (first experiment; uses V-002/V-003/V-004)

*Design:* compare **optimized, idiomatic C++** with a **hand-tuned version of the same algorithm**, on the same CPU. If the gap is repeatable, there is something worth automating. RQ1 is the first experiment, and RQ2/RQ3 are not started unless RQ1 passes.

- *Equivalence first:* both versions must use the same algorithm, and their outputs must be checked for equivalence before any timing. The tolerance, or a requirement of bit-identical output, is fixed in V-002.
- *Measurement:* **peak live temporary bytes** and **runtime**, both reported for **every** kernel so that regressions stay visible. Timings are repeated so that the difference can be shown to exceed run-to-run noise. The exact noise criterion (for example, a confidence interval on the runtime ratio) is fixed in V-002.
- *Owner-proposed go/no-go threshold (proposed decision threshold, not a measured result):* proceed past RQ1 if, on **at least two preselected CPU kernels**, the hand-tuned version uses **≥ 20 % fewer peak live temporary bytes** *or* takes **≥ 10 % less runtime** than the optimized baseline, with the difference exceeding noise.
- *Owner decision (2026-12-03, PR #2 review; scoring rule recorded in ADR-0002, which is still Proposed):* the threshold above is amended for RQ1. Memory savings are reported for both kernels, and success requires **≥ 10 % less runtime, beyond noise, on at least one** preselected kernel. The memory criterion alone no longer passes RQ1, because both kernels meet it by construction. See `experiments/V-001/PLAN.md` section 7.
- *First kernel (owner proposal):* a **separable moving-average (box-filter) image pipeline**. Its output is easy to check. Both versions use the same separable algorithm. Version A writes a full intermediate image of horizontal sums. Version B keeps only the rows that the vertical pass still needs (a rolling buffer).
- *Research target in one sentence:* **can the compiler discover when it is safe and worthwhile to replace a full-image temporary with a rolling buffer?**
- *Falsified if:* fewer than two of the preselected kernels meet either threshold with a difference beyond noise. Then G1 offers no headroom on these workloads, and the workload choice must be revisited before any compiler work.
- *Note for V-002 **[H]**:* by construction, version B's temporary is about (window rows)/(image rows) of version A's. For any realistic image height, the box-filter kernel should therefore pass the memory criterion analytically, whatever its runtime. Under the "or" rule, this kernel tests mainly whether the rolling buffer is worth its runtime cost, so the second preselected kernel should be one where the memory outcome is not settled by construction. This has not been measured.

### RQ2 — Does joint planning help?

*Design:* compare **two versions of the same planner**. Both get the **same legal transformations and the same search budget**. One chooses fusion and buffer reuse **together**. The other chooses them **in sequence** (fusion first, then buffer reuse).

- *Measurement:* both versions emit code for the same preselected kernels. Report peak live temporary bytes (exact) and runtime (with uncertainty) for every kernel, and report planning time separately.
- *Falsified if:* the sequential version matches the joint version within measurement uncertainty on every kernel.
- *Additional check:* where a kernel is expressible in Halide, also compare with Halide's autoscheduler [R7]. If Halide matches the joint planner, record a negative result for novelty in that domain.

### RQ3 — Do ownership facts help?

*Design:* run **the same planner twice**. In one run, supply **proven** ownership facts. In the other, withhold them. Correctness must hold in both runs. Record the **first case where the ownership information changes the plan**, and what it saves.

- *Measurement:* the changed plan decision, its saving in peak live temporary bytes, copies and runtime, and output correctness against a reference oracle in both runs. The corpus includes deliberate aliasing **negative cases**, where the planner must not reuse a buffer.
- *Falsified if:* across the corpus, withholding ownership facts never changes the plan. RQ3 is also unresolved for novelty if every change is also obtained by existing analyses (MLIR bufferization's in-place analysis [R30], or Futhark's uniqueness- and LMAD-based analysis [R9]). "We avoided a copy" is not enough by itself.

## 6. Implications and recommendations for upcoming tasks (all **[H]**, not decisions)

1. **V-002 workload choice:** the owner proposes the separable moving-average pipeline (RQ1) as the first kernel. RQ1 needs at least two preselected kernels. A candidate second kernel, expressible in C++, Rust **and** Halide, is a two-pass separable 3×3 blur, then a pointwise map, then a full reduction, over `f32` 2-D arrays. V-002 should preselect both kernels before any measurement.
2. **V-002 numeric policy must state:** FMA contraction (`-ffp-contract=off` versus on), reduction order (fixed sequential, or a fixed tree), NaN/Inf handling, and tolerance for any reordered variant.
3. **Baselines:** hand-fused C++ (V-004) is required. Halide and Futhark are the natural specialist baselines (sections 3.4 and 3.5), but installing them is a new dependency that needs owner approval.
4. **Novelty check before Phase 2 (V-001b; scope approved by the owner on 2026-11-30):** a source-level check with **one deliverable**: a pinned source location (repository, commit, file and line) and a small example showing **whether ownership information reaches the code that selects a plan**, in Mojo and, where relevant, in MLIR bufferization. Start from Modular's announcements [R28, R29] and the `KGEN:mojo` target in `modular/modular`. Avoiding a copy alone does not settle novelty, because MLIR already analyzes buffer reuse [R30].
5. **Backend:** nothing here forces a backend choice. LLVM (direct) and MLIR remain candidates, and adopting either is an ADR decision.

## Limitations of this review

- Not exhaustive. It does not cover, for example: XLA/OpenXLA fusion and buffer assignment, Polly, TACO, Taichi, JAX, Numba, Lift/RISE/ELEVATE, DNNFusion, Ansor, or the Halide autoschedulers other than Adams 2019 (e.g. Mullapudi 2016, Li 2018, Anderson 2021).
- Several technical details are [K] (background knowledge, not re-verified). They are marked and should be checked before they support a decision.
- The inspected Mojo and MLIR paths are pinned [R31, R32]; this is not an exhaustive compiler audit or workload-level proof. Futhark CPU-backend behaviour remains unverified at source level.
- The local probes are four toy kernels on one machine and one version of each compiler. They are not evidence about performance, and not about compiler behaviour in general.
- Paper results quoted [C] are the authors' claims under their own setups. They were not reproduced here.

## References

Accessed 2026-11-25 unless stated otherwise. A URL is the copy consulted, not necessarily the canonical publisher page. Bibliographic details were cross-checked by an independent audit pass in the same session.

- **[R1]** C. Lattner, V. Adve. "LLVM: A Compilation Framework for Lifelong Program Analysis & Transformation." CGO 2004. <https://llvm.org/pubs/2004-01-30-CGO-LLVM.html>
- **[R2]** C. Lattner et al. "MLIR: Scaling Compiler Infrastructure for Domain Specific Computation." CGO 2021. doi:10.1109/CGO51591.2021.9370308. Preprint (titled "MLIR: A Compiler Infrastructure for the End of Moore's Law"): <https://arxiv.org/abs/2002.11054>
- **[R3]** MLIR documentation. "Ownership-based Buffer Deallocation." <https://mlir.llvm.org/docs/OwnershipBasedBufferDeallocation/>
- **[R4]** R. Jung, J.-H. Jourdan, R. Krebbers, D. Dreyer. "RustBelt: Securing the Foundations of the Rust Programming Language." POPL 2018 (PACMPL 2(POPL)). <https://plv.mpi-sws.org/rustbelt/popl18/>
- **[R6]** J. Ragan-Kelley, C. Barnes, A. Adams, S. Paris, F. Durand, S. Amarasinghe. "Halide: A Language and Compiler for Optimizing Parallelism, Locality, and Recomputation in Image Processing Pipelines." PLDI 2013. <https://people.csail.mit.edu/jrk/halide-pldi13.pdf>
- **[R7]** A. Adams, K. Ma, L. Anderson, R. Baghdadi, T.-M. Li, M. Gharbi, B. Steiner, S. Johnson, K. Fatahalian, F. Durand, J. Ragan-Kelley. "Learning to Optimize Halide with Tree Search and Random Programs." ACM TOG 38(4), SIGGRAPH 2019. <https://halide-lang.org/papers/autoscheduler2019.html>
- **[R8]** T. Henriksen, N. G. W. Serup, M. Elsman, F. Henglein, C. E. Oancea. "Futhark: Purely Functional GPU-Programming with Nested Parallelism and In-Place Array Updates." PLDI 2017, pp. 556–571. <https://www.futhark-lang.org/publications/pldi17.pdf>
- **[R9]** P. Munksgaard, T. Henriksen, P. Sadayappan, C. Oancea. "Memory Optimizations in an Array Language." SC22. <https://www.futhark-lang.org/publications/sc22-mem.pdf>
- **[R10]** Futhark blog. "Array short-circuiting." 2022-11-03. <https://futhark-lang.org/blog/2022-11-03-short-circuiting.html>
- **[R11]** Mojo Manual. "Ownership." <https://mojolang.org/docs/manual/values/ownership.md>
- **[R12]** Mojo Manual. "Death of a value." <https://mojolang.org/docs/manual/lifecycle/death.md>
- **[R13]** The Register, 2026-08-12. "Modular's Mojo programming language hits 1.0 milestone." <https://www.theregister.com/ai-and-ml/2026/08/12/modulars-mojo-programming-language-hits-10-milestone/5286545>
- **[R14]** Phoronix, 2026-08-18. "Modular's Mojo Language Now Open-Source Following Qualcomm Acquisition." <https://www.phoronix.com/news/Modular-Mojo-Open-Source>
- **[R15]** S. Willison, 2026-08-18. "Mojo is now open source." <https://simonwillison.net/2026/Aug/18/mojo-is-now-open-source/>
- **[R16]** K. Kennedy, K. S. McKinley. "Maximizing Loop Parallelism and Improving Data Locality via Loop Fusion and Distribution." LCPC 1993, LNCS. doi:10.1007/3-540-57659-2_18. <https://cs.utexas.edu/~mckinley/papers/lcpc-1993.pdf>
- **[R17]** A. Darte. "On the Complexity of Loop Fusion." *Parallel Computing* 26(9):1175–1193, 2000. doi:10.1016/S0167-8191(00)00034-X. <https://hal-lara.archives-ouvertes.fr/hal-02101854/document>
- **[R18]** A. Darte, R. Schreiber, G. Villard. "Lattice-Based Memory Allocation." IEEE Transactions on Computers 54(10):1242–1257, 2005 (conference version: CASES 2003, pp. 298–308). <https://perso.ens-lyon.fr/gilles.villard/BIBLIOGRAPHIE/PDF/DarteSchreiberVillard.pdf>
- **[R19]** U. Bondhugula, A. Hartono, J. Ramanujam, P. Sadayappan. "A Practical Automatic Polyhedral Parallelizer and Locality Optimizer." PLDI 2008, pp. 101–113. <https://www.ece.lsu.edu/jxr/pluto/>
- **[R20]** R. T. Mullapudi, V. Vasista, U. Bondhugula. "PolyMage: Automatic Optimization for Image Processing Pipelines." ASPLOS 2015. <https://www.iisc.ac.in/polymage/>
- **[R21]** T. Chen, T. Moreau, et al. "TVM: An Automated End-to-End Optimizing Compiler for Deep Learning." OSDI 2018, pp. 578–594. <https://www.usenix.org/conference/osdi18/presentation/chen>
- **[R22]** R. Baghdadi, J. Ray, M. Ben Romdhane, E. Del Sozzo, A. Akkas, Y. Zhang, P. Suriana, S. Kamil, S. Amarasinghe. "Tiramisu: A Polyhedral Compiler for Expressing Fast and Portable Code." CGO 2019. <https://arxiv.org/abs/1804.10694>
- **[R23]** S. Palkar et al. "Weld: A Common Runtime for High Performance Data Analytics." CIDR 2017. <https://commit.csail.mit.edu/papers/2017/cidr_weld.pdf>
- **[R24]** Y. Ikarashi, G. Bernstein, A. Reinking, H. Genc, J. Ragan-Kelley. "Exocompilation for Productive Programming of Hardware Accelerators." PLDI 2022. <https://dspace.mit.edu/handle/1721.1/146372>
- **[R25]** Halide API documentation. `halide_target_feature_t` (`strict_float`). <https://halide-lang.org/docs/api/generated/halide_target_feature_t.html>
- **[R26]** Futhark documentation. "futhark-multicore." <https://futhark.readthedocs.io/en/latest/man/futhark-multicore.html>
- **[R27]** W. F. Godoy et al. (ORNL). "Mojo: MLIR-Based Performance-Portable HPC Science Kernels on GPUs for the Python Ecosystem." arXiv:2509.21039. <https://arxiv.org/pdf/2509.21039> (secondary source for the MLIR claim; author list beyond first author not checked)

- **[R28]** Modular Team. "Modular 26.5: Mojo 1.0 is here!" Modular blog, 2026-08-11. Accessed 2026-11-30. <https://www.modular.com/blog/modular-26-5-mojo-1-0-is-here>
- **[R29]** Modular Team. "Mojo🔥 is now open source!" Modular blog, 2026-08-18. Accessed 2026-12-02. <https://www.modular.com/blog/mojo-open-source>
- **[R30]** MLIR documentation. "Passes", section `-one-shot-bufferize`. Accessed 2026-12-02. <https://mlir.llvm.org/docs/Passes/#-one-shot-bufferize>

- **[R31]** Modular, `modular/modular@3c78c10e2ae5d611d0851362842984695fb80219`. Pinned compiler sources and the stack-reuse fixture linked in section 3.6; inspected 2026-12-11. <https://github.com/modular/modular/tree/3c78c10e2ae5d611d0851362842984695fb80219>
- **[R32]** LLVM Project, `llvm/llvm-project@c13b7485b87909fcf739f62cfa382b55407433c0` (LLVM/MLIR 18.1.3). Pinned One-Shot source, conflict fixture and bufferization documentation linked under G2; inspected 2026-12-11. <https://github.com/llvm/llvm-project/tree/c13b7485b87909fcf739f62cfa382b55407433c0>

(R5 intentionally unused; numbering kept stable for review comments. R28–R30 added in the 2026-11-30 revision. In the 2026-12-02 revision, R29 was changed from the ModCon recap to Modular's dedicated open-source announcement, and R30 was fetched and pinned to the `-one-shot-bufferize` section.)
