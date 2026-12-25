import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const read = path => readFile(new URL('../' + path, import.meta.url), 'utf8')
const pkg = JSON.parse(await read('package.json'))
const schema = JSON.parse(await read('src/contract/package.schema.json'))
const assetSchema = JSON.parse(await read('src/contract/creative-asset.schema.json'))
const agentReportSchema = JSON.parse(await read('src/contract/agent-conformance-report.schema.json'))
const patch = await read('cordis.patch.yml')
const host = await read('src/index.ts')
const gateway = await read('src/workbench-client.ts')
const client = await read('src/client/index.ts')
const matrixApi = await read('workbench/core/api.py')
const conformance = await read('workbench/core/conformance.py')
const matrixProvider = await read('workbench/core/matrix_provider.py')
const integration = await read('docs/MAINLINE-INTEGRATION-MATRIX.md')
const assetContract = await read('docs/UNIFIED-ASSET-CONTRACT-v1.md')
const agentProtocol = await read('docs/AGENT-CONFORMANCE-PROTOCOL-v1.md')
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
for (const tool of ['cloud_gpu_workbench_overview', 'cloud_gpu_workbench_manifest', 'cloud_gpu_workbench_list_projects', 'cloud_gpu_workbench_list_batches', 'cloud_gpu_workbench_get_matrix', 'cloud_gpu_workbench_query_matrix', 'cloud_gpu_workbench_list_workflows', 'cloud_gpu_workbench_get_workflow', 'cloud_gpu_workbench_get_methodology', 'cloud_gpu_workbench_list_recipes', 'cloud_gpu_workbench_get_leaderboard_status', 'cloud_gpu_workbench_get_conformance_spec']) {
  assert.ok(host.includes(tool), 'missing Host tool: ' + tool)
}
for (const type of ['plugin', 'capability', 'creative_asset', 'data']) {
  assert.ok(schema.allOf.some(rule => JSON.stringify(rule).includes(type)), 'missing package payload schema: ' + type)
}
assert.equal(assetSchema.required.includes('asset_id'), true)
assert.equal(agentReportSchema.properties.overall_status.enum.includes('UNKNOWN'), true)
assert.match(loader, /creativeAssetSchema/)
assert.match(loader, /verifySignature/)
assert.match(loader, /QUARANTINED_MANUAL_REVIEW/)
assert.match(loader, /Package files do not exactly match/)
assert.match(matrixApi, /h_agent_conformance_spec/)
assert.match(conformance, /preflight_required/)
assert.match(matrixApi, /h_matrix_status/)
assert.match(matrixApi, /h_matrix_query/)
assert.match(matrixProvider, /quality_tier/)
assert.match(integration, /SERVER_NOT_CONFIGURED/)
assert.match(assetContract, /Q1/)
assert.match(agentProtocol, /CONTRACT_MISMATCH/)
console.log('PASS: Workbench plugin package contract and safety invariants')
