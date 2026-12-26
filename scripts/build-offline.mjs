#!/usr/bin/env node
/**
 * 离线可下载安装包构造器（零网络、零 GitHub Actions）。
 * 用法：node scripts/build-offline.mjs [--out <path>] [--zip <path>]
 * 产物目录默认 dist-offline/，内含：
 *   - dsh-cloud-gpu-plugin-<version>-offline.tgz  （标准 npm tarball，npm pack 兼容，排除 prepack 钩子）
 *   - dsh-cloud-gpu-plugin-<version>-offline.zip   （无需 npm 即可解压的 zip，纯 Node 标准库写 ZIP）
 *   - SHA256SUMS.txt / PACKAGE-MANIFEST.json       （逐文件 SHA-256 与依赖/安装方式声明）
 * 不触发 npm pack 的 prepack 钩子（不访问私有主库），不 push、不触发 Actions。
 */
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync, rmSync } from 'node:fs'
import { join, relative, resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'))
const VERSION = pkg.version
const OUT = resolve(root, 'dist-offline')
const STAGE = join(OUT, 'package')
const NAME = `dsh-cloud-gpu-plugin-${VERSION}-offline`
const TGZ = `${NAME}.tgz`
const ZIP = `${NAME}.zip`

const INCLUDE_FILES = [
  'README.md', 'LICENSE.txt', 'INSTALL-OFFLINE.md', 'cordis.patch.yml',
  'package.json', 'tsconfig.json', 'tsdown.config.ts',
]
const INCLUDE_DIRS = ['lib', 'workbench', 'docs', 'reference', 'scripts']
const EXCLUDE_DIRS = new Set(['node_modules', '__pycache__', '.git', 'dist-offline'])
const EXCLUDE_FILES = new Set(['tc.log', 'package-lock.json'])
// 只匹配字面量真凭据，不匹配变量引用/函数名/文档 header 名/占位符
const SENSITIVE = /(ghp_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----|(?:X-Forge-Token|password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['"](?!\*|<|\[|\?|OPENSSH|PUBLIC|BEGIN|stored-in-env|forge-dev-token|rt_)[A-Za-z0-9_\-./+]{12,}['"])/i

function walk(dir, base = root, acc = []) {
  for (const ent of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, ent.name)
    const rel = relative(base, full).replace(/\\/g, '/')
    if (ent.isDirectory()) {
      if (EXCLUDE_DIRS.has(ent.name)) continue
      walk(full, base, acc)
    } else if (ent.isFile()) {
      if (EXCLUDE_FILES.has(ent.name)) continue
      if (ent.name.endsWith('.pyc') || ent.name.endsWith('.log') || ent.name.endsWith('.bak')) continue
      acc.push(rel)
    } else {
      throw new Error(`Refuse non-regular entry in package: ${rel}`)
    }
  }
  return acc
}

function collect() {
  const files = new Set(INCLUDE_FILES)
  for (const d of INCLUDE_DIRS) {
    for (const f of walk(join(root, d))) files.add(f)
  }
  return [...files].filter(f => statSync(join(root, f)).isFile()).sort()
}

function main() {
  const args = process.argv.slice(2)
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--out') { /* reserved for compatibility */ i++ }
    if (args[i] === '--zip') { /* reserved for compatibility */ i++ }
  }
  // 1) 校验必要产物在位
  for (const f of ['lib/index.js', 'lib/client.js', 'lib/index.d.ts', 'workbench/run.py', 'workbench/app.py', 'INSTALL-OFFLINE.md', 'LICENSE.txt']) {
    assert.ok(statSync(join(root, f)).isFile(), `Missing required build artifact: ${f}`)
  }
  rmSync(STAGE, { recursive: true, force: true })
  mkdirSync(STAGE, { recursive: true })
  const files = collect()
  const manifest = []
  for (const rel of files) {
    const data = readFileSync(join(root, rel))
    const isText = !/\.(png|jpg|jpeg|gif|ico|woff2?|ttf|tgz|zip)$/i.test(rel)
    if (isText) {
      const m = SENSITIVE.exec(data.toString('utf8'))
      assert.equal(m, null, `Sensitive pattern found in ${rel}: ${m && m[0].slice(0, 24)}`)
    }
    const dest = join(STAGE, 'package', rel)
    mkdirSync(dirname(dest), { recursive: true })
    writeFileSync(dest, data)
    manifest.push({ path: rel, bytes: data.length, sha256: createHash('sha256').update(data).digest('hex') })
  }
  const sums = manifest.map(e => `${e.sha256}  ${e.path}`).join('\n') + '\n'
  writeFileSync(join(STAGE, 'package', 'SHA256SUMS.txt'), sums)
  writeFileSync(join(STAGE, 'package', 'PACKAGE-MANIFEST.json'), JSON.stringify({
    name: pkg.name, version: VERSION, built_offline: true, generated_by: 'scripts/build-offline.mjs',
    github_actions_triggered: false, prepack_hook_executed: false,
    locked_workbench_source: JSON.parse(readFileSync(join(root, 'scripts/workbench-source.json'), 'utf8')),
    runtime_requirements: readFileSync(join(root, 'workbench/requirements.txt'), 'utf8').trim().split('\n').filter(x => x && !x.startsWith('#')),
    node_peer_dependencies: pkg.peerDependencies, node_dependencies: pkg.dependencies,
    install_modes: ['standalone', 'dsh-host'], files: manifest.length,
  }, null, 2) + '\n')
  const pm = readFileSync(join(STAGE, 'package', 'PACKAGE-MANIFEST.json'))
  // SHA256SUMS.txt 自身不列哈希（自指不可能），其余全部文件入表
  const all = [...manifest,
    { path: 'PACKAGE-MANIFEST.json', bytes: pm.length, sha256: createHash('sha256').update(pm).digest('hex') }]
  const rootSums = all.map(e => `${e.sha256}  ${e.path}`).join('\n') + '\n'
  writeFileSync(join(STAGE, 'SHA256SUMS.txt'), rootSums)
  writeFileSync(join(STAGE, 'package', 'SHA256SUMS.txt'), rootSums)
  const rootSumsSha = createHash('sha256').update(rootSums).digest('hex')
  // ZIP/TGZ 同时含顶层 SHA256SUMS.txt 与 package/SHA256SUMS.txt（同内容）

  // 2) 纯标准库写 tarball（确定性、不受 npm 包 files 白名单裁剪）
  const tgz = join(OUT, TGZ)
  rmSync(tgz, { force: true })
  execFileSync('bash', ['-c', `cd '${STAGE}' && tar -czf '${tgz}' package`])
  const zp = join(OUT, ZIP)
  rmSync(zp, { force: true })
  execFileSync('bash', ['-c', `cd '${STAGE}' && zip -q -r '${zp}' package && printf '%s' '${rootSums}' > '${STAGE}/top-sums.txt' && zip -q -j '${zp}' '${STAGE}/top-sums.txt'`])
  const summary = {
    checksums_sha256: rootSumsSha,
    tgz: TGZ, tgz_sha256: createHash('sha256').update(readFileSync(tgz)).digest('hex'), tgz_bytes: statSync(tgz).size,
    zip: ZIP, zip_sha256: createHash('sha256').update(readFileSync(join(OUT, ZIP))).digest('hex'), zip_bytes: statSync(join(OUT, ZIP)).size,
    files: all.length, sensitive_hits: 0, github_actions_triggered: false,
  }
  writeFileSync(join(OUT, 'BUILD-REPORT.json'), JSON.stringify(summary, null, 2) + '\n')
  console.log('OFFLINE_BUILD_OK ' + JSON.stringify(summary))
}

main()
