# dsh-cloud-gpu-plugin

Private development repository for a DSH adapter to the Cloud GPU Workbench and a cross-agent package contract.

## Scope

- Keep `cloud-gpu-workbench` as the existing GUI and local gateway.
- Use DSH as the first adapter/MVP, not as the only supported Agent.
- Reuse the Workbench manifest, dispatch and permission system; do not duplicate the production workflow.
- Start with read-only capability discovery over the loopback gateway (`http://127.0.0.1:8199`).
- Treat DSH Host plugins and browser Client plugins as separate integration surfaces. The in-DSH page UI needs a separately built `dsh.client` plugin.
- Keep this repository private until explicitly approved for publication.

## Safety boundary

The first adapter must not expose arbitrary `/api/op` forwarding, write tokens, destructive operations, or cloud-spend actions. Package hashes/signatures are not a sandbox. Do not claim process isolation until it is implemented and tested.

## Status

Repository initialized. Implementation and DSH runtime validation are still in progress. See `docs/` for the contract and integration plan.
