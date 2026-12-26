# Generated Workbench runtime

This directory is the DSH runtime snapshot generated from the canonical private
repository `Taery-mingjun/cloud-gpu-workbench`.

- Source branch: `main`
- Pinned source commit: `224dc012c5feb6d161716c647d57448707bf8336`
- Generator: `../scripts/sync-workbench-core.mjs`
- Source lock: `../scripts/workbench-source.json`

Do not edit shared files under `core/`, `web/`, `app.py`, or `run.py`
directly. Change the canonical main repository first, review the source diff,
update the source pin, then regenerate this directory.

The only retained DSH extensions are `core/remote.py` and
`core/credential_vault.py`, plus the three explicit remote adapter fragments
under `../scripts/workbench-overlays/`. Sanitized package configuration,
public data/templates, and sanitized workflow examples remain package-owned.

Private user experience records, director skill bodies, private prompts,
workflows, credentials, trusted publisher private keys, account-specific paths,
and runtime backups are excluded from this generated snapshot.
