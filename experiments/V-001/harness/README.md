# Experiment V-001 — C++ baseline harness (task V-003)

Status: **version A only**, correctness-checked. Version B (hand-tuned, rolling buffer) is task V-004. **No timing results exist.** The `time` command exists so that the raw-results format is fixed before any measurement, and it has only been smoke-tested.

Specification: [`../PLAN.md`](../PLAN.md). Bit-exact oracle: [`../reference.py`](../reference.py). Numeric policy: ADR-0002 (*Proposed*).

## Files

| File | Role |
|---|---|
| `v001.hpp` | SplitMix64 generator, value mapping, counting allocator (`TempVec`), per-row stage helpers shared by A and (later) B, analytic peak formulas |
| `kernels_a.cpp` | Version A of K1 (box filter) and K2 (blur → affine → 8-lane sum): staged, every intermediate a full image |
| `harness.cpp` | CLI: `gen`, `run` (correctness dumps and samples), `time` (raw CSV) |
| `build.sh` | Builds with the PLAN.md section 6 flags for each available compiler; writes `BUILD_INFO.txt` |
| `check.py` | PLAN.md section 5 levels 1, 2, 4, 5 and the large-window case, against `reference.py` |

## Build

```sh
experiments/V-001/harness/build.sh              # primary: clang++ and g++
experiments/V-001/harness/build.sh --native     # secondary: adds -march=native (reported only)
COMPILERS=g++ experiments/V-001/harness/build.sh --sanitize   # ASan + UBSan, correctness only
```

Primary flags (PLAN.md section 6): `-std=c++20 -O3 -ffp-contract=off -fno-fast-math`, plus `-Wall -Wextra`, which do not affect code generation. Output: `build/<compiler>[-variant]/v001_harness` (`build/` is git-ignored). `BUILD_INFO.txt` records the compiler version and the exact commands; this is the level 7 flag-audit record. Kernels and driver are separate translation units, so the timed call cannot be inlined into the timing loop. Version B must be compiled with the same command as `kernels_a.cpp`.

## Correctness

```sh
python experiments/V-001/harness/check.py --binary experiments/V-001/harness/build/clang++/v001_harness
python experiments/V-001/harness/check.py --binary experiments/V-001/harness/build/g++/v001_harness --levels 4 --shapes S,M,L,N
```

| PLAN.md level | Status here |
|---|---|
| 1 generator | `gen` output vs `reference.generate_image`, seeds 1–3 (the golden values are pinned in `tests/test_v001_reference.py`) |
| 2 full bit-exact, small shapes | 9×9, 12×17, 23×31, 31×8, 64×64; seeds 1–3; every K1 radius that fits; K2 row sums and total |
| 3 A ≡ B | **not yet**: needs version B (V-004) |
| 4 sampled, full shapes | K1: 1,000 positions; K2: 64 rows, and the total recomputed from all exported row sums. Positions are drawn with SplitMix64 seed `0xC0FFEE` in C++ and independently in Python, and must agree. Python evaluates the reference on a lazily generated image (`LazyImage`, using SplitMix64's closed form `state_n = seed + (n+1)·γ`), so shape L needs no 256 MiB Python list |
| 5 special values | NaN at (3, 4) and +Inf at (8, 10) in a 12×17 image; K1 r = 0, 1, 2 and K2 must match the reference bitwise and must contain NaN/Inf |
| 6 vs binary64 | Python-only, `tests/test_v001_reference.py` |
| 7 flag audit | `BUILD_INFO.txt`; `tests/test_v003_harness.py` checks every command carries the plan flags |
| extra | all-ones 4097×4097, r = 2048: the single output must be `0x3F800000`, which exercises `(float)(int64_t)k*k` rounding (backlog note 2026-12-03) |

Every `run` also checks that the counting allocator's measured peak equals the PLAN.md section 3 formula and that no temporary bytes leak; otherwise it exits with status 3 and the run is invalid.

## CLI

```text
v001_harness gen  SEED H W N        first N input values (row-major), as hex bit patterns
v001_harness run  k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
                  [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE] [--version A]
v001_harness time k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
                  [--launch L] [--warmup N] [--calls N] [--versions A]
```

Defaults: seed 1, radius 2, fill `splitmix`, warm-up 3, calls 21. Numbers are decimal, or hexadecimal with a `0x` prefix. Exit codes: 0 ok, 2 usage error (including version B, which does not exist yet), 3 measured peak ≠ formula, 4 I/O error.

## Output formats

All files begin with one header line, `# <schema> kernel=… version=… H=… W=… radius=… seed=… fill=… injects=… compiler=…`.

- **Dump, `v001-dump-1`.** K1: one line per output row, each value an 8-digit hex bit pattern, space-separated. K2: `row <y> <hex>` for every output row, then `total <hex>`.
- **Samples, `v001-samples-1`.** K1: `<y> <x> <hex>` for 1,000 sampled positions. K2: `<y> <hex>` for 64 sampled rows.
- **Raw timing results, `v001-raw-1` (CSV).** One row per kernel call, header

  ```text
  schema,kernel,version,H,W,radius,seed,compiler,launch,phase,call,seconds,minflt,peak_temp_bytes
  ```

  `phase` is `warmup` or `timed`; `call` counts from 0 within its phase and version; `seconds` is `std::chrono::steady_clock` around one kernel call; `minflt` is the `getrusage` minor-fault delta over that call; `peak_temp_bytes` is the counting allocator's peak for that call (radius is −1 for K2). Rows are appended, so the three launches of PLAN.md section 6 go into one file (`--launch 0`, `1`, `2`). With two versions the call order is ABBA-interleaved. Pin with `taskset -c 1` and record `lscpu`, `uname -a` and `BUILD_INFO.txt` next to the CSV. The statistics (bootstrap CI on the median ratio) are not implemented yet; they belong with V-004, when there is a ratio to compute.

## Design notes and limits

- **Loop structure.** Each stage is computed row by row, with `x` innermost (for example, `dst[x] += row[x+dx]` over `dx`), which PLAN.md section 0 rule 2 allows because every element still sees the specified sequence of rounded operations. This is the vectorizable form of the staged program. Version B is meant to call the same row helpers in `v001.hpp`, so that A and B differ only in the memory plan. A per-element accumulation order (for each `x`, loop over `dx`) would be an equally valid version A; it was not chosen because it would make A slower for reasons unrelated to the temporary. [H] This choice matters for RQ1 fairness and is listed for owner review in the PR.
- **Allocation.** Temporaries are `std::vector`s with a counting allocator. Value-initialization zero-fills them, as idiomatic code would; this cost and the page faults of a fresh large temporary are part of version A and are recorded (`minflt`), not hidden.
- **Aliasing.** The harness asserts that input and output do not overlap. Temporaries are fresh allocations, so they are disjoint from input and output by construction.
- **Complexity.** K1 A: `O(H·W·k)` additions, `4·H·(W−k+1)` temporary bytes. K2 A: `O(H·W)` work, peak `4·(2H−2)·(W−2)` bytes while `s1` and `s2` are both live.
- **Single-threaded.** The counters are not thread-safe, by design (PLAN.md section 0 rule 1).
- **Index arithmetic.** Sizes are `std::size_t`. `k1_vsum_row` takes `(y + dy) % slots`; for A, `slots = H`, so no wrap occurs.
- **Contraction audit [L, 2026-12-04].** `objdump -d kernels_a.o | grep -c 'vfmadd\|vfnmadd\|vfmsub'` gave 0 for all four builds (clang++ and g++, primary and `--native`; the native builds do use 256/512-bit vector registers). The `--native` builds also passed `check.py` levels 1, 2, 4 (S, N), 5 and the large-window case. This is a one-session observation, not a test: re-run it when flags or compilers change.
- **Sanitizers.** `--sanitize` works with g++ 13.3.0 (all checks passed, no reports, 2026-12-04). With Ubuntu clang 18.1.3 in the cloud container it fails to link because `libclang_rt.asan_cxx` is not installed; `COMPILERS=g++` avoids that.
- **Not covered.** Rust (V-005), version B (V-004), statistics.
