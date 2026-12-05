# Formal RQ1 run — environment checklist

Use this with `experiments/V-001/run_formal.py` (ADR-0003). **No formal run has been made.** The runner refuses until the owner accepts ADR-0003 and passes `--authorize "<note>"`. Items marked *auto* are checked or recorded by the runner; the others are the operator's responsibility and are noted in `env.txt` by hand if relevant.

## Before the run

| Item | How | Enforced |
|---|---|---|
| Owner has accepted ADR-0003 and authorized this run | ADR status line reads **Accepted**; `--authorize` note recorded in `env.txt` | auto (refuses) |
| Clean, committed source tree | `git status --porcelain` empty; commit recorded | auto (refuses) |
| Compilers | `clang++` 18.x and `g++` 13.x; full version lines recorded | auto (refuses) |
| Valgrind for the correctness gate | `valgrind --version` | auto (refuses) |
| CPU affinity | `taskset` present; the pinned CPU (`--cpu`, default 1) is in the process's allowed set; at least 2 CPUs, so the pinned one is not the only CPU | auto (refuses) |
| Available memory | `MemAvailable` ≥ max(3 GiB, 2 × the largest timing process, about 1.34 GB for K1 at L) | auto (refuses) |
| System load | 1-minute load average ≤ `--max-load` (default 0.5) at start; logged after every launch pass (`env-during.txt`) | auto (refuses at start; logged during) |
| CPU frequency behaviour | per-CPU governor, driver, min/max/current frequency, `intel_pstate/no_turbo`, `cpufreq/boost`, `/proc/cpuinfo` MHz; recorded before and after every launch pass, or "not exposed" (as in the 2026-12-04 cloud container) | auto (recorded, not enforced: cloud hosts often expose nothing) |
| Quiet machine | no other builds, tests, browsers, sync jobs or editors running; do not use the machine during the run | operator |
| One session | the whole run on one host and boot; do not compare with any other session (PLAN.md section 6) | operator; the runner does everything in one invocation |
| Power | on a laptop: mains power, no power-saving profile; record it if it applies | operator |

## During the run (the runner does this)

1. Builds the primary and uncounted variants (and native with `--with-native`) into `experiments/V-001/harness/build/formal-<label>/`; build ids are compiled in and copied as `BUILD_INFO-*.txt`.
2. Correctness gate, which must pass before any timing:
   - `selftest` on every binary;
   - `check.py` at S, M, L, N on `v001_check` and `v001_harness` for both primary compilers;
   - `check.py` on the other builds;
   - `memcheck.sh` on both primary `v001_harness` binaries.
3. Timing, launch-major: launch 0 for all 28 configurations in a fixed order, then launch 1, then launch 2. Every command is `taskset -c <cpu> .../v001_harness time … --seed 1 --versions A,A+,B --warmup 3 --calls 24 --launch L`. `v001_check` is never timed.
4. `analyze.py raw.csv --out report.json` at the pre-registered settings.

## After the run: evidence retention

- The evidence directory `experiments/V-001/results/<UTC date>-<label>/` holds:
  - `env.txt`, `env-during.txt`;
  - `commands.txt` (every command with start time and exit status);
  - `check.txt`, `memcheck.txt`;
  - `raw.csv`, `report.json`, `analysis.txt`;
  - `BUILD_INFO-*.txt`;
  - `MANIFEST.sha256` (SHA-256 of every file).
- Commit the whole directory in a PR, without editing any file. An invalid or stopped run is kept and committed too, with its reason.
- Never re-run into an existing directory; the runner refuses. A repeat run gets a new label.
- `report.json` gives the gate outcome (`success`, `falsified`, `inconclusive`, `invalid`) and, separately, the statistical interpretation (`improvement supported`, `improvement excluded`, `undetermined`). Report both; neither replaces the other (ADR-0003 section 7.5).
- Thresholds and methods are not changed after seeing results (ADR-0003 section 9).
