# Phase 1 design

The unit of discovery is an issue in an explicitly selected public repository.
The implementation proceeds in four steps.

1. Read repository metadata and policy files, then enumerate open issues with the requested labels. Apply language filters to the repository's primary language.
2. Read timeline evidence, classify activity and policy signals, and compute four explainable ranking factors. Keep eligibility separate from score.
3. Commit completed repository scans to SQLite. Refresh individual issues on demand. A limited or filtered scan never deletes other observations.
4. Expose the local records through Typer, JSON and Markdown. Prepare a structured, manually invoked handoff for Codex CLI. Exercise each command, failure recovery and trust boundary with pytest and run Ruff.

GitHub transport is confined to the API host and read-only REST endpoints. Analysis uses local deterministic rules. Contributors review original issue prose and policy documents at their source. The AI handoff uses a fixed schema of controlled values. Only the operator starts Codex or decides whether to contact a maintainer.
