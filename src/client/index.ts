import { createElement, type CSSProperties } from 'react'
import type { ClientContext } from '@deepseek-ai/dsh-client-runtime/client'
import type {} from '@deepseek-ai/dsh-client-ui-settings/client'
import type {} from '@deepseek-ai/dsh-client-ui-slots'

export const name = 'dsh-cloud-gpu-workbench-client'
export const inject = ['slots']

const WORKBENCH_URL = 'http://127.0.0.1:8199'

const frameStyle: CSSProperties = {
  display: 'block',
  width: '100%',
  height: 'calc(100vh - 112px)',
  minHeight: '620px',
  border: 0,
  borderRadius: '12px',
  background: 'var(--dsw-alias-bg-base, #10151d)',
}

function WorkbenchPage() {
  return createElement('iframe', {
    title: '云 GPU 工作台',
    src: WORKBENCH_URL,
    style: frameStyle,
    referrerPolicy: 'no-referrer',
    sandbox: 'allow-scripts allow-same-origin allow-forms allow-downloads allow-popups',
  })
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
