export interface WorkbenchOperation { id?: string; op?: string; name?: string; description?: string; risk?: string; [key: string]: unknown }
export interface WorkbenchManifest { schema_version?: string; harness_agnostic?: boolean; capabilities?: string[]; ops?: WorkbenchOperation[]; [key: string]: unknown }

export class WorkbenchClient {
  private readonly baseUrl: string
  constructor(baseUrl: string, private readonly timeoutMs: number) {
    const parsed = new URL(baseUrl)
    if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Workbench URL must use HTTP(S)')
    if (!['127.0.0.1', 'localhost', '::1'].includes(parsed.hostname.toLowerCase())) throw new Error('Only loopback Workbench URLs are allowed')
    this.baseUrl = parsed.toString().replace(/\\/$/, '')
  }
  async getManifest(): Promise<WorkbenchManifest> {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutMs)
    try {
      const response = await fetch(`${this.baseUrl}/api/agent_spec`, { method: 'GET', headers: { accept: 'application/json' }, signal: controller.signal })
      if (!response.ok) throw new Error(`Workbench returned HTTP ${response.status}`)
      const body: unknown = await response.json()
      if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error('Invalid Workbench manifest')
      return body as WorkbenchManifest
    } finally { clearTimeout(timer) }
  }
}
