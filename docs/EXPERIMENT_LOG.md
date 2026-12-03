# Experiment log

Use one entry per run with: experiment ID, commit hash, environment/toolchain, dataset/seed, semantics, build flags, commands, correctness output, raw-result path, statistical summary and limitations.

**No experiments have been run as of the initial starter package.**

## 2026-11-25 — V-001 compiler-behaviour probes (static inspection; **not a benchmark**)

- ID: V-001-probes. Source commit: `3d03d6a` (files under `experiments/probes/V-001/`).
- Environment: x86_64, Intel Xeon @ 2.30 GHz, 2 vCPU cloud container (Linux 6.18). Ubuntu clang 18.1.3, LLVM `opt` 18.1.3, gcc 13.3.0, rustc 1.97.0.
- Command: `experiments/probes/V-001/run_probes.sh`. Flags: clang/gcc `-O3`; rustc `-C opt-level=3`; LLVM pipelines as written in the script.
- Inputs: none (compile-only). Semantics: `f32` elementwise, no fast-math.
- Output (verbatim summary): P1 `loop-fusion` absent from default O3 pipeline; P2 two vectorized loop bodies at O3, two loop latches after explicit `loop-fusion`; P3 one `malloc` call site (clang, gcc) and one `__rust_alloc` call site in `g` (none in hand-fused `g_fused`); P4 `noalias` on both slice parameters.
- Raw results: stdout only (reproduced in `experiments/probes/V-001/README.md`). No timing taken.
- Limitations: single toy kernels, one version per compiler, static counts only. P2's cause not diagnosed. Says nothing about runtime performance.


## 2026-12-02 — Experiment V-001 defined (plan only; **no runs**)

- `experiments/V-001/PLAN.md` (task V-002) defines kernels K1/K2, inputs, shapes, numeric policy, oracle, measurement protocol and failure criteria. `experiments/V-001/reference.py` is the bit-exact Python oracle.
- Only unit tests were executed (`python -m unittest discover -s tests -v`, 39 passed). Peak-temporary figures in PLAN.md are analytic predictions, not measurements.
- Environment observed (for the record, not used for any measurement): Intel(R) Xeon(R) Processor @ 2.10GHz, 2 vCPU, L2 4 MiB ×2, L3 260 MiB, AVX-512, ~8 GB RAM, CPU governor not exposed; Python 3.13.18, Ubuntu clang 18.1.3, g++ 13.3.0. This differs from the 2026-11-25 probe host (2.30 GHz Xeon).

## 2026-12-03 — Oracle divisor check (correctness reproduction; **not a benchmark**)

- Purpose: reproduce the owner-reported K1 divisor rounding defect in `experiments/V-001/reference.py`.
- Case: all-ones input, r = 2048 (k = 4097). Horizontal sums 4097, vertical sum 16,785,408 (binary32), divisor `(float)16785409 = 16785408.0f`.
- Commands: Python emulation (old and fixed oracle); numpy 2.5.3 `np.float32(acc) / np.float32(k*k)`; a C++ program built with `clang++ -std=c++20 -O3 -ffp-contract=off -fno-fast-math` (Ubuntu clang 18.1.3) and with `g++` 13.3.0 using the same flags, printing the result's bits.
- Output: old oracle `0x3F7FFFFF`; numpy, clang++ and g++ `0x3F800000`; fixed oracle `0x3F800000`, both from the pinned arithmetic and end to end through `k1_element` (about 2.3 s in Python).
- Limitations: one input pattern. The C++ check is a scratch program (not committed) that mirrors the test's arithmetic, not the V-003 harness. No timing.

