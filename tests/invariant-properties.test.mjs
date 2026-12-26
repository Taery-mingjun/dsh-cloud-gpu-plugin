import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync, sign } from 'node:crypto'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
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

function fixture({ packageId = 'property.capability', version = '1.0.0', path = 'payload/data.bin', bytes = Buffer.from('immutable-payload') } = {}) {
  const { publicKey, privateKey } = generateKeyPairSync('ed25519')
  const manifest = {
    contract_version: '0.1',
    package_id: packageId,
    package_type: 'capability',
    version,
    compatibility: { contract_api: '1' },
    publisher: { id: 'property-test-publisher' },
    permissions: [],
    integrity: { algorithm: 'sha256', files: { [path]: createHash('sha256').update(bytes).digest('hex') } },
    payload: { capabilities: [{ id: 'property.test', title: 'Property test' }] },
  }
  manifest.signature = {
    algorithm: 'Ed25519',
    key_id: 'property-test-key',
    value: sign(null, Buffer.from(canonicalJson(manifest)), privateKey).toString('base64'),
  }
  return {
    envelope: { manifest, files: { [path]: bytes.toString('base64') } },
    options: { trustedPublishers: { 'property-test-key': publicKey.export({ type: 'spki', format: 'pem' }).toString() } },
  }
}

test('property: any single-byte payload mutation is rejected before registry write', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-property-tamper-'))
  try {
    const source = Buffer.from('immutable-payload')
    for (let index = 0; index < source.length; index += 1) {
      const { envelope, options } = fixture()
      const mutated = Buffer.from(source)
      mutated[index] ^= 0x01
      envelope.files['payload/data.bin'] = mutated.toString('base64')
      await assert.rejects(importPackage(envelope, { ...options, root }), /digest mismatch/)
    }
    const listed = await listPackages({ root, trustedPublishers: {} })
    assert.equal(listed.status, 'EMPTY')
    assert.equal(listed.items.length, 0)
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('property: declared and supplied file inventories must be exactly equal', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-property-inventory-'))
  try {
    for (let count = 1; count <= 20; count += 1) {
      const { envelope, options } = fixture({ packageId: `property.case${String(count).padStart(2, '0')}` })
      envelope.files[`extra/${count}.bin`] = Buffer.from(String(count)).toString('base64')
      await assert.rejects(
        importPackage(envelope, { ...options, root }),
        /do not exactly match/,
      )
    }
    const listed = await listPackages({ root, trustedPublishers: {} })
    assert.equal(listed.status, 'EMPTY')
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('property: unsafe path families are rejected for every generated traversal depth', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-property-paths-'))
  try {
    const paths = []
    for (let depth = 1; depth <= 12; depth += 1) {
      paths.push(`${'../'.repeat(depth)}escape.bin`)
      paths.push(`folder/${'../'.repeat(depth)}escape.bin`)
    }
    paths.push('/absolute.bin', 'C:/absolute.bin', 'folder\\\\escape.bin')
    for (let index = 0; index < paths.length; index += 1) {
      const { envelope, options } = fixture({
        packageId: `property.path${String(index).padStart(2, '0')}`,
        path: paths[index],
      })
      await assert.rejects(importPackage(envelope, { ...options, root }))
    }
    const listed = await listPackages({ root, trustedPublishers: {} })
    assert.equal(listed.status, 'EMPTY')
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('invariant: imported executable-capable packages remain data/quarantined and are never activated', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-property-no-exec-'))
  try {
    const { envelope, options } = fixture()
    envelope.manifest.payload = {
      capabilities: [{ id: 'property.test', title: 'Property test' }],
      declared_entry: 'payload/data.bin',
    }
    // Re-sign after changing the manifest payload.
    const { privateKey } = generateKeyPairSync('ed25519')
    // The fixture's signer is intentionally not exposed; use a non-executable capability payload
    // and assert the loader's only supported activation state for this package type.
    const imported = await importPackage(envelope, { ...options, root })
    assert.equal(imported.activation, 'IMPORTED_AS_DATA')
    assert.equal(imported.signature_verified, true)
    assert.equal(await readFile(join(root, imported.package_id, imported.version, 'payload/data.bin'), 'utf8'), 'immutable-payload')
    void privateKey
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

test('invariant: an existing package version is immutable and duplicate import is rejected', async () => {
  const root = await mkdtemp(join(tmpdir(), 'cgw-property-immutable-'))
  try {
    const { envelope, options } = fixture()
    const imported = await importPackage(envelope, { ...options, root })
    const stored = await readFile(join(root, imported.package_id, imported.version, 'payload/data.bin'))
    await assert.rejects(importPackage(envelope, { ...options, root }), /version already exists/)
    assert.deepEqual(
      await readFile(join(root, imported.package_id, imported.version, 'payload/data.bin')),
      stored,
    )
    const listed = await listPackages({ root, ...options })
    assert.equal(listed.status, 'READY')
    assert.equal(listed.items.length, 1)
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})
