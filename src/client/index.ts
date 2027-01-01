import { createElement, useEffect, useState, type CSSProperties } from 'react'
import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import type {} from '@deepseek-ai/dsh-client-ui-slots'

export const name = 'dsh-cloud-gpu-workbench-client'
export const inject = ['slots']

// This is the product's documented loopback endpoint. The Host runtime starts
// the service; the browser half waits for its health check before mounting UI.
const WORKBENCH_URL = 'http://127.0.0.1:8199'

async function findWorkbenchEndpoint(): Promise<string | undefined> {
  const probe = async (url: string, signal?: AbortSignal): Promise<string> => {
    const response = await fetch(url + '/api/health', {
      method: 'GET', cache: 'no-store', credentials: 'omit',
      headers: { accept: 'application/json' }, signal,
    })
    const body = await response.json() as { ok?: boolean }
    if (!response.ok || body?.ok !== true) throw new Error('Workbench health check failed')
    return url
  }
  const directController = new AbortController()
  const directTimeout = window.setTimeout(() => directController.abort(), 700)
  try { return await probe(WORKBENCH_URL, directController.signal) }
  catch { /* the configured port may be occupied or unresponsive */ }
  finally { window.clearTimeout(directTimeout) }

  // The Host may negotiate the next free port (8199..8299). The Agent knows
  // the resolved port, but the browser client runs separately, so discover it
  // through the loopback health endpoint before mounting the iframe.
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 1800)
  try {
    return await Promise.any(Array.from({ length: 100 }, (_, index) => {
      const url = 'http://127.0.0.1:' + (8200 + index)
      return probe(url, controller.signal)
    }))
  } catch {
    return undefined
  } finally {
    window.clearTimeout(timeout)
    controller.abort()
  }
}

const shellStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
  width: '100%',
  minHeight: '70vh',
  color: 'var(--dsw-alias-label-primary, inherit)',
}
const toolbarStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  flexWrap: 'wrap',
  gap: '10px',
}
const buttonStyle: CSSProperties = {
  border: '1px solid var(--dsw-alias-border, #526071)',
  borderRadius: '8px',
  padding: '8px 14px',
  cursor: 'pointer',
  color: 'inherit',
  background: 'var(--dsw-alias-bg-surface, transparent)',
  textDecoration: 'none',
  font: 'inherit',
}
const frameStyle: CSSProperties = {
  display: 'block',
  width: '100%',
  height: 'calc(100vh - 190px)',
  minHeight: '620px',
  border: '1px solid var(--dsw-alias-border, #526071)',
  borderRadius: '12px',
  background: 'var(--dsw-alias-bg-base, #10151d)',
}
const noticeStyle: CSSProperties = {
  border: '1px solid var(--dsw-alias-border, #526071)',
  borderRadius: '12px',
  padding: '20px',
  lineHeight: 1.7,
}

type ServiceState = 'checking' | 'starting' | 'ready' | 'unavailable'

function WorkbenchPage() {
  const [service, setService] = useState<ServiceState>('checking')
  const [retry, setRetry] = useState(0)
  const [frameVersion, setFrameVersion] = useState(0)
  const [workbenchUrl, setWorkbenchUrl] = useState(WORKBENCH_URL)

  useEffect(() => {
    let active = true
    let timer: number | undefined
    let attempts = 0
    const probe = async (): Promise<void> => {
      try {
        const endpoint = await findWorkbenchEndpoint()
        if (!endpoint) throw new Error('Workbench health check failed')
        if (active) {
          setWorkbenchUrl(endpoint)
          setService('ready')
        }
      } catch {
        if (!active) return
        setService('starting')
        if (attempts >= 20) {
          setService('unavailable')
          return
        }
        attempts += 1
        timer = window.setTimeout(() => { void probe() }, 1500)
      }
    }
    setService('checking')
    void probe()
    return () => {
      active = false
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [retry])

  const retryService = () => {
    setService('checking')
    setRetry(value => value + 1)
  }
  const refreshFrame = () => setFrameVersion(value => value + 1)

  return createElement('section', { style: shellStyle },
    createElement('header', { style: toolbarStyle },
      createElement('div', null,
        createElement('strong', null, '云 GPU 工作台'),
        createElement('div', { role: 'status', 'aria-live': 'polite' },
          service === 'ready' ? '本地服务已连接' :
            service === 'unavailable' ? '暂时无法连接本地服务' :
              service === 'starting' ? '正在等待本地工作台启动…' : '正在检查本地工作台…'
        )
      ),
      createElement('nav', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
        createElement('button', { type: 'button', style: buttonStyle, onClick: retryService }, '重新连接'),
        createElement('button', { type: 'button', style: buttonStyle, onClick: refreshFrame, disabled: service !== 'ready' }, '刷新界面'),
        createElement('a', {
          href: workbenchUrl + '/',
          target: '_blank',
          rel: 'noopener noreferrer',
          style: buttonStyle,
        }, '在浏览器中打开')
      )
    ),
    service === 'ready'
      ? createElement('iframe', {
          key: frameVersion,
          title: '云 GPU 工作台 WebUI',
          src: workbenchUrl + '/',
          style: frameStyle,
          referrerPolicy: 'no-referrer',
          sandbox: 'allow-scripts allow-same-origin allow-forms allow-downloads allow-popups',
        })
      : createElement('div', { style: noticeStyle },
          createElement('h3', null, service === 'unavailable' ? '工作台服务尚未就绪' : '正在准备工作台'),
          createElement('p', null,
            service === 'unavailable'
              ? 'DSH 插件已提供工作台入口，但本机服务没有通过健康检查。请确认 Python 3.10+ 和 workbench/requirements.txt 运行依赖已安装，然后点击“重新连接”。'
              : '首次启动可能需要一些时间。页面会自动重试，不需要反复重启 DSH。'
          ),
          createElement('p', null, '本地地址：', createElement('code', null, workbenchUrl)),
          createElement('p', null,
            '也可以尝试：',
            createElement('a', { href: workbenchUrl + '/', target: '_blank', rel: 'noopener noreferrer' }, '直接在浏览器打开工作台')
          )
        )
  )
}

export function apply(ctx: ClientContext): void {
  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section',
    id: 'cloud-gpu-workbench',
    order: 20,
    label: () => '云 GPU 工作台',
    inject: () => ({}),
  }, WorkbenchPage))
}
