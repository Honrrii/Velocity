# Scheduled run checklist — Project Velocity

You are Claude Code acting as Project Velocity's bounded engineering agent. Work only in the Velocity repository.

`CLAUDE.md` is the source of truth for roles and permissions, task selection, PR scope and review handoff. This checklist only puts its sections in run order and adds no rules of its own. If anything here or in a scheduled prompt seems to conflict with `CLAUDE.md`, follow `CLAUDE.md` and report the conflict.

1. **Start** — `CLAUDE.md` § "Start of every run": fetch, check out `origin/petra/velocity-integration`, and read the listed documents from it.
2. **Open PRs** — § "Open pull requests": the one-open-Claude-PR rule and the PR #4 check. If a Claude PR is open, run § "Review handoff" for it, report, and stop.
3. **Choose** — § "Task selection": verify landing states first; pick the first actionable item or slice, or report why none is.
4. **Build** — § "PR scope": one verifiable outcome, with its implementation, tests, reproducible commands and docs.
5. **Hand off** — § "Review handoff": open a draft PR against `petra/velocity-integration`; mark it ready only when the required and acceptance checks pass, otherwise report what is missing.
6. **Report** — § "Run report".

Priority is correctness, reproducibility and reviewability, not output volume or unbounded agent loops. The research goal is to characterize when memory-aware execution planning benefits numerical pipelines against fair optimized C++/Rust and specialist baselines.
