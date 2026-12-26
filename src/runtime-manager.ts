import { spawn } from 'node:child_process'
import { access } from 'node:fs/promises'
import { homedir } from 'node:os'
import { createConnection } from 'node:net'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

export interface RuntimeOptions {
  workbenchUrl: string
  pythonExecutable?: string
  logger?: { info?: (message: string) => void; warn?: (message: string) => void; error?: (message: string) => void }
  onUrlResolved?: (url: string) => void
}

const runtimeRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../workbench')
const startedWorkbenches = new Map<string, number>()
const RUNTIME_ENV_KEYS = ['PATH','HOME','USERPROFILE','APPDATA','LOCALAPPDATA','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LANG','LC_ALL'] as const

function runtimeEnvironment(requestedPort: number): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {}
  for (const key of RUNTIME_ENV_KEYS) if (typeof process.env[key] === 'string') env[key] = process.env[key]
  env.FORGE_PORT = String(requestedPort)
  env.FORGE_USER_DIR = process.env.FORGE_USER_DIR?.trim() || resolveUserDataRoot()
  env.FORGE_DATA_DIR = process.env.FORGE_DATA_DIR?.trim() ? resolve(process.env.FORGE_DATA_DIR) : join(resolveUserDataRoot(), 'data')
  env.PYTHONUNBUFFERED = '1'
  env.PYTHONIOENCODING = 'utf-8'
  env.PYTHONUTF8 = '1'
  return env
}

/** Stop only the process group started by this plugin instance. */
export async function stopWorkbench(baseUrl: string): Promise<'STOPPED' | 'NOT_STARTED' | 'UNKNOWN'> {
  const pid = startedWorkbenches.get(baseUrl)
  if (!pid) return 'NOT_STARTED'
  try {
    if (process.platform === 'win32') {
      await new Promise<void>((resolveDone, reject) => {
        const killer = spawn('taskkill', ['/pid', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
        killer.once('error', reject)
        killer.once('exit', code => code === 0 ? resolveDone() : reject(new Error('taskkill failed')))
      })
    } else {
      process.kill(-pid, 'SIGTERM')
      await new Promise(resolveDelay => setTimeout(resolveDelay, 250))
      try { process.kill(-pid, 'SIGKILL') } catch { /* process group already exited */ }
    }
    startedWorkbenches.delete(baseUrl)
    return 'STOPPED'
  } catch {
    return 'UNKNOWN'
  }
}

export function resolveUserDataRoot(platform = process.platform, env: NodeJS.ProcessEnv = process.env, home = homedir()): string {
  if (env.FORGE_USER_DIR?.trim()) return resolve(env.FORGE_USER_DIR)
  if (platform === 'win32') {
    const root = env.LOCALAPPDATA || env.APPDATA || join(home, 'AppData', 'Local')
    return resolve(root, 'CloudGPUWorkbench')
  }
  if (platform === 'darwin') return join(home, 'Library', 'Application Support', 'CloudGPUWorkbench')
  return resolve(env.XDG_DATA_HOME || join(home, '.local', 'share'), 'CloudGPUWorkbench')
}

async function isPortOccupied(baseUrl: string): Promise<boolean> {
  const target = new URL(baseUrl)
  const port = Number(target.port || (target.protocol === 'https:' ? 443 : 80))
  return await new Promise(resolveResult => {
    const socket = createConnection({ host: target.hostname, port })
    let settled = false
    const finish = (occupied: boolean) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      socket.destroy()
      resolveResult(occupied)
    }
    const timer = setTimeout(() => finish(false), 500)
    socket.once('connect', () => finish(true))
    socket.once('error', () => finish(false))
  })
}

async function isWorkbenchReady(baseUrl: string): Promise<boolean> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 1200)
  try {
    const response = await fetch(new URL('/api/health', baseUrl), {
      method: 'GET',
      headers: { accept: 'application/json' },
      signal: controller.signal,
    })
    if (!response.ok) return false
    const value: unknown = await response.json()
    return !!value && typeof value === 'object' && (value as { ok?: unknown }).ok === true
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

/** Start the extracted local Workbench only when it is not already available. */
export async function ensureWorkbench(options: RuntimeOptions): Promise<'ALREADY_RUNNING' | 'STARTED' | 'UNKNOWN'> {
  if (await isWorkbenchReady(options.workbenchUrl)) {
    options.logger?.info?.('[cloud-gpu-workbench] local service already running')
    return 'ALREADY_RUNNING'
  }
  const entry = resolve(runtimeRoot, 'run.py')
  try {
    await access(entry)
  } catch {
    options.logger?.error?.('[cloud-gpu-workbench] bundled Python runtime is missing')
    return 'UNKNOWN'
  }
  const occupied = await isPortOccupied(options.workbenchUrl)
  if (occupied) options.logger?.warn?.('[cloud-gpu-workbench] configured port is occupied; starting backend auto-port recovery')
  const configured = new URL(options.workbenchUrl)
  const initialPort = Number(configured.port || (configured.protocol === 'https:' ? 443 : 8199))
  const executable = options.pythonExecutable?.trim()
    || process.env.CGW_PYTHON
    || (process.platform === 'win32' ? 'python' : 'python3')
  try {
    const child = spawn(executable, [entry, '--daemon'], {
      cwd: runtimeRoot,
      detached: true,
      stdio: 'ignore',
      windowsHide: true,
      env: runtimeEnvironment(initialPort),
    })
    if (child.pid) startedWorkbenches.set(options.workbenchUrl, child.pid)
    child.once('error', error => {
      startedWorkbenches.delete(options.workbenchUrl)
      options.logger?.warn?.('[cloud-gpu-workbench] Python runtime start failed: ' + error.message)
    })
    child.once('exit', () => startedWorkbenches.delete(options.workbenchUrl))
    child.unref()
  } catch (error) {
    options.logger?.warn?.('[cloud-gpu-workbench] Python runtime start failed: ' + String(error))
    return 'UNKNOWN'
  }
  for (let attempt = 0; attempt < 101; attempt++) {
    const candidatePort = initialPort + attempt
    if (candidatePort > 65535) break
    await new Promise(resolveDelay => setTimeout(resolveDelay, 500))
    const candidate = new URL(options.workbenchUrl)
    candidate.port = String(candidatePort)
    if (await isWorkbenchReady(candidate.href)) {
      options.onUrlResolved?.(candidate.href)
      options.logger?.info?.('[cloud-gpu-workbench] local service started and endpoint synchronized')
      return 'STARTED'
    }
  }
  options.logger?.warn?.('[cloud-gpu-workbench] service did not become ready; check Python >=3.10 and backend dependencies')
  return 'UNKNOWN'
}
