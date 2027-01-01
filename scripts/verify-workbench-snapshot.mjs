#!/usr/bin/env node
import { createHash } from 'node:crypto'
import { lstat, mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const snapshot = path.join(root, 'workbench')
const manifestPath = path.join(snapshot, '.source-manifest.json')
const writeMode = process.argv.includes('--write')
const force = process.argv.includes('--force')
const digest = bytes => createHash('sha256').update(bytes).digest('hex')

async function walk(dir, prefix = '') {
  const rows = []
  for (const entry of (await readdir(dir, { withFileTypes: true })).sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : 0)) {
    const relative = prefix ? prefix + '/' + entry.name : entry.name
    if (relative === '.source-manifest.json') continue
    const full = path.join(dir, entry.name)
    const info = await lstat(full)
    if (info.isSymbolicLink()) throw Object.assign(new Error('SNAPSHOT_UNSAFE_ENTRY: symbolic link: ' + relative), { code: 'SNAPSHOT_UNSAFE_ENTRY' })
    if (info.isDirectory()) rows.push(...await walk(full, relative))
    else if (info.isFile()) rows.push(relative)
    else throw Object.assign(new Error('SNAPSHOT_UNSAFE_ENTRY: unsupported entry: ' + relative), { code: 'SNAPSHOT_UNSAFE_ENTRY' })
  }
  return rows
}
function fail(code, message, remediation) {
  process.stderr.write(JSON.stringify({ ok: false, code, message, remediation }) + '\n')
  process.exitCode = 1
}
try {
  const files = await walk(snapshot)
  if (!files.length) throw Object.assign(new Error('SNAPSHOT_EMPTY: no snapshot files'), { code: 'SNAPSHOT_EMPTY' })
  const hashes = {}
  for (const relative of files.sort()) hashes[relative] = digest(await readFile(path.join(snapshot, ...relative.split('/'))))
  const expected = { schema_version: 1, algorithm: 'sha256', files: hashes }
  if (writeMode) {
    try {
      await lstat(manifestPath)
      if (!force) throw Object.assign(new Error('SNAPSHOT_MANIFEST_EXISTS: refusing to overwrite'), { code: 'SNAPSHOT_MANIFEST_EXISTS' })
    } catch (error) {
      if (error.code !== 'ENOENT') throw error
    }
    await mkdir(snapshot, { recursive: true })
    await writeFile(manifestPath, JSON.stringify(expected, null, 2) + '\n', { flag: force ? 'w' : 'wx' })
    process.stdout.write(JSON.stringify({ ok: true, code: 'SNAPSHOT_MANIFEST_CREATED', file_count: files.length, remediation: 'Review the snapshot before committing the manifest.' }) + '\n')
  } else {
    let manifest
    try { manifest = JSON.parse(await readFile(manifestPath, 'utf8')) }
    catch (error) {
      if (error.code === 'ENOENT') throw Object.assign(new Error('SNAPSHOT_MANIFEST_MISSING: no committed SHA-256 manifest'), { code: 'SNAPSHOT_MANIFEST_MISSING' })
      throw Object.assign(new Error('SNAPSHOT_MANIFEST_INVALID: invalid JSON'), { code: 'SNAPSHOT_MANIFEST_INVALID' })
    }
    if (manifest?.schema_version !== 1 || manifest?.algorithm !== 'sha256' || !manifest.files || typeof manifest.files !== 'object' || Array.isArray(manifest.files))
      throw Object.assign(new Error('SNAPSHOT_MANIFEST_INVALID: unsupported schema'), { code: 'SNAPSHOT_MANIFEST_INVALID' })
    const declared = Object.keys(manifest.files).sort(), actual = Object.keys(hashes).sort()
    if (declared.length !== actual.length || declared.some((name, i) => name !== actual[i]))
      throw Object.assign(new Error('SNAPSHOT_FILE_SET_MISMATCH: files differ from manifest'), { code: 'SNAPSHOT_FILE_SET_MISMATCH' })
    const changed = actual.filter(name => manifest.files[name] !== hashes[name])
    if (changed.length) throw Object.assign(new Error('SNAPSHOT_SHA256_MISMATCH: ' + changed.join(', ')), { code: 'SNAPSHOT_SHA256_MISMATCH' })
    process.stdout.write(JSON.stringify({ ok: true, code: 'SNAPSHOT_VERIFIED', file_count: actual.length, algorithm: 'sha256' }) + '\n')
  }
} catch (error) {
  const code = error.code || 'SNAPSHOT_VERIFY_FAILED'
  const hints = {
    SNAPSHOT_MANIFEST_MISSING: 'Review the committed snapshot, run npm run snapshot:manifest, then commit workbench/.source-manifest.json.',
    SNAPSHOT_MANIFEST_INVALID: 'Restore a valid schema_version=1 SHA-256 manifest or regenerate it after review.',
    SNAPSHOT_FILE_SET_MISMATCH: 'Review added or removed files, then regenerate and commit the manifest.',
    SNAPSHOT_SHA256_MISMATCH: 'Restore the expected file or deliberately review and regenerate the manifest.',
    SNAPSHOT_UNSAFE_ENTRY: 'Remove symbolic links and unsupported filesystem entries.',
    SNAPSHOT_MANIFEST_EXISTS: 'Use --force only for a deliberate, reviewed baseline reset.',
    SNAPSHOT_EMPTY: 'Restore the approved Workbench snapshot before building.'
  }
  fail(code, error.message, hints[code] || 'Inspect the snapshot and retry.')
}
