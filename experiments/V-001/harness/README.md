# Experiment V-001 — C++ baseline harness (task V-003)

Status: **version A only**, correctness-checked. Version B (hand-tuned, rolling buffer) is task V-004. **No timing results exist.** The `time` command exists so that the raw-results format is fixed before any measurement, and it has only been smoke-tested. Revised 2026-12-04 for the owner's review of PR #3 (items 1–8; see the PR).

Specification: [`../PLAN.md`](../PLAN.md). Bit-exact oracle: [`../reference.py`](../reference.py). Numeric policy: ADR-0002 (*Proposed*).

## Files

| File | Role |
|---|---|
| `v001.hpp` | SplitMix64 generator, value mapping, counting allocator (`TempVec`), per-row stage helpers shared by A and (later) B, analytic peak formulas |
| `kernels_a.cpp` | Version A of K1 (box filter) and K2 (blur → affine → 8-lane sum): staged, every intermediate a full image |
| `harness.cpp` | CLI: `gen`, `run` (correctness dumps and samples), `time` (raw CSV), `info` (build identity), `selftest` |
| `build.sh` | Builds with the PLAN.md section 6 flags for each available compiler; generates `build_info.cpp` (variant and build id); writes `BUILD_INFO.txt` |
| `check.py` | PLAN.md section 5 levels 1, 2, 4, 5 and the large-window case, against `reference.py` |

## Build

```sh
experiments/V-001/harness/build.sh              # primary: clang++ and g++
experiments/V-001/harness/build.sh --native     # secondary: adds -march=native (reported only)
COMPILERS=g++ experiments/V-001/harness/build.sh --sanitize   # ASan + UBSan, correctness only
```

Primary flags (PLAN.md section 6): `-std=c++20 -O3 -ffp-contract=off -fno-fast-math`, plus `-Wall -Wextra`, which do not affect code generation. Output: `build/<compiler>[-variant]/v001_harness` (`build/` is git-ignored). `BUILD_INFO.txt` records the variant, build id, compiler version and the exact, shell-quoted commands; this is the level 7 flag-audit record. Kernels, driver and the generated `build_info.cpp` are separate translation units compiled with one flag set, so the timed call cannot be inlined into the timing loop. Version B must be compiled with the same command as `kernels_a.cpp`. `BUILD_DIR`, the source path and compiler paths may contain spaces (every command is a quoted Bash array).

**Build identity.** Each build has a *variant* (`primary`, `native` or `sanitize`) and a 16-hex-digit *build id*: the start of a SHA-256 over the variant, the compiler's version line, the flags, the compiler's predefined macros under those flags (which records what `-march=native` resolved to on the build host), and the SHA-256 of each source file. The inputs are kept in `build_id_input.txt`. Both are compiled into the binary (`v001_harness info`) and written into every raw timing row, so primary and native rows, and rows from different sources or hosts, cannot be confused. Rebuilding the same sources with the same compiler and flags on the same host gives the same id.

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

Every `run` and every timed call also checks that the counting allocator's measured peak equals the PLAN.md section 3 formula and that no temporary bytes are still live after the call; otherwise the result is marked invalid and the exit status is 3. `v001_harness selftest` checks that the shared K1 vertical helper gives bit-identical rows with a full-image layout and with a k-row ring layout (the wrap path version B will use), and checks the overflow guards at their edges.

## CLI

```text
v001_harness gen  SEED H W N        first N input values (row-major), as hex bit patterns
v001_harness run  k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
                  [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE] [--version A]
v001_harness time k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
                  [--launch L] [--warmup N] [--calls N] [--versions A]
v001_harness info                   build variant, build id, compiler
v001_harness selftest               helper and overflow-guard self-checks
```

Defaults: seed 1, radius 2, fill `splitmix`, warm-up 3, calls 21. Numbers are decimal, or hexadecimal with a `0x` prefix. Exit codes: 0 ok, 1 selftest failure, 2 usage error, 3 a temporary-byte check failed (run invalid), 4 I/O error. Usage errors include: version B (does not exist yet); dimensions that are invalid for the kernel; any input, output or temporary byte count that overflows `size_t` or exceeds `PTRDIFF_MAX` (checked before anything is allocated or indexed); `time` from a `sanitize` build or a sanitizer-instrumented binary; `time` with `--fill ones` or `--inject`; `time` appending to a CSV whose header is not the current schema's. Sizes that are representable but larger than available memory are not rejected; they fail at allocation.

## Output formats

All files begin with one header line, `# <schema> kernel=… version=… H=… W=… radius=… seed=… fill=… injects=… compiler=…`.

- **Dump, `v001-dump-1`.** K1: one line per output row, each value an 8-digit hex bit pattern, space-separated. K2: `row <y> <hex>` for every output row, then `total <hex>`.
- **Samples, `v001-samples-1`.** K1: `<y> <x> <hex>` for 1,000 sampled positions. K2: `<y> <hex>` for 64 sampled rows.
- **Raw timing results, `v001-raw-2` (CSV).** One row per kernel call, header

  ```text
  schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,valid,invalid_reason
  ```

  | Column | Meaning |
  |---|---|
  | `input` | always `splitmix64`: the PLAN.md section 2 image for `seed`. `time` rejects `--fill ones` and `--inject`, so every timing input is reproducible from `seed`, `H`, `W` |
  | `build_variant`, `build_id` | from the build (see Build identity); `sanitize` builds cannot write rows |
  | `phase`, `call` | `warmup` or `timed`; `call` counts from 0 within its phase and version |
  | `seconds` | `std::chrono::steady_clock` around one kernel call |
  | `minflt` | `getrusage` minor-fault delta over that call |
  | `peak_temp_bytes`, `expected_peak_temp_bytes` | measured peak and the PLAN.md section 3 formula |
  | `live_temp_bytes_after` | temporary bytes still allocated when the call returned (must be 0) |
  | `valid`, `invalid_reason` | `1` and empty if both checks passed; otherwise `0` and `peak_mismatch`, `temp_leak` or `peak_mismatch;temp_leak` |

  Radius is −1 for K2. Both checks are read after each call, before the counters are reset for the next one. Any `valid=0` row makes the exit status 3 and makes the **whole run invalid**: analysis must exclude it, as PLAN.md section 7 requires (see `../results/README.md`). Rows are appended, so the three launches of PLAN.md section 6 go into one file (`--launch 0`, `1`, `2`); appending to a file with another header (for example `v001-raw-1`) is refused. With two versions the call order is ABBA-interleaved. Pin with `taskset -c 1`. Committed evidence goes in `experiments/V-001/results/<date>-<label>/` with the environment record and `BUILD_INFO.txt` copies (layout in `../results/README.md`). The statistics (bootstrap CI on the median ratio) are not implemented yet; they belong with V-004, when there is a ratio to compute.

## Design notes and limits

- **Loop structure.** Each stage is computed row by row, with `x` innermost (for example, `dst[x] += row[x+dx]` over `dx`), which PLAN.md section 0 rule 2 allows because every element still sees the specified sequence of rounded operations. This is the vectorizable form of the staged program. Version B is meant to call the same row helpers in `v001.hpp`, so that A and B differ only in the memory plan. A per-element accumulation order (for each `x`, loop over `dx`) would be an equally valid version A; it was not chosen because it would make A slower for reasons unrelated to the temporary. [H] This choice matters for RQ1 fairness and is listed for owner review in the PR.
- **Costs in version A besides the temporary's size (owner review item 8).** Version A is kept as the idiomatic staged program, but its runtime includes costs that are not the memory plan as such:
  - *Value-initialization.* `TempVec<float> hs(n)` zero-fills every element. The row helpers then write each element again (K1's `k1_hsum_row` even zeroes `dst` itself before accumulating), so every temporary is written at least twice. At shape L, K1 A zero-fills 268 MB per call and K2 A about 805 MB (`s1`, `s2`, `s3`) [analytic, from the section 3 sizes]. Skipping it is legal for these kernels, because every element is written before it is read.
  - *Fresh allocations.* Large temporaries are new allocations each call. With glibc they are typically served by `mmap`, so first touches page-fault (recorded as `minflt`) [K; not measured here].
  - *Counting-allocator instrumentation.* Each `allocate`/`deallocate` adds a few integer updates to a static counter. K1 A makes 1 allocation per call and K2 A makes 3, so this is a constant per-call cost that A pays more often than B will, not a per-element cost [H: negligible next to the work above, not measured].

  Consequently a future speedup of version B may come partly from avoided zero-filling, allocation and page faults, not only from cache locality. Results must not be attributed solely to memory planning. A stronger C++ control that keeps A's full-image plan but avoids redundant initialization is a backlog item for owner triage; version A is unchanged.
- **Aliasing.** The harness asserts that input and output do not overlap. Temporaries are fresh allocations, so they are disjoint from input and output by construction.
- **Complexity.** K1 A: `O(H·W·k)` additions, `4·H·(W−k+1)` temporary bytes. K2 A: `O(H·W)` work, peak `4·(2H−2)·(W−2)` bytes while `s1` and `s2` are both live.
- **Single-threaded.** The counters are not thread-safe, by design (PLAN.md section 0 rule 1).
- **Index arithmetic and checked sizes.** Sizes are `std::size_t`. The harness computes input, output and temporary byte counts with `checked_mul`, `checked_add` and `float_bytes` (`v001.hpp`) and rejects the request before allocating if any overflows or exceeds `PTRDIFF_MAX`. The kernels then rely on that precondition. The radius is limited to 2^28 so that `2r + 1` fits in an `int`.
- **K1 vertical helper, modulo removed (owner review item 6) [L, 2026-12-04].** The first version located row `y + dy` as `base + ((y + dy) % slots) * w_out`, an integer division in the `dy` loop. It was outside the vectorized `x` loop, so it ran `(H−k+1)·k` times per call against `(H−k+1)·k·(W−k+1)` float additions, that is, once per `W−k+1` additions [analytic]. `objdump` showed 2 (clang++) and 3 (g++) integer `div` instructions in `k1_a`. The helper now takes the first slot and wraps with a compare (`if (++slot == slots) slot = 0`); A passes `first_slot = y` and never wraps. After the change, `k1_a` contains no integer division with either compiler, and the same row loops are vectorized as before (clang `-Rpass=loop-vectorize`, g++ `-fopt-info-vec-optimized`). The operation order of every element is unchanged (`check.py` levels 1–5 pass). Whether the division cost anything measurable was not timed; it was removed so that the question cannot bias A.
- **Contraction audit [L, 2026-12-04].** `objdump -d kernels_a.o | grep -c 'vfmadd\|vfnmadd\|vfmsub'` gave 0 for all four builds (clang++ and g++, primary and `--native`; the native builds do use 256/512-bit vector registers). The `--native` builds also passed `check.py` levels 1, 2, 4 (S, N), 5 and the large-window case. This is a one-session observation, not a test: re-run it when flags or compilers change.
- **Sanitizers.** `--sanitize` works with g++ 13.3.0 (all checks passed, no reports, 2026-12-04). With Ubuntu clang 18.1.3 in the cloud container it fails to link because `libclang_rt.asan_cxx` is not installed; `COMPILERS=g++` avoids that. Sanitizer builds are for correctness only: `time` refuses them, both by variant and by compile-time sanitizer detection.
- **clang `-march=native` warning [L].** On the 2026-12-04 host, clang++ 18.1.3 with `-march=native` prints "invalid feature combination: +avx10.1-256; will be promoted to avx10.1-512". It comes from clang's host-CPU detection, not from this code. The native build still passed every check; it is a secondary build and is reported only.
- **Not covered.** Rust (V-005), version B (V-004), statistics.
