import { createHash, generateKeyPairSync, sign } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { importPackage, listPackages } from '../lib/index.js'

const ITERATIONS = Number(process.env.CGW_BENCH_ITERATIONS || 7)
const SIZES = (process.env.CGW_BENCH_SIZES || '1,10,50').split(',').map(Number)
const { publicKey, privateKey } = generateKeyPairSync('ed25519')
const publicPem = publicKey.export({ type: 'spki', format: 'pem' }).toString()

function canonicalJson(value) {
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']'
  if (value && typeof value === 'object') {
    const entries = Object.entries(value).sort(([a], [b]) => a.localeCompare(b))
    return '{' + entries.map(([key, item]) => JSON.stringify(key) + ':' + canonicalJson(item)).join(',') + '}'
  }
  return JSON.stringify(value)
}

function makeEnvelope(index) {
  const bytes = Buffer.from(`benchmark-package-payload-${index}`)
  const manifest = {
    contract_version: '0.1',
    package_id: `bench.package.${String(index).padStart(4, '0')}`,
    package_type: 'capability',
    version: '1.0.0',
    compatibility: { contract_api: '1' },
    publisher: { id: 'benchmark-publisher' },
    permissions: [],
    integrity: { algorithm: 'sha256', files: { 'payload/data.bin': createHash('sha256').update(bytes).digest('hex') } },
    payload: { capabilities: [{ id: `bench.capability.${index}`, title: 'Benchmark capability' }] },
  }
  manifest.signature = {
    algorithm: 'Ed25519',
    key_id: 'benchmark-key',
    value: sign(null, Buffer.from(canonicalJson(manifest)), privateKey).toString('base64'),
  }
  return { manifest, files: { 'payload/data.bin': bytes.toString('base64') } }
}

function percentile(values, fraction) {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * fraction) - 1)]
}

async function measure(fn) {
  const samples = []
  for (let i = 0; i < ITERATIONS; i += 1) {
    const start = performance.now()
    await fn()
    samples.push(performance.now() - start)
  }
  return {
    iterations: ITERATIONS,
    p50_ms: Number(percentile(samples, 0.50).toFixed(3)),
    p95_ms: Number(percentile(samples, 0.95).toFixed(3)),
    min_ms: Number(Math.min(...samples).toFixed(3)),
    max_ms: Number(Math.max(...samples).toFixed(3)),
  }
}

const root = await mkdtemp(join(tmpdir(), 'cgw-package-benchmark-'))
try {
  const options = { root, trustedPublishers: { 'benchmark-key': publicPem } }
  const importResults = []
  for (const size of SIZES) {
    if (!Number.isInteger(size) || size < 1 || size > 1000) throw new Error('Benchmark sizes must be integers in 1..1000')
    const envelopes = Array.from({ length: size }, (_, index) => makeEnvelope(size * 1000 + index))
    const importStart = performance.now()
    for (const envelope of envelopes) await importPackage(envelope, options)
    const importTotalMs = performance.now() - importStart
    const listing = await measure(() => listPackages(options))
    importResults.push({
      package_count: size,
      import_total_ms: Number(importTotalMs.toFixed(3)),
      import_packages_per_second: Number((size / (importTotalMs / 1000)).toFixed(2)),
      registry_list: listing,
    })
  }
  console.log(JSON.stringify({
    benchmark: 'package-registry-v1',
    timestamp: new Date().toISOString(),
    runtime: process.version,
    platform: process.platform,
    arch: process.arch,
    iterations: ITERATIONS,
    sizes: SIZES,
    results: importResults,
    note: 'Microbenchmark only; not an end-to-end Workbench performance claim. Compare runs on the same host and conditions.',
  }, null, 2))
} finally {
  await rm(root, { recursive: true, force: true })
}
