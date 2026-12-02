# Agent instructions

- Keep `yourself.py` a single standard-library file; observation only (no installs, no repairs, presence-only for tools whose version command can bootstrap).
- Facts that depend on the OS (browsers and their engines, runtimes, install paths, caches) cover Linux, macOS and Windows alike, plus WSL as its own case. Do not add Windows-only (or Linux-only) lookups; see "One-platform discovery" in `docs/antipatterns.md`. Each platform gets a test with fake roots or environment variables, never the real machine.
- An unsupported or unobservable platform is reported as such (`measured=false`, `unsupported_platform`), not as absent.
- Name tests `tests/test_<topic>.py` next to the existing ones and run `uv run pytest -q`.

## RFP: cross-repository capability reuse and handoff

Apply [Responsibility-First Placement (RFP)](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#responsibility-first-module-placement-rfp) before implementing a feature or fulfilling a natural-language request.

1. Decompose the requested outcome into capabilities, inputs, outputs, constraints and acceptance checks.
2. Search relevant public, non-archived sibling repositories for *real* implemented APIs, source, tests and callers. Record their revisions; names, plans and unmerged PRs are not proof of availability.
3. Identify the canonical owner of each capability. Reuse or extend that API, keeping specialized adapters at their proper consumer boundary; do not recreate shared algorithms locally.
4. Where functionality overlaps, migrate verified consumers, imports, CLI and CI to the chosen owner and delete obsolete copies/aliases. Avoid compatibility shims and extra dependencies unless the task explicitly needs them.
5. Validate actual integration, negative inputs and provenance, respecting fixed SHA, subtree and evidence contracts.

For every feature PR, include a concise **RFP / responsibility placement** note: requested capability, canonical owners/API links and revisions, reused vs. missing work, duplicates retired, consumer/tests checked and unverified limitations. Leave enough detail for the next AI to continue without rediscovering or reimplementing the same function.

