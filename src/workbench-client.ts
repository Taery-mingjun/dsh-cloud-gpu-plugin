export interface WorkbenchOperation { id?: string; op?: string; name?: string; description?: string; risk?: string; [key: string]: unknown }
export interface WorkbenchManifest { schema_version?: string; harness_agnostic?: boolean; capabilities?: string[]; ops?: WorkbenchOperation[]; [key: string]: unknown }

const READ_PATHS = new Set([
  '/api/health',
  '/api/home/status',
  '/api/projects',
  '/api/batches',
  '/api/backup/status',
  '/api/experience',
  '/api/recipes',
  '/api/workflows',
])

export class WorkbenchClient {
  private readonly baseUrl: string
  constructor(baseUrl: string, private readonly timeoutMs: number) {
    const parsed = new URL(baseUrl)
    if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Workbench URL must use HTTP(S)')
    if (!['127.0.0.1', 'localhost', '::1'].includes(parsed.hostname.toLowerCase())) throw new Error('Only loopback Workbench URLs are allowed')
    if (!Number.isFinite(timeoutMs) || timeoutMs < 500 || timeoutMs > 30000) throw new Error('Invalid Workbench timeout')
    this.baseUrl = parsed.toString().replace(/\\/$/, '')
  }
  async getJson<T = Record<string, unknown>>(path: string): Promise<T> {
    if (!READ_PATHS.has(path) && path !== '/api/agent_spec') throw new Error('Workbench endpoint is not in the read-only allowlist')
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutMs)
    try {
      const response = await fetch(`${this.baseUrl}${path}`, { method: 'GET', headers: { accept: 'application/json' }, signal: controller.signal })
      if (!response.ok) throw new Error(`Workbench returned HTTP ${response.status} for ${path}`)
      const body: unknown = await response.json()
      if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error(`Invalid JSON object from ${path}`)
      return body as T
    } finally { clearTimeout(timer) }
  }
  async getManifest(): Promise<WorkbenchManifest> {
    return this.getJson<WorkbenchManifest>('/api/agent_spec')
  }
  async getOverview(): Promise<Record<string, unknown>> {
    const paths = ['/api/health', '/api/home/status', '/api/projects', '/api/batches', '/api/backup/status'] as const
    const values = await Promise.all(paths.map(async path => {
      try { return { status: 'READY', data: await this.getJson(path) } }
      catch (error) { return { status: 'UNKNOWN', error: error instanceof Error ? error.message : String(error) } }
    }))
    return {
      health: values[0],
      home: values[1],
      projects: values[2],
      batches: values[3],
      backup: values[4],
      source: 'local-cloud-gpu-workbench',
    }
  }
  async listProjects(): Promise<Record<string, unknown>> {
    return this.getJson('/api/projects')
  }
  async listBatches(): Promise<Record<string, unknown>> {
    return this.getJson('/api/batches')
  }
}
