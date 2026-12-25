import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const read = path => readFile(new URL('../' + path, import.meta.url), 'utf8')
const pkg = JSON.parse(await read('package.json'))
const schema = JSON.parse(await read('src/contract/package.schema.json'))
const patch = await read('cordis.patch.yml')
const host = await read('src/index.ts')
const gateway = await read('src/workbench-client.ts')
const client = await read('src/client/index.ts')
const loader = await read('src/package-loader.ts')

assert.equal(pkg.dsh?.client?.platform, 'web', 'DSH client platform must be web')
assert.equal(pkg.exports?.['./client']?.default, './lib/client.js', 'client export must point to lib/client.js')
for (const id of ['@deepseek-ai/dsh-client-runtime', '@deepseek-ai/dsh-client-ui-settings', '@deepseek-ai/dsh-client-ui-slots']) {
  assert.ok(pkg.dsh.client.inject.includes(id), 'missing DSH client dependency: ' + id)
}
assert.match(patch, /id:\s*dsh-cloud-gpu-plugin/)
assert.match(client, /settings\.section/)
assert.match(client, /127\.0\.0\.1:8199/)
assert.match(gateway, /Only loopback Workbench URLs are allowed/)
assert.match(gateway, /READ_PATHS/)
assert.doesNotMatch(gateway, /POST|PUT|PATCH|DELETE|X-Forge-Token|api\/op/)
for (const tool of ['cloud_gpu_workbench_overview', 'cloud_gpu_workbench_manifest', 'cloud_gpu_workbench_list_projects', 'cloud_gpu_workbench_list_batches']) {
  assert.ok(host.includes(tool), 'missing Host tool: ' + tool)
}
for (const type of ['plugin', 'capability', 'creative_asset', 'data']) {
  assert.ok(schema.allOf.some(rule => JSON.stringify(rule).includes(type)), 'missing package payload schema: ' + type)
}
assert.match(loader, /verifySignature/)
assert.match(loader, /QUARANTINED_MANUAL_REVIEW/)
assert.match(loader, /Package files do not exactly match/)
console.log('PASS: Workbench plugin package contract and safety invariants')
