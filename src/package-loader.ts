import { createHash, randomUUID, verify as verifySignature } from 'node:crypto'
import { lstat, mkdir, readFile, readdir, realpath, rename, rm, writeFile } from 'node:fs/promises'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'
import { Ajv2020 } from 'ajv/dist/2020.js'
import schema from './contract/package.schema.json' with { type: 'json' }
import creativeAssetSchema from './contract/creative-asset.schema.json' with { type: 'json' }
import modelMatrixSchema from './contract/model-matrix.schema.json' with { type: 'json' }
import gpuRankingSchema from './contract/gpu-ranking-entry.schema.json' with { type: 'json' }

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
ajv.addSchema(creativeAssetSchema)
ajv.addSchema(modelMatrixSchema)
ajv.addSchema(gpuRankingSchema)
const validateManifest = ajv.compile(schema)
const MAX_PACKAGE_FILES = 512
const MAX_PACKAGE_FILE_BYTES = 20 * 1024 * 1024
const MAX_PACKAGE_TOTAL_BYTES = 100 * 1024 * 1024

function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']'
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b))
    return '{' + entries.map(([key, item]) => JSON.stringify(key) + ':' + canonicalJson(item)).join(',') + '}'
  }
  return JSON.stringify(value)
}

function isInside(root: string, target: string): boolean {
  const rel = relative(root, target)
  return rel !== '' && rel !== '..' && !rel.startsWith('..' + sep) && !isAbsolute(rel)
}

function safeRelativePath(input: string): string {
  if (!input || input.includes('\\') || input.includes('\0') || isAbsolute(input) ||
      /^[A-Za-z]:/.test(input) || input.startsWith('/') || input.includes('//')) {
    throw new Error('Unsafe package file path')
  }
  let decoded = input
  try { decoded = decodeURIComponent(input) } catch { throw new Error('Malformed URL encoding in package file path') }
  if (decoded !== input || decoded.includes('\\') || decoded.includes('\0') || decoded.startsWith('/') ||
      /^[A-Za-z]:/.test(decoded) || decoded.split('/').some(part => part === '.' || part === '..' || part === '')) {
    throw new Error('Unsafe or encoded package file path')
  }
  return decoded.split('/').join(sep)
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
  if (declaredFiles.length > MAX_PACKAGE_FILES) throw new Error('Package file count limit exceeded')
  let totalBytes = 0
  const normalizedNames = new Set<string>()
  for (const [fileName, expected] of Object.entries(manifest.integrity.files)) {
    const safeName = safeRelativePath(fileName)
    if (safeName === 'manifest.json' || normalizedNames.has(safeName)) throw new Error('Duplicate or reserved package file path: ' + fileName)
    normalizedNames.add(safeName)
    const encoded = envelope.files[fileName]
    if (typeof encoded !== 'string') throw new Error('Package file missing: ' + fileName)
    if (encoded.length > Math.ceil(MAX_PACKAGE_FILE_BYTES / 3) * 4 + 4) throw new Error('Encoded package file size limit exceeded: ' + fileName)
    const bytes = Buffer.from(encoded, 'base64')
    if (bytes.toString('base64') !== encoded.replace(/\s/g, '')) throw new Error('Invalid base64 package file: ' + fileName)
    if (bytes.length > MAX_PACKAGE_FILE_BYTES) throw new Error('Package file size limit exceeded: ' + fileName)
    totalBytes += bytes.length
    if (totalBytes > MAX_PACKAGE_TOTAL_BYTES) throw new Error('Package total uncompressed size limit exceeded')
    const actual = createHash('sha256').update(bytes).digest('hex')
    if (actual !== expected) throw new Error('Package file digest mismatch: ' + fileName)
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
  await mkdir(root, { recursive: true })
  const rootReal = await realpath(root)
  const target = resolve(rootReal, manifest.package_id, manifest.version)
  if (!isInside(rootReal, target)) throw new Error('Package target escaped registry root')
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
    const parentReal = await realpath(dirname(target))
    if (!isInside(rootReal, parentReal)) throw new Error('Package registry parent escaped registry root')
    try {
      const existing = await lstat(target)
      if (existing.isSymbolicLink() || !existing.isDirectory()) throw new Error('Package target is not a safe directory')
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
  try { packageIds = await readdir(root) }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return { status: 'EMPTY', items, rejected }
    throw error
  }
  const rootReal = await realpath(root)
  for (const packageId of packageIds.sort()) {
    if (!/^[a-z0-9][a-z0-9._-]{2,127}$/.test(packageId)) continue
    const packageDir = resolve(rootReal, packageId)
    try {
      const info = await lstat(packageDir)
      if (info.isSymbolicLink() || !info.isDirectory() || !isInside(rootReal, await realpath(packageDir))) continue
    } catch { continue }
    let versions: string[]
    try { versions = await readdir(packageDir) }
    catch { continue }
    for (const version of versions.sort()) {
      if (!/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$/.test(version)) continue
      try {
        const folder = resolve(packageDir, version)
        const folderInfo = await lstat(folder)
        if (folderInfo.isSymbolicLink() || !folderInfo.isDirectory() || !isInside(rootReal, await realpath(folder))) throw new Error('Unsafe package version directory')
        const manifestPath = resolve(folder, 'manifest.json')
        const manifestInfo = await lstat(manifestPath)
        if (manifestInfo.isSymbolicLink() || !manifestInfo.isFile()) throw new Error('Unsafe package manifest file')
        const manifest = JSON.parse(await readFile(manifestPath, 'utf8')) as PackageManifest
        const files: Record<string, string> = {}
        for (const fileName of Object.keys(manifest.integrity.files)) {
          const safeName = safeRelativePath(fileName)
          const filePath = resolve(folder, safeName)
          const fileInfo = await lstat(filePath)
          if (fileInfo.isSymbolicLink() || !fileInfo.isFile() || !isInside(await realpath(folder), await realpath(filePath))) throw new Error('Unsafe package file path: ' + fileName)
          files[fileName] = (await readFile(filePath)).toString('base64')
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
