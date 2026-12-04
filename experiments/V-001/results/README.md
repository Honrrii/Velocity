# Experiment V-001 — tracked evidence

**No timing results exist yet.** This directory holds the committed evidence of measurement runs, per PLAN.md section 6 ("raw per-call times are written to CSV and committed with the run"). It is exempt from the repository-wide `results/` ignore rule (owner review of PR #3); binaries and object files placed here stay ignored.

One subdirectory per run session, named `<YYYY-MM-DD>-<short-label>/`, containing:

| File | Content |
|---|---|
| `raw.csv` | every row written by `v001_harness time` (schema `v001-raw-3`, see `../harness/README.md`), all launches, warm-up rows included |
| `BUILD_INFO-<compiler>[-variant].txt` | copies of `build/<compiler>[-variant]/BUILD_INFO.txt` for every build that wrote rows; the `build_id` column must match one of them |
| `env.txt` | `lscpu`, `uname -a`, `nproc`, memory, CPU governor (or "not exposed"), the `taskset` pinning used |
| `commands.txt` | the exact build, check and timing commands, in order |
| `check.txt` | `check.py` output for each build used, run in the same session before timing |

Rules for analysis (V-004 and later):

- Only `build_variant` `primary` rows count for the RQ1 gate; `native` rows are reported separately. The harness refuses to time `sanitize` builds.
- A run is **invalid** if any of its rows has `valid=0`, or if `check.txt` reports a failure. Invalid runs are kept for the record but excluded from every statistic.
- Comparisons between versions (A, A+, B) use rows from one session only (cloud hardware varies between sessions).
- **No formal RQ1 run before the owner accepts ADR-0003** (three-way comparison, 24 calls per version, scoring). Its thresholds are pre-registered and are not changed after results are seen.
