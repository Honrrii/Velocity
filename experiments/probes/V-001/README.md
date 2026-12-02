# V-001 compiler-behaviour probes

**What these are:** small, static inspections of the code that mainstream native
compilers generate for a two-stage array pipeline. They support specific
"locally observed" claims in `docs/RESEARCH_MATRIX.md`.

**What these are not:** benchmarks. Nothing here is timed, so it supports no
performance claim. Each probe uses one toy kernel on one toolchain version; a
different compiler version, flag set or kernel shape may behave differently.

## Run

```sh
experiments/probes/V-001/run_probes.sh
```

Set `OPT=/path/to/opt` if LLVM's `opt` is not on `PATH`.

## Probes

| ID | Source | Question |
|----|--------|----------|
| P1 | (generated) | Is LLVM's `loop-fusion` pass part of clang's default `-O3` pipeline? |
| P2 | `two_loops.c` | Are two `restrict`-qualified producer/consumer loops fused at `-O3`, or by an explicit `loop-fusion` pipeline? |
| P3 | `local_temporary.c`, `local_temporary.rs` | Is a function-local temporary buffer between two stages eliminated (no allocation) at `-O3` / `opt-level=3`? |
| P4 | `noalias.rs` | Does rustc mark `&mut [T]` / `&[T]` parameters `noalias` in LLVM IR? |

## Observed output (2026-11-25)

Environment: x86_64, Intel Xeon @ 2.30 GHz (2 vCPU cloud container),
Ubuntu clang 18.1.3, Ubuntu LLVM `opt` 18.1.3, gcc 13.3.0, rustc 1.97.0.

```
P1  loop-fusion: ABSENT from default O3 pipeline
P2  O3 vectorized loop bodies: 2 (not fused)
    explicit loop-fusion pipeline, loop latches: 2 (not fused)
P3  clang -O3: malloc call sites=1
    gcc -O3: malloc call sites=1
    rustc -C opt-level=3: __rust_alloc call sites: g=1 g_fused=0
P4  ptr noalias ... %y.0   (the &mut [f32] parameter)
    ptr noalias ... readonly ... %x.0   (the &[f32] parameter)
```

## Interpretation limits

- P2: why the explicit `loop-fusion` pass did not fuse these loops was **not
  diagnosed**. A likely cause is LLVM's legality and canonical-form requirements
  (for example, guard and trip-count equivalence), but that is a hypothesis. It
  does not show that LLVM can never fuse such loops.
- P3: keeping the allocation is semantically correct. The probe only shows that
  these compilers did not remove the temporary in this case, not that they
  never do.
- `two_loops.c` stores into `b`, which is a parameter and therefore observable,
  so in P2 only the loop structure is examined, not removal of `b`.
- Fusing the two statements in `local_temporary.*` by hand gives bit-identical
  results only if the compiler does not contract `a*2+1` into an FMA. The
  numeric policy for that is left to V-002.
