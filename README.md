# DSH Cloud GPU Workbench

**This plugin is the Workbench product. DSH is a host, not the product.**

The plugin embeds the existing Cloud GPU Workbench UI in DSH while preserving the standalone Workbench service and its local WebUI. The product implementation is extracted from the existing `cloud-gpu-workbench` mainline/base reference; this repository is the DSH distribution and cross-agent integration layer, not a rewrite.

## Product composition

- **Workbench UI:** existing web application, projects, gallery/lightbox, review actions and settings.
- **Workbench gateway:** existing loopback HTTP API and Agent manifest, reused rather than reimplemented.
- **Workbench plugin:** DSH Host adapter plus browser Client contribution. It adds a Workbench section inside DSH and exposes read-only manifest/capability tools.
- **Portable package contract:** common envelope for plugin, capability, creative_asset and data packages. Existing GPU-specific package schema remains a data payload extension.

## Run

1. Install this package into a DSH web profile and apply `cordis.patch.yml`.
2. Ensure Python 3.10+ and install the bundled backend dependency with `python -m pip install -r workbench/requirements.txt`.
3. Start/restart DSH Web. The Host adapter starts the bundled Workbench service if it is not already running.
4. Open Settings → 云 GPU 工作台.

The package includes the extracted Python service, core modules, UI, sanitized product defaults and brand assets. The service remains independently runnable with `workbench/run.py`.

## Current boundaries

- DSH baseline: `dsh-v0.1.1-rc.2` / `b150a551` (developer preview).
- No arbitrary `/api/op` forwarding and no Workbench write token in browser code.
- The Workbench remains independently runnable and can be connected to other Agents through its existing harness-agnostic manifest/API.
- A package signature or digest is not a sandbox. Executable plugins require explicit trust and permissions; asset scripts remain data and are never auto-executed.

## Validation

Source integration is in progress. A committed source file is not evidence of a successful DSH runtime load. Build and live DSH validation remain UNKNOWN until executed against the pinned DSH checkout.
