import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync, sign } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { importPackage, listPackages } from '../lib/index.js'

function canonicalJson(value) {
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']'
  if (value && typeof value === 'object') {
    const entries = Object.entries(value).sort(([a], [b]) => a.localeCompare(b))
    return '{' + entries.map(([key, item]) => JSON.stringify(key) + ':' + canonicalJson(item)).join(',') + '}'
  }
  return JSON.stringify(value)
}

function signedEnvelope(packageType = 'capability', payload = { capabilities: [{ id: 'test.skill', title: 'Test skill' }] }) {
  const { publicKey, privateKey } = generateKeyPairSync('ed25519')
  const bytes = Buffer.from('sanitized capability payload')
  const manifest = {
    contract_version: '0.1',
    package_id: 'test.capability',
    package_type: packageType,
    version: '1.0.0',
    compatibility: { contract_api: '1' },
    publisher: { id: 'test-publisher' },
    permissions: [],
    integrity: { algorithm: 'sha256', files: { 'payload/content.txt': createHash('sha256').update(bytes).digest('hex') } },
    payload,
  }
  manifest.signature = {
    algorithm: 'Ed25519',
    key_id: 'test-key',
    value: sign(null, Buffer.from(canonicalJson(manifest)), privateKey).toString('base64'),
  }
  return {
    envelope: { manifest, files: { 'payload/content.txt': bytes.toString('base64') } },
    publicPem: publicKey.export({ type: 'spki', format: 'pem' }).toString(),
  }
}

test('imports signed packages and re-verifies local registry entries', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-package-test-'))
  try {
    const { envelope, publicPem } = signedEnvelope()
    const options = { root, trustedPublishers: { 'test-key': publicPem } }
    const imported = await importPackage(envelope, options)
    assert.equal(imported.package_id, 'test.capability')
    assert.equal(imported.signature_verified, true)
    assert.equal(imported.activation, 'IMPORTED_AS_DATA')
    const listed = await listPackages(options)
    assert.equal(listed.status, 'READY')
    assert.equal(listed.items.length, 1)
    assert.equal(listed.items[0].signature_verified, true)
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('rejects tampered files before import', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-package-tamper-'))
  try {
    const { envelope, publicPem } = signedEnvelope()
    envelope.files['payload/content.txt'] = Buffer.from('tampered').toString('base64')
    await assert.rejects(
      importPackage(envelope, { root, trustedPublishers: { 'test-key': publicPem } }),
      /digest mismatch/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('rejects unsigned packages by default', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-package-unsigned-'))
  try {
    const { envelope } = signedEnvelope()
    envelope.manifest.signature = null
    await assert.rejects(
      importPackage(envelope, { root, trustedPublishers: {} }),
      /signature is required/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('validates creative asset records against the shared asset schema', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-creative-asset-'))
  try {
    const { envelope, publicPem } = signedEnvelope('creative_asset', {
      assets: [{
        asset_id: 'work.image.001',
        kind: 'image',
        uri: 'package://payload/content.txt',
        version: '1.0.0',
        visibility: 'private',
        provenance: { source_type: 'generated', evidence_status: 'UNKNOWN' },
        relations: [{ relation_type: 'produced_by_workflow', asset_id: 'workflow.example', version: '1.0.0' }],
        reproduction_status: 'PARTIAL',
        reproduction_gaps: ['prompt asset not linked'],
      }],
    })
    const imported = await importPackage(envelope, { root, trustedPublishers: { 'test-key': publicPem } })
    assert.equal(imported.package_type, 'creative_asset')
    assert.equal(imported.signature_verified, true)
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('rejects creative assets missing stable identity fields', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-creative-asset-invalid-'))
  try {
    const { envelope, publicPem } = signedEnvelope('creative_asset', {
      assets: [{ asset_id: 'broken.asset', uri: 'package://payload/content.txt' }],
    })
    await assert.rejects(
      importPackage(envelope, { root, trustedPublishers: { 'test-key': publicPem } }),
      /schema rejected/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('imports Q1-Q5 GPU model matrix as a data package', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-matrix-package-'))
  try {
    const { envelope, publicPem } = signedEnvelope('data', {
      schema_version: '2.0',
      matrix_id: 'public.matrix.v2',
      entries: [],
    })
    const imported = await importPackage(envelope, { root, trustedPublishers: { 'test-key': publicPem } })
    assert.equal(imported.package_type, 'data')
    assert.equal(imported.signature_verified, true)
    assert.equal(imported.activation, 'IMPORTED_AS_DATA')
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('rejects binary ZIP input because the public loader accepts JSON envelopes only', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-package-zip-boundary-'))
  try {
    await assert.rejects(
      importPackage(Buffer.from([0x50, 0x4b, 0x03, 0x04]), { root, trustedPublishers: {} }),
      /Invalid package envelope/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('rejects traversal paths before package extraction', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-package-traversal-'))
  try {
    const { envelope, publicPem } = signedEnvelope()
    envelope.manifest.integrity.files['../outside.txt'] = '0'.repeat(64)
    envelope.files['../outside.txt'] = ''
    await assert.rejects(
      importPackage(envelope, { root, trustedPublishers: { 'test-key': publicPem } }),
      /Unsafe package file path/,
    )
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})
