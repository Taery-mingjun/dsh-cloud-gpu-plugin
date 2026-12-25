import type { Context } from '@deepseek-ai/cordis'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { WorkbenchClient, type WorkbenchManifest } from './workbench-client.js'

export const name = 'dsh-cloud-gpu-plugin'
export const inject = ['tools']
export interface Config { workbenchUrl: string; requestTimeoutMs: number }
export const Config = {
  workbenchUrl: 'http://127.0.0.1:8199',
  requestTimeoutMs: 8000,
}

export function apply(ctx: Context, config: Config): void {
  const client = new WorkbenchClient(config.workbenchUrl, config.requestTimeoutMs)
  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_manifest',
    description: 'Read the local Cloud GPU Workbench capability manifest. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: WorkbenchManifest) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() { return await client.getManifest() },
  }))
  ctx.tools.register(defineTool({
    name: 'cloud_gpu_workbench_list_capabilities',
    description: 'List capabilities declared by the local Cloud GPU Workbench. Read-only.',
    parameters: {},
    output: { schema: { type: 'object' }, render: (_args: unknown, value: unknown) => [{ type: 'text', text: JSON.stringify(value, null, 2) }] },
    async execute() {
      const manifest = await client.getManifest()
      return { schema_version: manifest.schema_version ?? null, harness_agnostic: manifest.harness_agnostic ?? null, capabilities: manifest.capabilities ?? [], operations: (manifest.ops ?? []).map(op => ({ id: op.id ?? op.op ?? null, name: op.name ?? null, description: op.description ?? null, risk: op.risk ?? null })) }
    },
  }))
  ctx.logger?.info?.(`[${name}] registered read-only Workbench tools`)
}
