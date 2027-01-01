# DSH / Cordis host patch compatibility and rollback

`cordis.patch.yml` is a DSH Web host adapter, not part of the harness-neutral Agent contract.

## Compatibility boundary

- The patch uses the Cordis `insert` shape and exposes the plugin configuration object.
- The repository does not pin a verified DSH Web host release range. Treat host compatibility as **UNKNOWN** until the target DSH build loads the plugin and registers the tools.
- Keep the Workbench endpoint loopback-only. Do not change the default URL to a wildcard bind.
- After every DSH/Cordis upgrade, verify patch parsing, plugin injection, configuration defaults, all registered read-only tools, and disposal behavior in a disposable host profile.

## Upstream client-slot contract cross-check

The current upstream DeepSeek Harness documentation describes `settings.section` as the extension point for a feature's own Settings page and requires cross-package contributions to use `ctx.slots.inject(key, callback)` so registration follows the owner's declaration lifetime:

- https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-settings/README.md
- https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/slots.md

The upstream Harness README currently documents `http://127.0.0.1:3080` as the default Web UI address: https://github.com/deepseek-ai/deepseek-harness#run. The Workbench CORS allowlist therefore explicitly includes both `127.0.0.1:3080` and `localhost:3080`, while retaining 3081 for existing configured deployments.

These documents confirm the API shape used by `src/client/index.ts` and the default port used for CORS; they do **not** establish the exact compatible DSH release range or replace a real-host render test.

## Rollback

1. Disable or remove the `dsh-cloud-gpu-plugin` entry from the DSH Web plugin configuration.
2. Restore the previous host plugin bundle / lockfile version.
3. Stop the Workbench process started for this plugin; do not kill an unrelated process that happens to own the configured port.
4. Confirm the DSH host starts without the plugin and that no plugin tools remain registered.
5. Re-enable the previous known-good plugin version only after the host smoke test passes.

Do not edit the host's bundled Cordis files in place. A patch incompatibility should fail closed and be rolled back at the host plugin layer.
