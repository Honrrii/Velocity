# Velocity research charter — v0.1

## Problem

Native languages provide powerful performance tools, but high-level numerical pipelines may obscure or complicate operation fusion, temporary-memory reuse, and scheduling decisions. We want to test if a compiler can preserve enough computation intent to plan these choices safely and efficiently.

## Hypothesis V-001 (unproven)

Jointly considering data dependencies, memory lifetimes, and execution scheduling can improve selected numerical/data-processing workloads relative to explicitly defined conventional baselines, with less manual optimization effort.

## Initial scope

- Numerical arrays, data transformations, reductions, and selected image-processing pipelines.
- CPU-first, initial development/test target x86-64.
- Learn from LLVM, MLIR, Rust, Halide, Futhark and related research before reproducing their capabilities.
- Focus on static correctness, predictable memory behavior, and reproducible measurement.

## Non-goals for early milestones

- General-purpose language parity with C++ or Rust.
- Automatically outperforming every program.
- GPU code generation, auto-distributed computing, unrestricted concurrency.
- Production-ready package manager, large standard library, or ABI stability.
- An LLM in the runtime or as a requirement for deterministic compilation.

## Success criteria

At each phase, demonstrate working, tested artifacts. Track usability separately from performance. Any performance claim requires equivalent algorithms, careful numeric semantics, optimized baselines, and repeated measurements.

## Decision policy

Architectural changes are proposed in ADRs, reviewed by the owner, then adopted. Claude implements bounded work and cannot approve its own research claims.
