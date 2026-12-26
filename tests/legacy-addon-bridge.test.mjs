import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync, verify } from 'node:crypto'
import { mkdtemp, rm, readFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { convertLegacyAddonToEnvelope, importLegacyAddon } from '../lib/index.js'
import { listPackages } from '../lib/index.js'
const bytes=Buffer.from('legacy skill text'), digest=createHash('sha256').update(bytes).digest('hex')
const canonical=(v)=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{' + Object.entries(v).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>JSON.stringify(k)+':'+canonical(x)).join(',')+'}':JSON.stringify(v)
const fixture=()=>({manifest:{name:'sample-addon',display_name:'Sample Addon',kind:'workflow',version:'1.1.0',license:'owner-defined',skills:[],assets:[{kind:'skill',name:'skill-a',entry:'skills/a.md',files:['skills/a.md']}],files:[{path:'skills/a.md',sha256:digest}]},pipeline:{stages:[{id:'S01',title:'Classify',need_human:false,op:null},{id:'S02',title:'Review',need_human:true,op:null}],state_machine:{states:['PENDING','NEED_HUMAN','DONE','FAILED'],idempotency_key:'request_id'}},files:{'skills/a.md':bytes.toString('base64')}})
test('legacy addon maps into signed unified capability and preserves files and human gates',()=>{
 const {privateKey,publicKey}=generateKeyPairSync('ed25519')
 const envelope=convertLegacyAddonToEnvelope(fixture(),{publisherId:'owner',keyId:'owner-key',signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString()})
 assert.equal(envelope.manifest.package_type,'capability')
 assert.equal(envelope.manifest.package_id,'sample-addon')
 assert.equal(Buffer.from(envelope.files['skills/a.md'],'base64').toString(),'legacy skill text')
 assert.equal(envelope.manifest.payload.capabilities[0].workflow[1].need_human,true)
 assert.equal(envelope.manifest.payload.capabilities[0].workflow[1].runtime_stage_id,'2_shot')
 const reordered=fixture(); reordered.pipeline.stages.reverse()
 const mapped=convertLegacyAddonToEnvelope(reordered,{publisherId:'owner',keyId:'owner-key',signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString()})
 assert.equal(mapped.manifest.payload.capabilities[0].workflow[0].runtime_stage_id,'2_shot')
 assert.equal(envelope.manifest.payload.legacy_bundle.privacy.auto_execute,false)
 const entry=envelope.manifest.payload.legacy_bundle.entries[0]
 assert.equal(entry.asset_id,'sample-addon.skill.skill-a')
 assert.equal(entry.visibility,'private')
 assert.equal(entry.authorization_status,'OWNER_REVIEW_REQUIRED')
 assert.equal(entry.content_sha256['skills/a.md'],digest)
 assert.equal(envelope.manifest.signature.algorithm,'Ed25519')
 const unsigned={...envelope.manifest}; delete unsigned.signature
 assert.equal(verify(null,Buffer.from(canonical(unsigned)),publicKey,Buffer.from(envelope.manifest.signature.value,'base64')),true)
})
test('legacy bridge rejects incomplete, tampered, unsafe and ambiguous pipeline input',()=>{
 const {privateKey}=generateKeyPairSync('ed25519'), options={publisherId:'owner',keyId:'owner-key',signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString()}
 const missing=fixture(); delete missing.files['skills/a.md']; assert.throws(()=>convertLegacyAddonToEnvelope(missing,options),/exactly match/)
 const tampered=fixture(); tampered.files['skills/a.md']=Buffer.from('changed').toString('base64'); assert.throws(()=>convertLegacyAddonToEnvelope(tampered,options),/digest mismatch/)
 const unsafe=fixture(); unsafe.manifest.files[0].path='../escape'; assert.throws(()=>convertLegacyAddonToEnvelope(unsafe,options),/Unsafe/)
 const badGate=fixture(); badGate.pipeline.stages[0].need_human='false'; assert.throws(()=>convertLegacyAddonToEnvelope(badGate,options),/explicit boolean/)
})

test('legacy bundle imports through the unified signature and registry path',async()=>{
 const {privateKey,publicKey}=generateKeyPairSync('ed25519')
 const root=await mkdtemp(join(tmpdir(),'cgw-legacy-bridge-'))
 try {
  const result=await importLegacyAddon(fixture(),{
   publisherId:'owner',keyId:'owner-key',
   signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString(),
   root,trustedPublishers:{'owner-key':publicKey.export({type:'spki',format:'pem'}).toString()},
  })
  assert.equal(result.package_type,'capability')
  assert.equal(result.signature_verified,true)
  assert.equal(result.activation,'IMPORTED_AS_DATA')
  const listed=await listPackages({root,trustedPublishers:{'owner-key':publicKey.export({type:'spki',format:'pem'}).toString()}})
  assert.equal(listed.status,'READY')
  assert.equal(listed.items[0].package_id,'sample-addon')
  assert.equal(await readFile(join(root,'sample-addon','1.1.0','skills','a.md'),'utf8'),'legacy skill text')
 } finally { await rm(root,{recursive:true,force:true}) }
})
