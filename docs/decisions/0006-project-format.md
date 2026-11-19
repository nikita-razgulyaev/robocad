# ADR-0006: Text-based project folder (JSON + STEP)

Status: accepted

## Decision
Project is a folder: `project.json`, `model.json`, `rules.json`, `parts/*.step`, `.cache/` (git-ignored). Pretty-printed JSON, stable ordering, ids not paths, `format_version` with migrations, atomic saves.

## Single-file container
For backup, transfer and sharing (like a Fusion archive) the project can be saved as `.rcad`: a ZIP of the project folder without `.cache/`. `project.open` accepts folder or `.rcad`. The folder remains the working/git form. See `docs/export-formats.md`.

## Consequences
+ Git-friendly diffs, AI-readable, robust recovery, STEP interoperability.
- Large JSON for big models; may need splitting per part later (format_version migration).

## Alternatives
Binary single file (opaque, bad for diffs/AI); zipped JSON (less transparent).
