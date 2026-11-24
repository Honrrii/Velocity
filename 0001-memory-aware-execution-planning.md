# ADR-0001 — Research memory-aware execution planning

- Status: **Proposed** (requires human acceptance)
- Date: 2026-11-24
- Decision owner: Human project owner

## Context

New syntax or LLVM code generation alone does not imply better runtime performance. High-level pipelines can preserve useful dependency, shape, aliasing and lifetime information before lowering. Existing systems (including LLVM/MLIR, Halide, Futhark and Rust) already cover substantial parts of this design space.

## Proposed direction

Test **joint scheduling and memory planning** in an initially narrow numerical/array-processing domain. Evaluate operations fusion, buffer reuse and cache-local scheduling. Keep safety and reproducibility primary. Consider MLIR/LLVM as infrastructure after comparison with the simplest viable prototype.

## Alternatives

1. Build full general-purpose language immediately — high cost, weak evidence of advantage.
2. Build pure syntax frontend targeting LLVM — useful learning, but not itself a differentiator.
3. Develop optimization research lab with structured IR before complete language — **recommended**.

## Consequences/risks

- May reproduce capabilities of existing projects rather than improve them.
- Cost models may not generalize across CPUs/workloads.
- Lifetime/alias analysis can be conservative; safety cannot be inferred in all cases.
- Floating-point reassociation, reduction order and parallelism need explicit semantic policy.

## Validation

Establish reproducible comparison to idiomatic and hand-optimized C++/Rust plus relevant specialist tools; report failure cases and negative results.
