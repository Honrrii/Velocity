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

## 2026-12-04 — V-003 harness correctness checks (version A only; **not a benchmark**)

- Task V-003, branch `claude/V-003-cpp-harness` (draft PR). Files: `experiments/V-001/harness/`.
- Environment: Intel(R) Xeon(R) Processor @ 2.10GHz, 2 vCPU, L3 260 MiB, AVX-512, about 7 GiB RAM, cloud container; Ubuntu clang 18.1.3, g++ 13.3.0, Python 3.13.18.
- Builds: `experiments/V-001/harness/build.sh` (`-std=c++20 -O3 -ffp-contract=off -fno-fast-math -Wall -Wextra`), plus `--native` (adds `-march=native`) and `COMPILERS=g++ ... --sanitize` (ASan + UBSan). No compiler warnings.
- Commands and output:
  - `check.py --binary <build>/<cxx>/v001_harness --levels 1,2,4,5,large --shapes S,M,L,N` → **429 passed, 0 failed** for clang++ and for g++.
  - Default checks (levels 1, 2, 4 at S and N, 5, large) → 413 passed, 0 failed for `clang++-native`, `g++-native` and `g++-sanitize` (no sanitizer reports).
  - `objdump -d kernels_a.o | grep -c 'vfmadd\|vfnmadd\|vfmsub'` → 0 for all four primary and native builds.
  - Large-window case (all ones, 4097 × 4097, r = 2048) → `3f800000` with both compilers, matching the 2026-12-03 reproduction.
  - Measured peak temporary bytes equal the PLAN.md formulas in every run (the harness exits with status 3 otherwise).
  - Mutation checks: 10 injected defects (scratch copies, g++) were each detected; see `docs/STATUS.md`.
- Raw results: none. The `time` command ran only as a format smoke test (unit test, and once on the sanitizer build); its numbers are not results and were not kept.
- Limitations: version B does not exist, so level 3 and every A/B comparison are pending (V-004). Level 4 samples 1,000 K1 positions and 64 K2 rows per shape, not every element.

## 2026-12-04 — V-003 revised after owner review (correctness and static code inspection; **not a benchmark**)

- Same host as the earlier 2026-12-04 entry. Builds: `build.sh` (variant primary), `--native`, `COMPILERS=g++ ... --sanitize`; build ids are printed by `v001_harness info`.
- `check.py --shapes S,M,L,N` → 429 passed, 0 failed (clang++ 18.1.3, g++ 13.3.0). Native builds and the g++ sanitizer build → 413 passed each. `v001_harness selftest` → ok for all five builds.
- Review item 6 (static only): before the change, `k1_a` contained 2 (clang++) and 3 (g++) integer `div` instructions, from `(y + dy) % slots` in the `dy` loop, which runs once per `W−k+1` float additions. After the change, there are 0, and the same row loops are reported vectorized (clang `-Rpass=loop-vectorize`, g++ `-fopt-info-vec-optimized`). Whether the division had a measurable runtime cost was not timed.
- `time` ran only in unit tests and format smoke tests; no numbers were kept or reported.

## 2026-12-04 — V-004: versions A+ and B, correctness and static code inspection (**not a benchmark**)

- Task V-004 phases 1–3, branch `claude/V-004-aplus-b` (draft PR); ADR-0003 (Proposed). Host as in the earlier 2026-12-04 entries (Intel Xeon @ 2.10 GHz, AVX-512, cloud container); Ubuntu clang 18.1.3, g++ 13.3.0, Python 3.13.18.
- Builds: `build.sh` (primary: clang++ `cf125965a1151846`, g++ `f799217602a72dfa`), `--native` (clang++ `ab3a8d887a78c932`, g++ `2dab9b2d0dcceaf3`), `COMPILERS=g++ ... --sanitize` (`04473266534c4647`). The ids are reproducible: identical sources and flags rebuilt in a separate directory gave the same ids.
- Commands and output:
  - `check.py --binary <primary> --shapes S,M,L,N` → 2,163 passed, 0 failed (clang++ and g++). This covers levels 1–5 for A, A+ and B with poisoned allocations, and level 3 by `compare` at the small, boundary and full shapes.
  - Default `check.py` → 2,099 passed for each native build and the sanitizer build; `--levels 3 --shapes M` on the sanitizer build → 852 passed; no ASan/UBSan reports.
  - `v001_harness selftest` → ok on all five builds (ring-schedule audit, fused-helper equivalence, Williams properties, overflow guards).
  - `objdump`: 0 FMA and 0 integer-division instructions in `kernels_a.o`, `kernels_aplus.o` and `kernels_b.o` (primary and native, both compilers). The `kernels_a.o` disassembly hash is unchanged from `main` (clang++ `b4fed48f062639e3`, g++ `20a9988d00a05cf1`). `memset` references: A 8 vs A+ 4 (clang++), A 6 vs A+ 2 (g++), that is, exactly the 4 value-initialized temporaries.
  - Mutation sweep, 14 defects in scratch copies (g++): all detected by `check.py` and/or `selftest`.
- Raw results: none. `time` ran only in unit tests and format smoke runs; no timing value was kept or reported. **Formal benchmarking is on hold until the owner accepts ADR-0003.**
- Limitations: the poison method detects only uninitialized reads that reach a checked output. The clang sanitizer build cannot link here. Code-alignment effects between translation units are not controlled.

## 2026-12-04 — V-004 revision 2 after the owner's PR #4 review (correctness, memcheck, synthetic analysis; **not a benchmark**)

- Same host and toolchain as above; Valgrind 3.22.0 (system package, already installed).
- Builds: primary clang++ `f3a2eb8b19b72cf6`, g++ `ebef36d6e79cfbf0`; native clang++ `70650291e4af3333`, g++ `1276f4f540d12a5a`; uncounted clang++ `879200d6db9025be`, g++ `eeebf85ecdfdcda7`; sanitize g++ `3b105f8104e2f1d5`. Each directory has `v001_harness` (ordinary allocation) and `v001_check` (poisoning).
- Commands and output:
  - `check.py --shapes S,M,L,N`: 2,163 passed, 0 failed, on each of `v001_check` and `v001_harness` for both primary compilers.
  - Default `check.py`: 2,099 each on the native, uncounted and sanitizer builds; level 3 at M on the sanitizer build: 852.
  - `memcheck.sh <primary>/v001_harness`: 68 runs, no errors, for both compilers. On a mutant whose A+ skips the first `s1` row and whose B skips a ring prologue row, memcheck reported "Use of uninitialised value" (exit 99) without poisoning.
  - `objdump`: 0 FMA and 0 integer divisions in every kernel object. The A, A+ and B kernel objects are identical to revision 1 (and A to `main`).
  - Mutation sweep: 15 mutants caught.
  - Analysis script: 26 synthetic-data tests. The pre-registered 10,000-resample analysis of a synthetic dataset took 4.5 s.
- Raw results: none. `time` ran only in tests and smoke runs (small shapes, discarded). **Formal benchmarking is on hold until the owner accepts ADR-0003.**

## 2026-12-05 — V-004 revision 3: analysis safeguards, Valgrind CI, formal runner prepared (**no measurements**)

- No timing data. The changes concern the analysis, CI and the runner only; kernel code, numeric contract and thresholds are unchanged.
- `analyze.py` now refuses rows whose accounting fields do not match the independent formulas or their stated reasons, any timing seed other than 1, and invalid numerics. It reports `gate` and `statistical_interpretation` separately. All of this was checked on synthetic data only.
- `run_formal.py --dry-run` on the 2026-12-05 container (2 vCPU, about 7.9 GB available, load about 0.2): every environment check passed except "ADR-0003 accepted" (status Proposed) and "git tree clean" (uncommitted edits at the time). A formal invocation was refused (exit 2) and created no evidence directory.

## 2026-12-05 — analysis hardening after the review of PR #4 revision 3 (synthetic data only; **no measurements**)

- Five malformed-input cases reported by a reviewer were reproduced against `analyze.py` at the then-current head. Four returned `success`; one returned `invalid` with historical `pass`.
- After the fixes, the same inputs are refused (malformed build metadata, reversed rows, malformed quoting) or reported correctly: the invalid run gives *no conclusion* everywhere; the 9.1e307 / 8.9e307 times give ρ ≈ 0.978 and the gate is not met.
- Command: `V001_REQUIRE_VALGRIND=1 python -m unittest discover -s tests` → 162 passed.

