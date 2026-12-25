import { createHash, randomUUID, verify as verifySignature } from 'node:crypto'
import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'
import Ajv2020 from 'ajv/dist/2020.js'
import schema from './contract/package.schema.json' with { type: 'json' }

export interface PackageManifest {
  contract_version: string
  package_id: string
  package_type: 'plugin' | 'capability' | 'creative_asset' | 'data'
  version: string
  publisher: { id: string; display_name?: string }
  permissions: string[]
  integrity: { algorithm: 'sha256'; files: Record<string, string> }
  signature?: { algorithm: 'Ed25519'; key_id: string; value: string } | null
  payload: Record<string, unknown>
  [key: string]: unknown
}

export interface PackageEnvelope {
  manifest: PackageManifest
  files: Record<string, string>
}

export interface ImportOptions {
  root: string
  trustedPublishers: Record<string, string>
  allowUnsigned?: boolean
}

const ajv = new Ajv2020({ allErrors: true, strict: false })
const validateManifest = ajv.compile(schema)

function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']'
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b))
    return '{' + entries.map(([key, item]) => JSON.stringify(key) + ':' + canonicalJson(item)).join(',') + '}'
  }
  return JSON.stringify(value)
}

function safeRelativePath(input: string): string {
  if (!input || input.includes('\\') || isAbsolute(input)) throw new Error('Unsafe package file path')
  const normalized = input.split('/').filter(Boolean).join(sep)
  const segments = normalized.split(sep)
  if (segments.some(part => part === '.' || part === '..')) throw new Error('Unsafe package file path')
  return normalized
}

function verifyEnvelope(envelope: PackageEnvelope, options: ImportOptions): { signatureVerified: boolean } {
  if (!envelope || typeof envelope !== 'object' || !envelope.manifest || !envelope.files) throw new Error('Invalid package envelope')
  const manifest = envelope.manifest
  if (!validateManifest(manifest)) {
    const detail = ajv.errorsText(validateManifest.errors, { separator: '; ' })
    throw new Error('Package manifest schema rejected: ' + detail)
  }
  const declaredFiles = Object.keys(manifest.integrity.files).sort()
  const suppliedFiles = Object.keys(envelope.files).sort()
  if (declaredFiles.length !== suppliedFiles.length || declaredFiles.some((name, i) => name !== suppliedFiles[i])) throw new Error('Package files do not exactly match the signed integrity manifest')
  for (const [fileName, expected] of Object.entries(manifest.integrity.files)) {
    const safeName = safeRelativePath(fileName)
    const encoded = envelope.files[fileName]
    if (typeof encoded !== 'string') throw new Error('Package file missing: ' + fileName)
    const bytes = Buffer.from(encoded, 'base64')
    if (bytes.toString('base64') !== encoded.replace(/\s/g, '')) throw new Error('Invalid base64 package file: ' + fileName)
    const actual = createHash('sha256').update(bytes).digest('hex')
    if (actual !== expected) throw new Error('Package file digest mismatch: ' + fileName)
    void safeName
  }
  const signature = manifest.signature
  if (!signature) {
    if (!options.allowUnsigned) throw new Error('Publisher signature is required')
    return { signatureVerified: false }
  }
  const publicPem = options.trustedPublishers[signature.key_id]
  if (!publicPem) throw new Error('Publisher key is not trusted: ' + signature.key_id)
  const unsigned = { ...manifest }
  delete unsigned.signature
  const ok = verifySignature(null, Buffer.from(canonicalJson(unsigned)), publicPem, Buffer.from(signature.value, 'base64'))
  if (!ok) throw new Error('Publisher signature verification failed')
  return { signatureVerified: true }
}

/**
 * Verify and import a package into the local registry.
 * Executable plugin packages are quarantined as files; this function never executes them.
 * Creative asset scripts are copied as data and are never auto-run.
 */
export async function importPackage(envelope: PackageEnvelope, options: ImportOptions) {
  const verification = verifyEnvelope(envelope, options)
  const manifest = envelope.manifest
  const root = resolve(options.root)
  const target = resolve(root, manifest.package_id, manifest.version)
  if (!target.startsWith(root + sep)) throw new Error('Package target escaped registry root')
  await mkdir(root, { recursive: true })
  const staging = resolve(root, '.staging-' + randomUUID())
  await mkdir(staging, { recursive: false })
  try {
    for (const [fileName, encoded] of Object.entries(envelope.files)) {
      const safeName = safeRelativePath(fileName)
      const destination = resolve(staging, safeName)
      if (!destination.startsWith(staging + sep)) throw new Error('Package file escaped staging directory')
      await mkdir(dirname(destination), { recursive: true })
      await writeFile(destination, Buffer.from(encoded, 'base64'), { flag: 'wx' })
    }
    await writeFile(resolve(staging, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', { flag: 'wx' })
    await mkdir(dirname(target), { recursive: true })
    try {
      await readFile(resolve(target, 'manifest.json'))
      throw new Error('Package version already exists')
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    }
    await rename(staging, target)
  } catch (error) {
    await rm(staging, { recursive: true, force: true })
    throw error
  }
  return {
    package_id: manifest.package_id,
    version: manifest.version,
    package_type: manifest.package_type,
    publisher: manifest.publisher.id,
    signature_verified: verification.signatureVerified,
    activation: manifest.package_type === 'plugin' ? 'QUARANTINED_MANUAL_REVIEW' : 'IMPORTED_AS_DATA',
    path: target,
  }
}

/** Re-verify packages from the local registry before presenting them as trusted. */
export async function listPackages(options: ImportOptions) {
  const root = resolve(options.root)
  const items: Array<Record<string, unknown>> = []
  const rejected: Array<{ package_id: string; version: string; reason: string }> = []
  let packageIds: string[]
  try { packageIds = await (await import('node:fs/promises')).readdir(root) }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return { status: 'EMPTY', items, rejected }
    throw error
  }
  for (const packageId of packageIds.sort()) {
    if (!/^[a-z0-9][a-z0-9._-]{2,127}$/.test(packageId)) continue
    let versions: string[]
    try { versions = await (await import('node:fs/promises')).readdir(resolve(root, packageId)) }
    catch { continue }
    for (const version of versions.sort()) {
      if (!/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$/.test(version)) continue
      try {
        const folder = resolve(root, packageId, version)
        const manifest = JSON.parse(await readFile(resolve(folder, 'manifest.json'), 'utf8')) as PackageManifest
        const files: Record<string, string> = {}
        for (const fileName of Object.keys(manifest.integrity.files)) {
          const safeName = safeRelativePath(fileName)
          files[fileName] = (await readFile(resolve(folder, safeName))).toString('base64')
        }
        const envelope = { manifest, files }
        const verification = verifyEnvelope(envelope, options)
        items.push({
          package_id: manifest.package_id,
          version: manifest.version,
          package_type: manifest.package_type,
          publisher: manifest.publisher.id,
          signature_verified: verification.signatureVerified,
          activation: manifest.package_type === 'plugin' ? 'QUARANTINED_MANUAL_REVIEW' : 'IMPORTED_AS_DATA',
        })
      } catch (error) {
        rejected.push({ package_id: packageId, version, reason: error instanceof Error ? error.message : String(error) })
      }
    }
  }
  return { status: items.length ? 'READY' : rejected.length ? 'REJECTED' : 'EMPTY', items, rejected }
}
