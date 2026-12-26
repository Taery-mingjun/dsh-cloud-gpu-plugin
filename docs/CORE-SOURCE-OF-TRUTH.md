# Core Source of Truth

## Authority

The canonical business implementation is the private repository
`Taery-mingjun/cloud-gpu-workbench`, branch `main`.

The plugin's `workbench/` directory is a generated runtime snapshot for the DSH
host. It is not a second implementation and must never be edited as an independent
business-logic source.

## Deterministic generation

- Source pin: `scripts/workbench-source.json`.
- Generator: `scripts/sync-workbench-core.mjs`.
- Command: `WORKBENCH_SOURCE_DIR=/absolute/path/to/cloud-gpu-workbench npm run sync:workbench`.
- Release build: `WORKBENCH_SOURCE_DIR=/absolute/path/to/cloud-gpu-workbench npm run build:plugin`.
- `npm pack` runs the same synchronization through `prepack`.
- The generator verifies the source repository remote, exact commit, and clean
  checkout before writing anything. It copies canonical `core/`, `web/`,
  `app.py`, `run.py`, approved public data, and approved brand assets. The six data files are
  explicitly allowlisted; user experience, director skills, private recipes/workflows,
  and trusted publisher stores are excluded. Base64 web assets are handled
  deterministically, decoding the example PNG while preserving legacy aliases. A SHA-256 source manifest is written to
  `workbench/.source-manifest.json`.

The source pin is intentionally exact. When the main repository changes, first
review the source diff, update the canonical commit pin, then regenerate and
review the resulting plugin diff. A moving `main` checkout is not accepted as a
reproducible build input.

## Current file-level comparison

At the pinned source commit, the repository tree comparison reports:
- 54 canonical Python core modules in the main repository and 56 in the plugin.
- 51 shared modules have identical Git blob IDs.
- The only three differing shared modules are `handlers.py`, `manifest.py`,
  and `permissions.py`; each difference is represented by an explicit overlay
  fragment and was reconstructed byte-for-byte from the canonical file plus
  its fragment.
- The two additional plugin modules are `remote.py` and
  `credential_vault.py`.
- All 25 ordinary WebUI files compared byte-for-byte; the example PNG generated
  from the main repository's base64 source also matches byte-for-byte.
- All six approved public data files match the canonical source.
- Five canonical invariant/production test files are synchronized into the
  plugin test suite by the generator.

These are repository-content comparisons, not runtime test results.

## Explicit plugin-only extensions

The generator preserves these DSH-only modules:
- `workbench/core/remote.py`
- `workbench/core/credential_vault.py`

Three small overlays are applied to canonical files:
- `scripts/workbench-overlays/remote-handlers.pyfrag`
- `scripts/workbench-overlays/remote-manifest.pyfrag`
- `scripts/workbench-overlays/remote-permissions.pyfrag`

They register the optional, human-confirmed SSH/SFTP adapter. They are kept as
separate fragments so shared Workbench logic is always regenerated from the
canonical repository. Unknown extra Python modules cause the generator to fail
closed rather than being silently overwritten or deleted.

The following remain deliberately plugin/package-owned and are not copied from
the private main repository: sanitized `config.template.json`, package-specific
Python dependency metadata, public-only data/templates, and sanitized workflow
examples. User-specific prompts, private experience records, credentials,
publisher private keys, and account-specific data must never be copied into this
runtime.

## Migrated drift

The plugin-only improvements identified during comparison have been migrated
back into the canonical main repository before pinning this source. Their
invariant tests were migrated into the main test suite as well:
- flywheel append rejection is now a failure, not a false success;
- gallery asset relations and metadata validation are in the canonical gallery;
- matrix queries support task type and quality tier;
- reproduction variant generation rejects an empty prefix;
- portfolio/gallery/methodology/capability/public-default/conformance API routes
  are in the canonical API;
- the example gallery image loader supports both the main repository's base64
  asset and a decoded PNG.

The main repository also has the authenticated human-verification gate,
fresh continuity recheck, and finite-duration validation. These are regenerated
into the plugin snapshot from the pinned source.

## Remaining release blockers

The generator has been committed but has not yet been executed against a local
clean checkout of the pinned private source. Therefore generation, hash
manifest, Python tests, TypeScript build, and DSH runtime remain UNKNOWN until
run locally. Do not publish the plugin yet.
