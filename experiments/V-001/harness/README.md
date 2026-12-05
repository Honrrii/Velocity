# Experiment V-001 — C++ harness: versions A, A+ and B (tasks V-003, V-004)

Status: versions **A** (idiomatic staged), **A+** (staged, no zero-fill) and **B** (rolling buffers) of both kernels are implemented and correctness-checked. The three-way comparison is defined in ADR-0003 (*Proposed*). **No timing results exist.** The `time` command fixes the raw-results format and call order before any measurement, and the pre-registered analysis (`../analysis/analyze.py`) is written and tested on synthetic data. Both have only been smoke-tested. Formal benchmarking waits for the owner to accept ADR-0003 (revision 2, after the PR #4 review).

Specification: [`../PLAN.md`](../PLAN.md). Bit-exact oracle: [`../reference.py`](../reference.py). Numeric policy: ADR-0002 (*Proposed*). Three-way methodology and proposed RQ1 criteria: ADR-0003 (*Proposed*).

## Files

| File | Role |
|---|---|
| `v001.hpp` | SplitMix64 generator, counting allocators (`TempVec` value-initializing for A; `TempVecNoInit` default-initializing for A+ and B), per-row stage helpers shared by all versions, B's fused K2 row helper and `RingCursor`, checked arithmetic, analytic peak formulas |
| `kernels_a.cpp` | Version A: staged, every intermediate a full zero-filled image. **Unchanged since PR #3** (source hash pinned by a test; object code verified identical, see below) |
| `kernels_aplus.cpp` | Version A+: `kernels_a.cpp` with `TempVecNoInit` instead of `TempVec`, nothing else (checked textually by a test) |
| `kernels_b.cpp` | Version B: K1 ring of k rows of horizontal sums; K2 ring of 3 rows of `s1`, with blur, affine map and lane sums fused per output row |
| `harness.cpp` | CLI: `gen`, `run`, `compare` (level 3), `time` (raw CSV), `info`, `selftest` |
| `poison_none.cpp`, `poison_alloc.cpp` | Linked into `v001_harness` and `v001_check` respectively. Only `poison_alloc.cpp` replaces `operator new`/`delete` (for `--poison`) |
| `memcheck.sh` | Valgrind memcheck over all versions (independent uninitialized-read validation) |
| `../analysis/analyze.py` | Pre-registered RQ1 analysis: validation, paired block bootstrap, decision rules (ADR-0003 sections 5–7) |
| `build.sh` | Builds all versions with the PLAN.md section 6 flags for each available compiler; links `v001_harness` and `v001_check`; generates `build_info.cpp`; writes `BUILD_INFO.txt` |
| `check.py` | PLAN.md section 5 levels 1–5 and the large-window case for every version, against `reference.py` |

## Build

```sh
experiments/V-001/harness/build.sh              # primary: clang++ and g++
experiments/V-001/harness/build.sh --native     # secondary: adds -march=native (reported only)
COMPILERS=g++ experiments/V-001/harness/build.sh --sanitize   # ASan + UBSan, correctness only
experiments/V-001/harness/build.sh --uncounted  # counters compiled out; supplementary instrumentation control
```

Primary flags (PLAN.md section 6): `-std=c++20 -O3 -ffp-contract=off -fno-fast-math`, plus `-Wall -Wextra`, which do not affect code generation. Output: `build/<compiler>[-variant]/` (`build/` is git-ignored).

Each build directory gets **two binaries linked from the same object files** (PR #4 review item 4):
- `v001_harness`: the C++ library's ordinary `operator new`/`delete`. This is the only binary that may time.
- `v001_check`: additionally links `poison_alloc.o`, which replaces the global allocation functions so that `--poison` works. Correctness only; its `time` refuses. `BUILD_INFO.txt` records the variant, build id, compiler version and the exact, shell-quoted commands; this is the level 7 flag-audit record.

The three kernel files, the driver and the generated `build_info.cpp` are separate translation units, compiled with one flag set and linked once, with no LTO (ADR-0003 section 2). So no kernel can be inlined into the timing loop or into another version. `BUILD_DIR`, the source path and compiler paths may contain spaces (every command is a quoted Bash array).

**Build identity.** Each build has a *variant* (`primary`, `native`, `sanitize` or `uncounted`) and a 16-hex-digit *build id*: the start of a SHA-256 over the variant, the compiler's version line, the flags, the compiler's predefined macros under those flags (which records what `-march=native` resolved to on the build host), and the SHA-256 of each source file. The inputs are kept in `build_id_input.txt`. Both are compiled into the binary (`v001_harness info`) and written into every raw timing row. Rebuilding the same sources with the same compiler and flags on the same host gives the same id.

## Correctness

```sh
python experiments/V-001/harness/check.py --binary experiments/V-001/harness/build/g++/v001_check --shapes S,M,L,N
python experiments/V-001/harness/check.py --binary experiments/V-001/harness/build/g++/v001_harness --shapes S,M,L,N
experiments/V-001/harness/memcheck.sh experiments/V-001/harness/build/g++/v001_harness
```

Before any timing, `check.py` must pass on both binaries: on `v001_check`, where every kernel run uses `--poison`, and on `v001_harness`, the binary that is timed. `check.py` reads the binary's capabilities from `info`. Each status line is checked against independent Python formulas: the peak temporary bytes from `reference.py`, and the allocation count from ADR-0003. For an `uncounted` build only outputs are checked.

| PLAN.md level | What is checked, for each of A, A+, B |
|---|---|
| 1 generator | `gen` output vs `reference.generate_image`, seeds 1–3 |
| 2 full bit-exact, small shapes | 9×9, 12×17, 23×31, 31×8, 64×64; seeds 1–3; every K1 radius that fits; K2 row sums and total; vs `reference.py` |
| 3 A ≡ A+ ≡ B | `compare`: every element (and the K2 total), in-process, at the small shapes, seeds and radii above; at boundary and non-square shapes (`k = H`, `k = W`, 1×9, 9×1, 2×50, 3×3, 100×3, 3×100, 5×16, 5×17 and others); and at the full shapes given with `--shapes` |
| 4 sampled, full shapes | K1: 1,000 positions; K2: 64 rows, and the total recomputed from all exported row sums, vs the reference evaluated on a lazily generated image (`LazyImage`, SplitMix64's closed form) |
| 5 special values | NaN at (3, 4) and +Inf at (8, 10) in a 12×17 image; K1 r = 0, 1, 2, 5 and K2; outputs must match the reference bitwise and contain NaN/Inf |
| 6 vs binary64 | Python-only, `tests/test_v001_reference.py` |
| 7 flag audit | `BUILD_INFO.txt`; tests check every command carries the plan flags |
| extra | all-ones 4097×4097, r = 2048: the single output must be `0x3F800000`. For B this is also the largest ring, 4097 rows of one element |

Every `run`, every `compare` call and every timed call also checks the measured peak against the formula, that no temporary bytes are live after the call, and the allocation count (A, A+: K1 1, K2 3; B: 1 each). Otherwise the call is invalid and the exit status is 3.

`v001_harness selftest` checks:
- the K1 vertical helper with a full-image and a ring layout;
- the **ring-schedule audit**: simulating `RingCursor` as `kernels_b.cpp` uses it, for ring sizes 1–9 and up to 4n + 3 steps, every slot read by output row y holds input row y + dy, and no slot is overwritten before the last output row that reads it;
- the fused K2 helper against the unfused row-helper chain, bitwise, for row lengths 1–70;
- the schedule properties: within-block Williams balance, cyclic carry-over balance across block boundaries, and launches 0–2 starting with different versions;
- the overflow guards.

**Poisoned allocation (`v001_check --poison`, correctness only).** While a kernel runs, `poison_alloc.cpp`'s replacement `operator new` fills every fresh allocation with `0xFF` bytes, a NaN pattern. A read of a temporary element before it is written would put NaN into a checked output. The kernel object files are the same in both binaries. Limit: a read whose value never reaches a checked output is not detected.

**Valgrind memcheck (`memcheck.sh`, PR #4 review item 5).** Memcheck is an independent, bit-precise definedness check on the ordinary `v001_harness`. It covers 68 runs over all versions: small, boundary, non-square and medium shapes, plus NaN/Inf. `--quick` runs a 24-run subset, which the unit test uses. Valgrind does not support AVX-512, so use a primary build, not `--native`. MSan is not available here (no runtime, no instrumented C++ library). Valgrind is a correctness-only CI dependency, approved by the owner on 2026-12-05. CI installs it, the test job cannot skip the Valgrind test (`V001_REQUIRE_VALGRIND=1`), and a separate `memcheck` job runs the full script on the g++ and clang++ builds (ADR-0003 section 3.6).

## CLI

```text
v001_harness gen      SEED H W N        first N input values (row-major), as hex bit patterns
v001_harness run      k1|k2 --shape HxW [--seed S] [--radius R] [--fill splitmix|ones]
                      [--inject Y,X,nan|inf]... [--dump FILE] [--samples FILE]
                      [--version A|A+|B] [--poison]
v001_harness compare  k1|k2 --shape HxW [--seed S] [--radius R] [--fill ...] [--inject ...]
                      [--versions A,A+,B] [--poison]
v001_harness time     k1|k2 --shape HxW [--seed S] [--radius R] --csv FILE
                      [--launch L] [--warmup N] [--calls N] [--versions A,A+,B]
v001_harness info                       build variant, build id, compiler, poison support, accounting
v001_harness selftest                   helper, ring-schedule, schedule and overflow self-checks
```

Defaults: seed 1, radius 2, fill `splitmix`, version A for `run` and `time`, all three for `compare`, warm-up 3 blocks. The default number of timed calls per version is 21 for one or two versions and 24 for three (ADR-0003 section 5). Numbers are decimal, or hexadecimal with a `0x` prefix.

Exit codes: 0 ok, 1 selftest failure, 2 usage error, 3 a validity check failed (run invalid), 4 I/O error. Usage errors include:
- unknown or repeated versions;
- dimensions that are invalid for the kernel;
- any input, output or temporary byte count that overflows `size_t` or exceeds `PTRDIFF_MAX` (checked before anything is allocated or indexed);
- `--poison` in `v001_harness`;
- `time` in `v001_check`, from a `sanitize` build, or from a sanitizer-instrumented binary;
- `time` with `--fill ones`, `--inject` or `--poison`;
- three-version `time` with a call count that is not a multiple of 6;
- `time` appending to a CSV whose header is not the current schema's.

## Output formats

Dump and sample files begin with one header line, `# <schema> kernel=… version=… H=… W=… radius=… seed=… fill=… injects=… compiler=…`.

- **Dump, `v001-dump-1`.** K1: one line per output row, each value an 8-digit hex bit pattern, space-separated. K2: `row <y> <hex>` for every output row, then `total <hex>`.
- **Samples, `v001-samples-1`.** K1: `<y> <x> <hex>` for 1,000 sampled positions. K2: `<y> <hex>` for 64 sampled rows.
- **Raw timing results, `v001-raw-3` (CSV).** One row per kernel call, header

  ```text
  schema,kernel,version,H,W,radius,seed,input,compiler,build_variant,build_id,launch,phase,call,block,position,seconds,minflt,peak_temp_bytes,expected_peak_temp_bytes,live_temp_bytes_after,temp_allocations,expected_temp_allocations,valid,invalid_reason
  ```

  | Column | Meaning |
  |---|---|
  | `version` | `A`, `A+` or `B` |
  | `input` | always `splitmix64`: the PLAN.md section 2 image for `seed`; every timing input is reproducible from `seed`, `H`, `W` |
  | `build_variant`, `build_id` | from the build (see Build identity); `sanitize` builds cannot write rows |
  | `phase`, `call` | `warmup` or `timed`; `call` counts from 0 within its phase and version |
  | `block`, `position` | block index (warm-up blocks included) and position of the call within its block. Launch L's block b uses order sequence (b + L) mod 2 (two versions, ABBA) or (b + L) mod 6 (three versions, the carry-over-balanced Williams arrangement of ADR-0003 section 5) |
  | `seconds` | `std::chrono::steady_clock` around one kernel call |
  | `minflt` | `getrusage` minor-fault delta over that call |
  | `peak_temp_bytes`, `expected_peak_temp_bytes` | measured peak and the PLAN.md section 3 formula for the version's memory plan (`na` measured in `uncounted` builds) |
  | `live_temp_bytes_after` | temporary bytes still allocated when the call returned (must be 0; `na` in `uncounted` builds) |
  | `temp_allocations`, `expected_temp_allocations` | temporary allocations during the call and the ADR-0003 count (`na` measured in `uncounted` builds) |
  | `valid`, `invalid_reason` | `1` and empty if every check passed; otherwise `0` and one or more of `peak_mismatch`, `temp_leak`, `alloc_count_mismatch`, `output_mismatch`, joined by `;` |

  Radius is −1 for K2. Before the first timed call, one **untimed** call of every version must pass its own validity checks (peak, live bytes, allocation count; PR #4 review item 1), and all outputs must agree. If not, the run stops with exit 3 and writes no rows. After the last call the outputs are compared again; a disagreement marks every row of the run `output_mismatch`. Rows are buffered and written after the last call, so no file I/O happens between timed calls.

  Any `valid=0` row makes the exit status 3 and makes the **whole run invalid**: analysis must exclude it (PLAN.md section 7; `../results/README.md`). Rows are appended, so the three launches go into one file (`--launch 0`, `1`, `2`); appending to a file with another header is refused. Pin with `taskset -c 1`. Committed evidence goes in `experiments/V-001/results/<date>-<label>/`. Analysis: `python experiments/V-001/analysis/analyze.py raw.csv --out report.json`. It refuses (exit 2) data with integrity, accounting, seed or schedule errors, and reports the gate outcome and the statistical interpretation separately. Formal runs use `../run_formal.py` and `../results/CHECKLIST.md`; nothing has been run.

## Analytic memory comparison (predictions; the harness measures and checks them every call)

Peak live temporary bytes. A+ equals A by construction. B stores k rows (K1) or 3 rows (K2) instead of whole images. Full tables, with the bytes A zero-fills per call, are in ADR-0003 section 8.

| Kernel, shape | A, A+ | B | B / A |
|---|---|---|---|
| K1 r = 2, M 2048² | 16,744,448 | 40,880 | 0.244 % |
| K1 r = 2, L 8192² | 268,304,384 | 163,760 | 0.061 % |
| K2, M 2048² | 33,505,296 | 24,552 | 0.073 % |
| K2, L 8192² | 536,674,320 | 98,280 | 0.018 % |

Allocations per call: K1 1 in every version; K2 3 in A and A+, 1 in B. Bytes zero-filled per call: A K1 = its peak; A K2 = `s1 + s2 + s3` (for example 804,978,720 at L); A+ and B none.

## Design notes and limits

- **Loop structure (approved by the owner, PR #3).** Each stage is computed row by row, with `x` innermost, using the shared row helpers. A+ is A's code with a different allocator. B reuses `k1_hsum_row`, `k1_vsum_row` and `k2_blur_x_row`. For K2, B fuses the vertical blur, affine map and lane sums into `k2_fused_row_sum`, built from element functions with exactly the row helpers' expressions; selftest checks bit-identity with the unfused chain.
- **Version A is unchanged [L, 2026-12-04].** The `kernels_a.cpp` source is identical to PR #3, with its hash pinned by a test. The disassembly of `kernels_a.o` (`objdump -d --no-show-raw-insn | sha256sum`) is identical before and after this change with both compilers (clang++ `b4fed48f062639e3`, g++ `20a9988d00a05cf1`). That is why the B-only helpers were added without touching the existing ones, and why poisoning lives in the driver rather than the allocator.
- **Initialization audit [L, 2026-12-04].** `kernels_a.o` has exactly 4 more `memset` references than `kernels_aplus.o` with both compilers (clang++ 8 vs 4, g++ 6 vs 2). These are the 4 value-initialized temporaries: K1 `hs`, and K2 `s1`, `s2`, `s3`. The remaining ones in all versions are the row helpers' own accumulator zeroing (`dst[x] = 0`), which compilers turn into `memset`; that zeroing is part of the specified operation order.
- **Ring buffers and overwrite safety.** At output step y, B writes input row `y + n − 1` into the slot that held input row `y − 1`, whose last reader was output row `y − 1`, and then reads slots for rows `y … y + n − 1`. The prologue fills slots `0 … n − 2`, so every slot is written before it is read. Wrap-around is a compare, not a division. The selftest audit and the poison runs check this. In the mutation checks, overwriting the wrong slot, skipping the prologue, using the wrong input row, and off-by-one errors in the cursor were all detected.
- **Costs in version A besides the temporary's size (PR #3 review item 8).** A is the idiomatic staged program:
  - *Value-initialization:* `TempVec<float>(n)` zero-fills every element before the stage writes it again. At L that is 268 MB per call for K1 A and 805 MB for K2 A. A+ and B skip it.
  - *Fresh allocations:* with glibc, large temporaries are typically `mmap`-served and page-fault on first touch (`minflt`) [K; not measured here]. A+ still pays this; B allocates far less.
  - *Counting-allocator instrumentation:* a few integer updates per allocation (K2: 3 in A and A+, 1 in B) [H: negligible, not measured].

  Results must not be attributed solely to memory planning: B vs A mixes all of these, B vs A+ still includes B's fewer allocations and page faults (ADR-0003 section 7.5).
- **Aliasing.** The harness asserts that input and outputs do not overlap. Temporaries are fresh allocations, disjoint by construction.
- **Complexity.** K1: `O(H·W·k)` additions in every version. Temporaries: A, A+ `4·H·(W−k+1)` bytes; B `4·k·(W−k+1)`. K2: `O(H·W)` work. Temporaries: A, A+ peak `4·(2H−2)·(W−2)`; B `4·3·(W−2)`.
- **Single-threaded.** The counters and the poison flag are not thread-safe, by design (PLAN.md section 0 rule 1).
- **Index arithmetic and checked sizes.** Sizes are `std::size_t`. The harness computes every byte count with `checked_mul`, `checked_add` and `float_bytes` and rejects overflow or `> PTRDIFF_MAX` before allocating. The radius is limited to 2^28. Sizes that are representable but exceed available memory fail at allocation.
- **K1 vertical helper without modulo (PR #3 review item 6) [L].** The helper takes a first slot and wraps by compare. No kernel object contains an integer division (all four primary and native builds, 2026-12-04).
- **Contraction audit [L, 2026-12-04].** `objdump -d kernels_*.o | grep -cE 'vfmadd|vfnmadd|vfmsub'` gives 0 for every primary and native build. This is a one-session observation, not a test.
- **Sanitizers.** `--sanitize` works with g++ 13.3.0: all checks passed with no reports, including level 3 at M (2026-12-04). With Ubuntu clang 18.1.3 it fails to link because `libclang_rt.asan_cxx` is not installed. `time` refuses sanitizer builds.
- **clang `-march=native` warning [L].** On the 2026-12-04 host, clang++ 18.1.3 with `-march=native` prints "invalid feature combination: +avx10.1-256; will be promoted to avx10.1-512". It comes from clang's host-CPU detection. The native builds passed every check; they are reported only.
- **Code alignment.** Three translation units can differ in code placement, which can move timings by itself. ADR-0003 lists this as a threat; `ρ(A+/A)` gives a rough bound, because A and A+ have near-identical code.
- **Uncounted variant (PR #4 review item 8).** `--uncounted` compiles the counters out (`-DV001_UNCOUNTED=1`, which changes the kernels' allocator code, so this is a different build). It exists only to bound instrumentation cost; it is supplementary and never in the gate. Rows write `na` for the measured accounting columns.
- **Timing binary allocation (PR #4 review item 4).** `v001_harness` uses the library's own `operator new` (tests check that it defines none). In PR #4 revision 1, the replacement was linked into the timing binary as well; that is no longer the case.
- **Not covered yet.** A++ (deferred by the owner as a supplementary experiment), Rust (V-005). Formal timing waits for the owner's final authorization.
