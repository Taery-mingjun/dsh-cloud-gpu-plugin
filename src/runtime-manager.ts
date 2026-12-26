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
}

const runtimeRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../workbench')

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
  if (await isPortOccupied(options.workbenchUrl)) {
    options.logger?.warn?.('[cloud-gpu-workbench] configured port is occupied by a service that did not identify as Workbench; refusing to auto-shift the port')
    return 'UNKNOWN'
  }
  const executable = options.pythonExecutable?.trim()
    || process.env.CGW_PYTHON
    || (process.platform === 'win32' ? 'python' : 'python3')
  try {
    const child = spawn(executable, [entry, '--daemon'], {
      cwd: runtimeRoot,
      detached: true,
      stdio: 'ignore',
      windowsHide: true,
      env: {
        ...process.env,
        FORGE_USER_DIR: process.env.FORGE_USER_DIR?.trim() || resolveUserDataRoot(),
        FORGE_DATA_DIR: process.env.FORGE_DATA_DIR?.trim() ? resolve(process.env.FORGE_DATA_DIR) : join(resolveUserDataRoot(), 'data'),
      },
    })
    child.once('error', error => options.logger?.warn?.('[cloud-gpu-workbench] Python runtime start failed: ' + error.message))
    child.unref()
  } catch (error) {
    options.logger?.warn?.('[cloud-gpu-workbench] Python runtime start failed: ' + String(error))
    return 'UNKNOWN'
  }
  for (let attempt = 0; attempt < 16; attempt++) {
    await new Promise(resolveDelay => setTimeout(resolveDelay, 500))
    if (await isWorkbenchReady(options.workbenchUrl)) {
      options.logger?.info?.('[cloud-gpu-workbench] local service started')
      return 'STARTED'
    }
  }
  options.logger?.warn?.('[cloud-gpu-workbench] service did not become ready; check Python >=3.10 and backend dependencies')
  return 'UNKNOWN'
}
