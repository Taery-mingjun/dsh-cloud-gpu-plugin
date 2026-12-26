# Public data update channel

## GitHub dependency repository

The executable remains in the private workbench repository. Public data is served from the separate public repository:

- Stable: `https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/stable/manifest.json`
- Backup: `https://raw.githubusercontent.com/Taery-mingjun/cloud-gpu-workbench-public/data-updates/backup/manifest.json`

The two branches are reserved placeholders. Their `manifest.json` files are intentionally absent until the maintainer publishes a signed release. A missing manifest is a safe update failure, not a reason to bypass verification.

## Manifest-declared payload

The signed `files` object declares the exact contents of one immutable data release. The client does not require every namespace to be present in every release. It does independently enforce these path constraints:

- `workflows/<name>.json`: sanitized ComfyUI workflow graph templates.
- `recipes/<name>.json`: public recipe JSON, schema version `1.0`, containing a non-empty `recipes` array. Every recipe references a workflow under `workflows/`.
- `leaderboard/<name>.json`: public leaderboard snapshots/schema, schema version `1.0`. Public rank and published cost fields are allowed; raw measurement traces, internal notes, account identifiers, credentials and private prompts are rejected.
- `matrix/catalog.json`: public recommendation data only. Private measurement/cost inputs remain prohibited.

Only JSON is accepted. Paths must be one file deep under an approved namespace; no traversal, nested arbitrary directories, scripts, plugins, executables, symlinks, credentials or model files. The manifest signature does not expand this allowlist.

## Trust and release

- Ed25519 public keys are pinned in `data/trusted_data_publishers.json`.
- The matching private key stays outside all repositories and is used only on the maintainer's machine.
- `python pack_release.py --release-check` must pass before packaging. It fails if either default HTTPS source or a valid pinned Ed25519 public key is missing.
- Windows installation installs and verifies the required `cryptography` package before continuing.
- Do not upload a private key, user cookie, private recipe/workflow store, internal measurement matrix, raw benchmark result or internal prompt asset.

## Built-in baseline and rollback

Sanitized, generic blank workflow templates and recipe definitions are bundled under `data/public-defaults/`. User runtime files `data/recipes.json` and `data/workflows.json` remain excluded. The first successful remote update can be rolled back to the bundled baseline. A persistent rollback hold blocks the exact rolled-back remote version until a newer signed version is available or the user explicitly checks again after the release changes.

## Placeholder status

The public repository branches are reserved but not live. Do not treat their manifest template as a signed release. The Ed25519 trust anchor (key_id ed25519-1fc20c502b996c32) is already pinned in data/trusted_data_publishers.json; the first unsigned manifest draft (2026.12.25) is prepared under release/data-updates/ and awaits maintainer signing with the off-repo private key. See docs/DATA-UPDATE-FIRST-RELEASE.md.
