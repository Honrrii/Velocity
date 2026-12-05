# Experiment V-001 — tracked evidence

**No timing results exist yet.** This directory holds the committed evidence of measurement runs, per PLAN.md section 6 ("raw per-call times are written to CSV and committed with the run"). It is exempt from the repository-wide `results/` ignore rule (owner review of PR #3); binaries and object files placed here stay ignored.

One subdirectory per run session, named `<YYYY-MM-DD>-<short-label>/`, containing:

| File | Content |
|---|---|
| `raw.csv` | every row written by `v001_harness time` (schema `v001-raw-3`, see `../harness/README.md`), all launches, warm-up rows included; never from `v001_check` |
| `BUILD_INFO-<compiler>[-variant].txt` | copies of `build/<compiler>[-variant]/BUILD_INFO.txt` for every build that wrote rows; the `build_id` column must match one of them |
| `env.txt` | `lscpu`, `uname -a`, `nproc`, memory, CPU governor (or "not exposed"), the `taskset` pinning used |
| `commands.txt` | the exact build, check and timing commands, in order |
| `check.txt` | `check.py` output on `v001_check` and on `v001_harness` for each build used, run in the same session before timing |
| `memcheck.txt` | `memcheck.sh` output on each primary `v001_harness` used |
| `report.json` | `../analysis/analyze.py raw.csv --out report.json`, at the pre-registered settings (`preregistered: true`); gate outcome and statistical interpretation |
| `env-during.txt`, `analysis.txt`, `MANIFEST.sha256` | load and frequency after each launch pass; analysis console output; SHA-256 of every evidence file |

Runner: `python experiments/V-001/run_formal.py --label <label> --dry-run` shows the environment checks and the exact command plan. A formal run needs ADR-0003 Accepted and `--authorize "<owner note>"`. Operator checklist: [`CHECKLIST.md`](CHECKLIST.md).

Run order (ADR-0003 section 5, pre-registered): **launch-major**. Run launch 0 for every configuration (kernel × shape × compiler, in one fixed order), then launch 1 for all, then launch 2. Each launch uses `--launch L`, which also rotates the block schedule.

Rules for analysis (V-004 and later; implemented in `../analysis/analyze.py`):

- Only `build_variant` `primary` rows count for the RQ1 gate; `native` and `uncounted` rows are supplementary. The harness refuses to time `sanitize` builds and `v001_check`, and the analysis refuses sanitizer rows.
- A run is **invalid** if any of its rows has `valid=0`, or if `check.txt` reports a failure. Invalid runs are kept for the record but excluded from every statistic: if any gate configuration is invalid, `analyze.py` scores nothing and reports *no conclusion* for the gate, the historical rule and the statistical interpretation.
- `raw.csv` must be the single session file, unedited, in the order the runner wrote it (launch-major). The analysis verifies that order and refuses split, reordered or malformed files.
- Comparisons between versions (A, A+, B) use rows from one session only (cloud hardware varies between sessions).
- **No formal RQ1 run before the owner accepts ADR-0003** (three-way comparison, 24 calls per version, scoring). Its thresholds are pre-registered and are not changed after results are seen.
