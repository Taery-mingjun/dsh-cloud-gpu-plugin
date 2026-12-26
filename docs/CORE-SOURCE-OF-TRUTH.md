# Core Source of Truth

## Authority

The canonical business implementation is the private repository
`Taery-mingjun/cloud-gpu-workbench`, branch `main`.

This plugin repository is not a second product implementation. Its `workbench/`
directory currently contains an embedded runtime snapshot so the plugin can start
the local Workbench service. That snapshot is a packaging copy, not an independent
source of truth.

## Change rule until packaging is automated

1. Shared business fixes are made in `cloud-gpu-workbench:main` first.
2. The corresponding runtime snapshot in this repository is synchronized from
   that canonical implementation in the same maintenance task.
3. Plugin-only host integration belongs in the plugin adapter layer. It must not
   fork Workbench business rules.
4. Never resolve drift by blindly overwriting plugin files: first classify
   plugin-only extensions and verify their call paths.

## Current verified alignment

- `core/production.py` and `workbench/core/production.py` contain the same
  production-gate logic; remaining source difference is comment wording.
- `core/handlers.py` and `workbench/core/handlers.py` share the canonical
  dispatch logic. The plugin copy additionally contains the plugin-specific
  remote SSH/SFTP adapter registration and dispatch block.
- The authenticated human-verification gate, fresh continuity recheck, and
  finite-duration validator have been synchronized to both copies.

## Release-blocking architecture debt

The embedded `workbench/` snapshot has not yet been replaced by a deterministic
build-time artifact generated from a pinned canonical Workbench commit. The
remaining changed/new files from the wider core/UI comparison still need
classification so plugin-only behavior is separated from copied business logic.
Do not claim the duplicate-code reduction target is met, and do not publish this
plugin until that packaging boundary is implemented and verified.

The canonical source remains private. No license is declared by this document.
