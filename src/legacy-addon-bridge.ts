import { createHash, sign } from 'node:crypto'
import { importPackage, type ImportOptions } from './package-loader.js'

export interface LegacyAddonInput { manifest: Record<string, any>; pipeline: Record<string, any>; files: Record<string, string> }
export interface LegacyBridgeOptions { publisherId: string; displayName?: string; keyId: string; signingPrivateKeyPem: string; workbenchRange?: string }
const runtimeStageIds: Record<string,string> = { S01:'1_classify', S02:'2_shot', S03:'3_prompt', S04:'4_semantics', S05:'5_recipe', S06:'6_generate', S07:'7_precheck', S08:'8_onfail', S09:'9_postprocess', S10:'10_closeout' }
const sha256 = (value: Buffer | string) => createHash('sha256').update(value).digest('hex')
const canonical = (value: unknown): string => Array.isArray(value) ? '[' + value.map(canonical).join(',') + ']' : value && typeof value === 'object' ? '{' + Object.entries(value as Record<string, unknown>).sort(([a],[b]) => a.localeCompare(b)).map(([k,v]) => JSON.stringify(k) + ':' + canonical(v)).join(',') + '}' : JSON.stringify(value)
const safePath = (value: string) => { if (!value || value.startsWith('/') || value.includes('\\') || value.split('/').some(p => !p || p === '.' || p === '..')) throw new Error('Unsafe legacy package path: ' + value); return value }

/** Convert a legacy manifest/pipeline bundle to a signed unified capability envelope. Files remain data; declared operations never execute. */
export function convertLegacyAddonToEnvelope(input: LegacyAddonInput, options: LegacyBridgeOptions): import('./package-loader.js').PackageEnvelope {
  const { manifest, pipeline, files } = input as LegacyAddonInput
  if (!manifest || typeof manifest !== 'object' || !Array.isArray(manifest.files) || !pipeline || !Array.isArray(pipeline.stages) || !files || typeof files !== 'object') throw new Error('Invalid legacy addon bundle')
  if (!/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$/.test(String(manifest.version ?? ''))) throw new Error('Invalid legacy addon version')
  if (!options.publisherId || !options.keyId || !options.signingPrivateKeyPem) throw new Error('Publisher signing identity is required')
  const declared = new Map<string,string>()
  for (const item of manifest.files) {
    if (!item || typeof item.path !== 'string' || typeof item.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(item.sha256)) throw new Error('Invalid legacy file manifest entry')
    const path = safePath(item.path)
    if (declared.has(path)) throw new Error('Duplicate legacy file path: ' + path)
    declared.set(path, item.sha256)
  }
  const expected = [...declared.keys()].sort(), supplied = Object.keys(files).sort()
  if (supplied.length !== expected.length || supplied.some((path,i) => path !== expected[i])) throw new Error('Legacy files do not exactly match manifest.files')
  const normalizedFiles: Record<string,string> = {}, integrityFiles: Record<string,string> = {}
  for (const path of expected) {
    const encoded = files[path]
    if (typeof encoded !== 'string') throw new Error('Missing legacy file: ' + path)
    const bytes = Buffer.from(encoded, 'base64')
    if (bytes.toString('base64') !== encoded.replace(/\s/g,'')) throw new Error('Invalid base64 legacy file: ' + path)
    const digest = sha256(bytes)
    if (digest !== declared.get(path)) throw new Error('Legacy file digest mismatch: ' + path)
    normalizedFiles[path] = encoded; integrityFiles[path] = digest
  }
  const sourceEntries = Array.isArray(manifest.assets) ? manifest.assets : (Array.isArray(manifest.skills) ? manifest.skills.map((x:any) => ({...x,kind:'skill'})) : [])
  const entries = sourceEntries.map((item:any) => {
    if (!item || typeof item.name !== 'string' || !['skill','prompt','recipe'].includes(item.kind)) throw new Error('Unsupported legacy asset entry')
    const paths = Array.isArray(item.files) ? item.files.map(safePath) : []
    if (!paths.length || paths.some((path:string) => !declared.has(path))) throw new Error('Legacy asset references undeclared files: ' + item.name)
    return { asset_id:(String(manifest.name ?? 'legacy.addon') + '.' + item.kind + '.' + item.name).toLowerCase().replace(/[^a-z0-9._-]+/g,'-'), entry_id:item.name, kind:item.kind, asset_kind:item.kind === 'prompt' ? 'prompt' : item.kind === 'recipe' ? 'workflow' : 'capability', entry:item.entry ? safePath(item.entry) : paths[0], files:paths, content_sha256:Object.fromEntries(paths.map((path:string) => [path, declared.get(path)])), visibility:'private', authorization_status:'OWNER_REVIEW_REQUIRED' }
  })
  const seen = new Set<string>()
  const workflow = pipeline.stages.map((stage:any,index:number) => {
    if (!stage || typeof stage.id !== 'string' || seen.has(stage.id)) throw new Error('Missing or duplicate legacy pipeline stage id')
    seen.add(stage.id)
    if (typeof stage.need_human !== 'boolean') throw new Error('Legacy stage need_human must be an explicit boolean: ' + stage.id)
    return { id:stage.id, runtime_stage_id:runtimeStageIds[stage.id] ?? null, title:String(stage.title ?? stage.id), input:stage.input ?? null, action:stage.action ?? null, judge:stage.judge ?? null, on_fail:stage.on_fail ?? null, op:stage.op ?? null, need_human:stage.need_human, execution_policy:'DECLARATION_ONLY' }
  })
  const payload = {
    capabilities:[{ id:String(manifest.name ?? manifest.kind ?? 'legacy.addon'), title:String(manifest.display_name ?? manifest.name ?? 'Legacy capability bundle'), description:'Imported legacy bundle; original files are preserved as data and declared operations are not executed by the package loader.', workflow, acceptance:[] }],
    legacy_bundle:{
      source_format:'cloud-gpu-workbench-addon/v1', source_kind:manifest.kind ?? null, source_template_contract:manifest.template_contract ?? null,
      target_workbench_version:manifest.target_workbench_version ?? null, min_python:manifest.min_python ?? null,
      install_targets:{skills:manifest.install_target_default ?? null,prompts:manifest.prompt_target_default ?? null,recipes:manifest.recipe_target_default ?? null},
      entries, state_machine:pipeline.state_machine ?? null,
      privacy:{visibility:'private',source_contents_preserved:true,auto_execute:false},
    },
  }
  const unifiedManifest: import("./package-loader.js").PackageManifest = {
    contract_version:'0.1',
    package_id:String(manifest.name ?? 'legacy.addon').toLowerCase().replace(/[^a-z0-9._-]+/g,'-').replace(/^-+|-+$/g,''),
    package_type:'capability', version:manifest.version,
    compatibility:{contract_api:'1',workbench:options.workbenchRange ?? '>=0.1.0'},
    license:String(manifest.license ?? 'UNCONFIRMED_OWNER_TERMS'),
    publisher:{id:options.publisherId,...(options.displayName ? {display_name:options.displayName} : {})},
    permissions:[], integrity:{algorithm:'sha256',files:integrityFiles}, payload,
  }
  unifiedManifest.signature={algorithm:'Ed25519',key_id:options.keyId,value:sign(null,Buffer.from(canonical(unifiedManifest)),options.signingPrivateKeyPem).toString('base64')}
  return {manifest:unifiedManifest,files:normalizedFiles}
}

export interface LegacyImportOptions extends LegacyBridgeOptions, ImportOptions {}

/** Convert, sign, verify against the configured trust root, and store a legacy bundle. */
export async function importLegacyAddon(input: LegacyAddonInput, options: LegacyImportOptions) {
  const envelope = convertLegacyAddonToEnvelope(input, options)
  const imported = await importPackage(envelope, {
    root: options.root,
    trustedPublishers: options.trustedPublishers,
  })
  return { ...imported, source_format: 'cloud-gpu-workbench-addon/v1', source_files_preserved: true }
}
