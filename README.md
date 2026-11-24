# Project Velocity

**Status:** Research project; no compiler implemented yet.

Velocity explores whether a native compiled language can express numerical/data-processing computations at a high level while allowing a compiler to make safe, efficient memory and execution-planning decisions. No performance superiority is assumed.

## Working model

- **Owner:** Human project owner approves architecture changes, external integrations, and merges.
- **Implementer:** Claude Code proposes bounded research/code/test changes as draft pull requests.
- **Source of truth:** This repository, not a chat transcript.
- **First research hypothesis:** Joint planning of computation dependencies, buffer lifetimes, and scheduling may improve selected numerical pipelines relative to specified baselines.
- **Near-term CPU target:** x86-64. LLVM/MLIR are candidates, not irrevocable commitments.

## For a new Claude Code session

Read `CLAUDE.md`, `docs/CHARTER.md`, `docs/STATUS.md`, `docs/decisions/0001-memory-aware-execution-planning.md`, and `tasks/BACKLOG.md` in that order. Follow `AUTOMATION_PROMPT.md` when running on a schedule.

## Run basic checks

```sh
python -m unittest discover -s tests -v
```

The initial checks validate only repository structure. They are **not** compiler correctness or benchmark tests.

## Start automation

1. Create a **private GitHub repository**, import these files, and enable protection for `main` (require human review and passing CI where available).
2. Connect only that repository to Claude Code on the web.
3. At https://claude.ai/code/routines create a **Cloud** scheduled task. Set a weekday cadence initially, e.g. 8:00 AM Pacific.
4. Paste `AUTOMATION_PROMPT.md` into the task prompt and select the Velocity repository.
5. Remove unrelated connectors; review permission scope and subscription usage.
6. Run it once manually, inspect the draft PR and logs, and keep human approval required for merge.

The cloud task is **not created by this starter archive**. Scheduling requires user setup in Claude Code.
