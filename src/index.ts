import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { Schema } from '@deepseek-ai/schemastery'
import { WorkbenchClient, type WorkbenchManifest } from './workbench-client.js'
export { importPackage, listPackages } from './package-loader.js'
export { PluginProcessHost, type PluginHostOptions, type PluginManifest, type PluginApproval } from './plugin-runtime.js'
import { ensureWorkbench } from './runtime-manager.js'

export const name = 'dsh-cloud-gpu-plugin'
export const inject = ['tools']
export interface Config { workbenchUrl: string; requestTimeoutMs: number; autoStartWorkbench?: boolean; pythonExecutable?: string }
export const Config = Schema.object({
  workbenchUrl: Schema.string().default('http://127.0.0.1:8199'),
  requestTimeoutMs: Schema.number().default(8000),
  autoStartWorkbench: Schema.boolean().default(true),
  pythonExecutable: Schema.string().default(''),
})

export function apply(ctx: Context, config: Config): void {
  const client = new WorkbenchClient(config.workbenchUrl, config.requestTimeoutMs)
  if (config.autoStartWorkbench !== false) {
    void ensureWorkbench({ workbenchUrl: config.workbenchUrl, pythonExecutable: config.pythonExecutable, logger: ctx.logger })
  }

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_overview',
    description: 'Read local Workbench health, home status, projects, batches and backup status. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await client.getOverview() },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_manifest',
    description: 'Read the local Cloud GPU Workbench capability manifest. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: WorkbenchManifest) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await client.getManifest() },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_projects',
    description: 'List local Workbench projects. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await client.listProjects() },
  }))

  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_batches',
    description: 'List local Workbench production batches and review assets. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await client.listBatches() },
  }))

  ctx.logger?.info?.(`[${name}] registered Workbench overview, manifest, project and batch tools`)
}
