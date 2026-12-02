# Project Velocity — status

Updated: 2026-12-02 (V-002 draft PR; V-001b blocked on source access)

## Verified completed

- Project charter and initial hypothesis drafted.
- Repository operating contract, backlog and automation prompt drafted.
- Basic structural checks provided (not a compiler).
- `V-001` research matrix (`docs/RESEARCH_MATRIX.md`) merged to `main` via PR #1 (merge commit `1912b23`). The backlog checkbox is the owner's to tick after verification.

## In progress (awaiting owner review; not merged)

- `V-002` experiment plan, on branch `claude/V-002-experiment-plan` (draft PR):
  - `experiments/V-001/PLAN.md` specifies two kernels (K1 box filter, the owner's; K2 3×3 binomial blur → affine → 8-lane sum, proposed), the input generator (SplitMix64 → exact binary32 values), shapes S/M/L/N, binary32 semantics (no FMA contraction, no fast-math, fixed operation order, bit-identical A/B), a four-level correctness oracle, the measurement protocol (3 launches × 21 ABBA-interleaved calls, bootstrap CI on the median ratio) and failure criteria.
  - `experiments/V-001/reference.py` is a bit-exact pure-Python oracle for both kernels and both versions, with tracked peak temporary bytes.
  - `docs/decisions/0002-rq1-numeric-policy-and-scoring.md` (ADR-0002, **Proposed**) records the numeric policy and the RQ1 scoring rule.
- No executable Velocity compiler exists yet. **No benchmarks have been run.**

## Blocked

- `V-001b` (Mojo/MLIR source-level novelty check). Scheduled runs cannot pin a commit, file and line in `modular/modular`: GitHub tree pages are robots-blocked for the web-fetch tool, URLs not returned by search need a live approval that an unattended run cannot get, and this session's GitHub access is scoped to the Velocity repository only. No MLIR sources or tools are installed locally, and CLAUDE.md forbids unreviewed installs. Found so far: the `modular/modular` README lists the Mojo compiler under `/Mojo` "(since August 2026)"; a secondary diagram site lists `Mojo/lib/Compiler/Pipeline/Pipeline.cpp`. Neither is pinned to a commit. See the backlog for the smallest next action.

## Key findings to carry forward

- Halide and Futhark are the closest prior art (see the matrix). Velocity should not claim novelty for joint fusion/storage scheduling or uniqueness-based reuse as such.
- MLIR's `-one-shot-bufferize` already analyzes in-place buffer reuse (matrix R30). Whether ownership reaches plan selection in Mojo or MLIR is still open (V-001b).
- **[H]** For any fusion-based hand-tuned version with a rolling buffer, peak temporary bytes are fixed by design. Both preselected RQ1 kernels meet the 20 % memory criterion analytically (K1 at M: 16,744,448 → 40,880 bytes; K2 at M: 33,505,296 → 24,552 bytes). Runtime is the informative RQ1 measurement.
- **[L]** Cloud hardware differs between sessions (2.30 GHz Xeon on 2026-11-25, 2.10 GHz Xeon with AVX-512 and 260 MiB L3 on 2026-12-02). A/B comparisons must stay within one session.

## Next recommended task

- After V-002 merges: `V-003`, the C++ baseline harness with version A of K1 and K2, implementing the generator, the counting allocator and correctness levels 1–4 of PLAN.md section 5. No timing claims until V-004 adds version B.
- V-001b resumes once the owner unblocks source access (see backlog).

## Open decisions for the human owner

- Accept, modify or reject ADR-0001 and ADR-0002 (both Proposed).
- RQ1 "or" rule: both kernels pass the memory criterion by construction. Choose option (a), (b) or (c) in PLAN.md section 7.
- Confirm K2 as the second preselected kernel, and the conservative gate (both M and L, both compilers).
- How to unblock V-001b: attach `modular/modular` read-only to the scheduled task's repository scope (or approve a pinned shallow clone), or run V-001b in an attended session where web-fetch approvals can be granted.
- Whether Halide and/or Futhark may be installed as specialist baselines (new dependencies need approval).

## Last agent run

- 2026-12-02, scheduled Claude Code session. No open PRs; V-001 was merged. Next in order, V-001b, was attempted and found **blocked** on source access (details above). Took the next unblocked P0 item, **V-002**, and produced PLAN.md, reference.py, tests and ADR-0002 (Proposed).
- Tests: `python -m unittest discover -s tests -v` → 39 tests, all passed (14 existing + 25 new). The five mutations tried on `reference.py` (ring-buffer off-by-one, lane-combine order, fused affine, K2 A not freeing `s1`, 4 lanes instead of 8) each made at least one test fail; the original file was restored and re-tested.
- Not done: no benchmarks, no C++ code, no probes re-run.

## Previous agent runs

- 2026-12-02 (earlier), Claude Code session: R29/R30 citation fixes on PR #1 (owner-requested). Tests passed (results in PR #1).
- 2026-11-30, Claude Code session: V-001 revised on PR #1 after owner review. 14 tests passed.
- 2026-11-25, scheduled run: V-001 draft PR opened. 12 tests passed. Probes in `experiments/probes/V-001/`.
