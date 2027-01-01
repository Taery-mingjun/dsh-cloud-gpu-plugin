import { randomUUID } from 'node:crypto'
import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { Schema } from '@deepseek-ai/schemastery'
import { WorkbenchClient, WorkbenchClientError, type WorkbenchManifest } from './workbench-client.js'
export { importPackage, listPackages } from './package-loader.js'
export { validateWorkspaceConfig, validateActionBinding } from './workspace-config.js'
export { WorkbenchClient, WorkbenchClientError }
export { PluginProcessHost, type PluginHostOptions, type PluginManifest, type PluginApproval } from './plugin-runtime.js'
import { ensureWorkbench, stopWorkbench } from './runtime-manager.js'
export { stopWorkbench } from './runtime-manager.js'

export const name = 'dsh-cloud-gpu-plugin'
export const inject = ['tools']
export interface Config { workbenchUrl: string; requestTimeoutMs: number; autoStartWorkbench?: boolean; pythonExecutable?: string }
export const Config = Schema.object({
  workbenchUrl: Schema.string().default('http://127.0.0.1:8199'),
  requestTimeoutMs: Schema.number().default(8000),
  autoStartWorkbench: Schema.boolean().default(true),
  pythonExecutable: Schema.string().default(''),
})

type AgentToolEnvelope<T> = { ok: true; data: T; error: ''; code: 'OK'; request_id: string; protocol_version: 1 } | { ok: false; data: { status: 'UNKNOWN' | 'NOT_READY' | 'TIMEOUT' | 'FORBIDDEN' | 'LOGIN_REQUIRED'; retryable: boolean; remediation: string }; error: string; code: string; request_id: string; protocol_version: 1 }

let runtimeReady: Promise<void> = Promise.resolve()

async function safeAgentCall<T>(operation: () => Promise<T>): Promise<AgentToolEnvelope<T>> {
  const request_id = randomUUID()
  try {
    await runtimeReady
    const data = await operation()
    return { ok: true, data, error: '', code: 'OK', request_id, protocol_version: 1 }
  } catch (error) {
    const known = error instanceof WorkbenchClientError
    return {
      ok: false,
      data: {
        status: known && error.code === 'NOT_READY' ? 'NOT_READY' : known && error.code === 'UPSTREAM_TIMEOUT' ? 'TIMEOUT' : known && error.code === 'FORBIDDEN' ? 'FORBIDDEN' : known && error.code === 'UNAUTHORIZED' ? 'LOGIN_REQUIRED' : 'UNKNOWN',
        retryable: known ? error.retryable : true,
        remediation: known ? error.remediation : 'Confirm the local Workbench service is ready and retry; do not expose environment details or stack traces.'
      },
      error: known ? error.message : 'Workbench request failed',
      code: known ? error.code : 'UNKNOWN',
      request_id,
      protocol_version: 1
    }
  }
}

export function apply(ctx: Context, config: Config): void {
  const client = new WorkbenchClient(config.workbenchUrl, config.requestTimeoutMs)
  if (config.autoStartWorkbench !== false) {
    runtimeReady = ensureWorkbench({ workbenchUrl: config.workbenchUrl, pythonExecutable: config.pythonExecutable, logger: ctx.logger, onUrlResolved: url => client.setBaseUrl(url) }).then(() => undefined)
  }

  ctx.on('dispose', () => {
    void stopWorkbench(config.workbenchUrl).then(status => {
      if (status === 'STOPPED') ctx.logger?.info?.('[cloud-gpu-workbench] plugin-owned Workbench process group stopped')
    })
  })

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_overview',
    description: 'Read local Workbench health, home status, projects, batches and backup status. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getOverview()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_manifest',
    description: 'Read the local Cloud GPU Workbench capability manifest. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: AgentToolEnvelope<WorkbenchManifest>) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getManifest()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_projects',
    description: 'List local Workbench projects. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listProjects()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_batches',
    description: 'List local Workbench production batches and review assets. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listBatches()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_matrix',
    description: 'Read public GPU/model matrix status and catalog summary. Empty or unavailable data remains UNKNOWN.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getMatrix()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_query_matrix',
    description: 'Query verified matrix entries by GPU, compute precision, task type and Q1-Q5 quality tier. Read-only.',
    parameters: { type: 'object', properties: { gpu_id: { type: 'string' }, precision_tier: { type: 'string' }, task_type: { type: 'string' }, quality_tier: { type: 'string', enum: ['Q1', 'Q2', 'Q3', 'Q4', 'Q5'] } }, additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { gpu_id?: string; precision_tier?: string; task_type?: string; quality_tier?: string }) { return await safeAgentCall(() => client.queryMatrix(args)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_public_workflow_templates',
    description: 'List sanitized PRODUCT_DEFAULT ComfyUI workflow templates available for reuse. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listPublicWorkflowTemplates()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_public_workflow_template',
    description: 'Read one sanitized public workflow template by recipe ID. It is data only and is never executed by Workbench.',
    parameters: { type: 'object', properties: { recipe_id: { type: 'string', minLength: 3, maxLength: 128 } }, required: ['recipe_id'], additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { recipe_id: string }) { return await safeAgentCall(() => client.getPublicWorkflowTemplate(args.recipe_id)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_workflows',
    description: 'List local Workbench workflows for Agent alignment checks. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listWorkflows()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_leaderboard_status',
    description: 'Read leaderboard service status. SERVER_NOT_CONFIGURED is returned as UNKNOWN, not as a live ranking.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getLeaderboardStatus()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_agent_tools_manifest',
    description: 'Read the machine-readable registry of all DSH Host read-only tools, paths, parameters, result envelopes and security boundaries. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getAgentToolsManifest()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_conformance_spec',
    description: 'Read the machine-readable protocol that tells the Agent how to map its existing workflows, identify gaps, run preflight and return evidence. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getConformanceSpec()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_methodology',
    description: 'Read product-owned general methodology. User-private prompts and private experience records are not returned.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getMethodology()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_recipes',
    description: 'List locally configured recipes visible to the current Workbench user. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listRecipes()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_workflow',
    description: 'Read one existing user workflow by ID for conformance mapping. Read-only.',
    parameters: { type: 'object', properties: { workflow_id: { type: 'string', minLength: 1, maxLength: 128 } }, required: ['workflow_id'], additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { workflow_id: string }) { return await safeAgentCall(() => client.getWorkflow(args.workflow_id)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_backup_status',
    description: 'Read local asset backup status before any remote instance release or cleanup decision. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getBackupStatus()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_data_update_status',
    description: 'Read signed public data update freshness and verification status. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getDataUpdateStatus()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_portfolio_tree',
    description: 'Read the local project/portfolio hierarchy for workflow alignment. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getPortfolioTree()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_gallery_assets',
    description: 'List local image/video assets and their metadata without triggering first-run example seeding. Read-only.',
    parameters: { type: 'object', properties: { kind: { type: 'string', enum: ['image', 'video'] }, q: { type: 'string', maxLength: 128 }, limit: { type: 'integer', minimum: 1, maximum: 5000 } }, additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { kind?: 'image' | 'video'; q?: string; limit?: number }) { return await safeAgentCall(() => client.listGalleryAssets(args)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_gallery_asset',
    description: 'Read one local work asset and its metadata, including an attached prompt when present. Read-only.',
    parameters: { type: 'object', properties: { asset_id: { type: 'string', pattern: '^lib-[0-9a-f]{24}$'
 } }, required: ['asset_id'], additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { asset_id: string }) { return await safeAgentCall(() => client.getGalleryAsset(args.asset_id)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_experience',
    description: 'Read the current user-local experience library for workflow alignment. Read-only; records are not uploaded.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listExperience()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_search_experience',
    description: 'Search the current user-local experience library. Read-only.',
    parameters: { type: 'object', properties: { query: { type: 'string', minLength: 1, maxLength: 256 } }, required: ['query'], additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { query: string }) { return await safeAgentCall(() => client.searchExperience(args.query)) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_flywheel_rates',
    description: 'Read the current local flywheel/experience contribution rates. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.getFlywheelRates()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_capability_packages',
    description: 'List locally installed capability packages and their signature verification status. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await safeAgentCall(() => client.listCapabilityPackages()) },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_get_capability_package',
    description: 'Read one locally installed, signature-verified capability package by stable ID and version. Read-only.',
    parameters: { type: 'object', properties: { package_id: { type: 'string', minLength: 3, maxLength: 128 }, version: { type: 'string', pattern: '^[0-9]+\\.[0-9]+\\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$'
}
 } }, required: ['package_id', 'version'], additionalProperties: false },
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute(args: { package_id: string; version: string }) { return await safeAgentCall(() => client.getCapabilityPackage(args.package_id, args.version)) },
  }))

  ctx.logger?.info?.(`[${name}] registered Workbench overview, manifest, projects, batches, matrix, methodology, recipes, public templates, workflows, conformance and experience, capability package, conformance and leaderboard status tools`)
}

export { convertLegacyAddonToEnvelope, importLegacyAddon, type LegacyAddonInput, type LegacyBridgeOptions, type LegacyImportOptions } from './legacy-addon-bridge.js'
