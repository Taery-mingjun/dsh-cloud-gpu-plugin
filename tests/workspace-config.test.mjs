import test from 'node:test'
import assert from 'node:assert/strict'
import { validateActionBinding, validateWorkspaceConfig } from '../lib/index.js'

test('accepts a versioned declarative workspace profile', () => {
  const result = validateWorkspaceConfig({
    schema_version: '1.0',
    profile_id: 'creator.default',
    version: '1.0.0',
    components: [{ id: 'gallery', visible: true, order: 10 }],
    navigation: [{ id: 'gallery', label: '作品', visible: true, order: 10 }],
    grid: { desktop_slots: 12, mobile_slots: 9, page_size: 12, density: 'comfortable' },
    action_bindings: [{
      binding_id: 'gallery.approve.button',
      action_id: 'gallery.approve',
      label: '合格',
      placement: 'lightbox.primary',
      enabled: true,
      confirmation: 'human_review',
      permission_scope: ['gallery.review'],
    }],
  })
  assert.equal(result.valid, true)
})

test('rejects executable or malformed workspace bindings', () => {
  const result = validateActionBinding({
    binding_id: 'bad.binding',
    action_id: '../execute',
    label: '执行',
    placement: 'toolbar',
    enabled: true,
    script: 'arbitrary code is forbidden',
  })
  assert.equal(result.valid, false)
})
