export class WorkbenchClientError extends Error {
  readonly status: 'UNKNOWN' | 'NOT_READY' | 'TIMEOUT' | 'FORBIDDEN' | 'LOGIN_REQUIRED' = 'UNKNOWN'
  constructor(readonly code: string, message: string, readonly remediation: string, readonly retryable: boolean, readonly httpStatus?: number) {
    super(message)
    this.name = 'WorkbenchClientError'
  }
}

const SENSITIVE_RESPONSE_KEY = /(?:password|passwd|secret|token|authorization|api[_-]?key|private[_-]?key|credential|cookie|client[_-]?secret|environment)/i

function redactSensitiveResponse(value: unknown, depth = 0): unknown {
  if (depth > 32) throw new WorkbenchClientError('RESPONSE_SHAPE_INVALID', 'Workbench response nesting limit exceeded', 'Reduce the response depth and retry the read-only request.', false)
  if (typeof value === 'string') return value.replace(/(?:[A-Za-z]:\\[^\s"']+|\\\\[^\s"']+|\/(?:home|Users|mnt|var|tmp|opt)\/[^\s"']+)/g, '[LOCAL_PATH_REDACTED]')
  if (Array.isArray(value)) return value.map(item => redactSensitiveResponse(item, depth + 1))
  if (value && typeof value === 'object') {
    const result: Record<string, unknown> = {}
    for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
      result[key] = SENSITIVE_RESPONSE_KEY.test(key) ? '[REDACTED]' : redactSensitiveResponse(item, depth + 1)
    }
    return result
  }
  return value
}

export interface WorkbenchOperation { id?: string; op?: string; name?: string; description?: string; risk?: string; [key: string]: unknown }
export interface WorkbenchManifest { schema_version?: string; harness_agnostic?: boolean; capabilities?: string[]; ops?: WorkbenchOperation[]; [key: string]: unknown }

const QUERY_ALLOWLIST: Record<string, ReadonlySet<string>> = {
  '/api/gallery/assets': new Set(['kind', 'q', 'limit']),
  '/api/gallery/asset': new Set(['asset_id']),
  '/api/experience/search': new Set(['q']),
  '/api/capability-package': new Set(['package_id', 'version']),
  '/api/public-defaults/workflow': new Set(['recipe_id']),
  '/api/matrix/query': new Set(['gpu_id', 'precision_tier', 'task_type', 'quality_tier']),
}

const READ_PATHS = new Set([
  '/api/health',
  '/api/home/status',
  '/api/projects',
  '/api/portfolio/tree',
  '/api/gallery/assets',
  '/api/gallery/asset',
  '/api/batches',
  '/api/backup/status',
  '/api/data-updates/status',
  '/api/experience',
  '/api/experience/search',
  '/api/capability-packages',
  '/api/capability-package',
  '/api/flywheel/rates',
  '/api/recipes',
  '/api/workflows',
  '/api/public-defaults/workflows',
  '/api/public-defaults/workflow',
  '/api/methodology',
  '/api/agent_conformance/spec',
  '/api/agent_tools/manifest',
  '/api/matrix',
  '/api/matrix/query',
  '/api/leaderboard',
])

export class WorkbenchClient {
  private baseUrl: string
  constructor(baseUrl: string, private readonly timeoutMs: number) {
    this.baseUrl = WorkbenchClient.normalizeBaseUrl(baseUrl)
    if (!Number.isFinite(timeoutMs) || timeoutMs < 500 || timeoutMs > 30000) throw new Error('Invalid Workbench timeout')
  }
  private static normalizeBaseUrl(baseUrl: string): string {
    const parsed = new URL(baseUrl)
    if (!['http:', 'https:'].includes(parsed.protocol)) throw new Error('Workbench URL must use HTTP(S)')
    if (!['127.0.0.1', 'localhost', '::1'].includes(parsed.hostname.toLowerCase())) throw new Error('Only loopback Workbench URLs are allowed')
    return parsed.href.endsWith('/') ? parsed.href.slice(0, -1) : parsed.href
  }
  setBaseUrl(baseUrl: string): void { this.baseUrl = WorkbenchClient.normalizeBaseUrl(baseUrl) }
  async getJson<T = Record<string, unknown>>(path: string): Promise<T> {
    if (!path.startsWith('/api/') || path.startsWith('//') || path.includes('\\') || /%(?:2e|2f|5c)/i.test(path) || path.split(/[/?#]/).some(part => part === '.' || part === '..')) {
      throw new WorkbenchClientError('BAD_REQUEST', 'Workbench path rejected before URL normalization', 'Use only a registered fixed API path; encoded separators and traversal segments are forbidden.', false)
    }
    const target = new URL(path, this.baseUrl)
    const base = new URL(this.baseUrl)
    if (target.origin !== base.origin || target.username || target.password || target.hash) throw new WorkbenchClientError('FORBIDDEN', 'Workbench request escaped the configured origin', 'Use the configured loopback Workbench origin only.', false)
    if (!READ_PATHS.has(target.pathname) && target.pathname !== '/api/agent_spec' && !/^\/api\/workflow\/[A-Za-z0-9._-]+$/.test(target.pathname)) throw new WorkbenchClientError('FORBIDDEN', 'Workbench endpoint is not in the read-only allowlist', 'Use a registered read-only GET tool; arbitrary routes and /api/op are forbidden.', false)
    const allowedQuery = QUERY_ALLOWLIST[target.pathname] ?? new Set<string>()
    const seenQuery = new Set<string>()
    for (const [key, value] of target.searchParams) {
      if (!allowedQuery.has(key) || seenQuery.has(key) || value.length > 256 || /[\u0000-\u001f\u007f]/.test(value)) throw new WorkbenchClientError('BAD_REQUEST', 'Workbench query parameter is not allowed: ' + key, 'Use only documented parameters once each, with values no longer than 256 characters.', false)
      seenQuery.add(key)
    }
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutMs)
    try {
      const response = await fetch(target.toString(), { method: 'GET', headers: { accept: 'application/json' }, signal: controller.signal })
      if (!response.ok) throw new WorkbenchClientError(response.status === 401 ? 'UNAUTHORIZED' : response.status === 403 ? 'FORBIDDEN' : response.status === 413 ? 'PAYLOAD_TOO_LARGE' : response.status === 503 ? 'SERVICE_UNAVAILABLE' : response.status === 404 ? 'NOT_READY' : 'HTTP_ERROR', `Workbench returned HTTP ${response.status} for ${path}`, response.status === 401 ? 'The local Workbench login session has expired. Sign in once, then retry; no other confirmation is required.' : 'Check local service state, optional subsystem configuration and request parameters.', response.status >= 500, response.status)
      const body: unknown = await response.json()
      if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error(`Invalid JSON object from ${path}`)
      return redactSensitiveResponse(body) as T
    } catch (error) {
      if (error instanceof WorkbenchClientError) throw error
      if (error instanceof Error && error.name === 'AbortError') throw new WorkbenchClientError('UPSTREAM_TIMEOUT', 'Workbench request timed out', 'Check Python 3.10+, backend dependencies, service startup and configured port; then retry this read-only request.', true)
      const causeCode = error && typeof error === 'object' && 'cause' in error
        ? String((error as { cause?: { code?: unknown } }).cause?.code ?? '')
        : ''
      if (causeCode === 'ECONNREFUSED' || causeCode === 'ECONNRESET') throw new WorkbenchClientError('NOT_READY', 'Workbench service is not ready', 'Start the local Workbench service and confirm that the configured loopback port is listening.', true)
      throw new WorkbenchClientError('UNKNOWN', 'Workbench request failed', 'Check that the local Workbench service is running and its Python dependencies are installed.', true)
    } finally { clearTimeout(timer) }
  }
  async getManifest(): Promise<WorkbenchManifest> {
    return this.getJson<WorkbenchManifest>('/api/agent_spec')
  }
  async getOverview(): Promise<Record<string, unknown>> {
    const paths = ['/api/health', '/api/home/status', '/api/projects', '/api/batches', '/api/backup/status'] as const
    const values = await Promise.all(paths.map(async path => {
      try { return { status: 'READY', data: await this.getJson(path) } }
      catch (error) {
        const known = error instanceof WorkbenchClientError
        const status = known && error.code === 'UNAUTHORIZED' ? 'LOGIN_REQUIRED' : known && error.code === 'NOT_READY' ? 'NOT_READY' : known && error.code === 'UPSTREAM_TIMEOUT' ? 'TIMEOUT' : known && error.code === 'FORBIDDEN' ? 'FORBIDDEN' : 'UNKNOWN'
        return { status, error: known ? error.message : 'Workbench request failed', remediation: known ? error.remediation : 'Check local service readiness and retry.' }
      }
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
  async getMatrix(): Promise<Record<string, unknown>> {
    return this.getJson('/api/matrix')
  }
  async queryMatrix(filters: { gpu_id?: string; precision_tier?: string; task_type?: string; quality_tier?: string }): Promise<Record<string, unknown>> {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value)
    const query = params.toString()
    return this.getJson('/api/matrix/query' + (query ? '?' + query : ''))
  }
  async getBackupStatus(): Promise<Record<string, unknown>> {
    return this.getJson('/api/backup/status')
  }
  async getDataUpdateStatus(): Promise<Record<string, unknown>> {
    return this.getJson('/api/data-updates/status')
  }
  async getPortfolioTree(): Promise<Record<string, unknown>> {
    return this.getJson('/api/portfolio/tree')
  }
  async listGalleryAssets(filters: { kind?: 'image' | 'video'; q?: string; limit?: number } = {}): Promise<Record<string, unknown>> {
    const params = new URLSearchParams()
    if (filters.kind) params.set('kind', filters.kind)
    if (filters.q) params.set('q', filters.q)
    if (filters.limit) params.set('limit', String(filters.limit))
    const query = params.toString()
    return this.getJson('/api/gallery/assets' + (query ? '?' + query : ''))
  }
  async getGalleryAsset(assetId: string): Promise<Record<string, unknown>> {
    if (!/^lib-[0-9a-f]{24}$/.test(assetId)) throw new Error('Invalid gallery asset id')
    return this.getJson('/api/gallery/asset?asset_id=' + encodeURIComponent(assetId))
  }
  async listExperience(): Promise<Record<string, unknown>> {
    return this.getJson('/api/experience')
  }
  async searchExperience(query: string): Promise<Record<string, unknown>> {
    return this.getJson('/api/experience/search?q=' + encodeURIComponent(query))
  }
  async getFlywheelRates(): Promise<Record<string, unknown>> {
    return this.getJson('/api/flywheel/rates')
  }
  async listCapabilityPackages(): Promise<Record<string, unknown>> {
    return this.getJson('/api/capability-packages')
  }
  async getCapabilityPackage(packageId: string, version: string): Promise<Record<string, unknown>> {
    if (!/^[a-z0-9][a-z0-9._-]{2,127}$/.test(packageId)) throw new Error('Invalid capability package id')
    if (!/^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/.test(version)) throw new Error('Invalid capability package version')
    return this.getJson('/api/capability-package?package_id=' + encodeURIComponent(packageId) + '&version=' + encodeURIComponent(version))
  }
  async listRecipes(): Promise<Record<string, unknown>> {
    return this.getJson('/api/recipes')
  }
  async getMethodology(): Promise<Record<string, unknown>> {
    return this.getJson('/api/methodology')
  }
  async getConformanceSpec(): Promise<Record<string, unknown>> {
    return this.getJson('/api/agent_conformance/spec')
  }
  async getAgentToolsManifest(): Promise<Record<string, unknown>> {
    return this.getJson('/api/agent_tools/manifest')
  }
  async listPublicWorkflowTemplates(): Promise<Record<string, unknown>> {
    return this.getJson('/api/public-defaults/workflows')
  }
  async getPublicWorkflowTemplate(recipeId: string): Promise<Record<string, unknown>> {
    if (!/^[a-z0-9][a-z0-9._-]{2,127}$/.test(recipeId)) throw new Error('Invalid public recipe id')
    return this.getJson('/api/public-defaults/workflow?recipe_id=' + encodeURIComponent(recipeId))
  }
  async listWorkflows(): Promise<Record<string, unknown>> {
    return this.getJson('/api/workflows')
  }
  async getWorkflow(id: string): Promise<Record<string, unknown>> {
    if (!/^[A-Za-z0-9._-]{1,128}$/.test(id)) throw new Error('Invalid workflow id')
    return this.getJson('/api/workflow/' + encodeURIComponent(id))
  }
  async getLeaderboardStatus(): Promise<Record<string, unknown>> {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), this.timeoutMs)
    try {
      const response = await fetch(this.baseUrl + '/api/leaderboard', { method: 'GET', headers: { accept: 'application/json' }, signal: controller.signal })
      const body: unknown = await response.json()
      return { http_status: response.status, status: response.ok ? 'READY' : 'UNKNOWN', data: redactSensitiveResponse(body) }
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') throw new WorkbenchClientError('UPSTREAM_TIMEOUT', 'Workbench leaderboard request timed out', 'Check the local service and retry the read-only status request.', true)
      const causeCode = error && typeof error === 'object' && 'cause' in error ? String((error as { cause?: { code?: unknown } }).cause?.code ?? '') : ''
      if (causeCode === 'ECONNREFUSED' || causeCode === 'ECONNRESET') throw new WorkbenchClientError('NOT_READY', 'Workbench service is not ready', 'Start the local Workbench service and confirm the configured loopback port.', true)
      throw new WorkbenchClientError('UNKNOWN', 'Workbench leaderboard request failed', 'Check the local Workbench service and retry.', true)
    } finally { clearTimeout(timer) }
  }
}
