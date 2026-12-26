import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash, generateKeyPairSync } from 'node:crypto'
import { convertLegacyAddonToEnvelope } from '../lib/legacy-addon-bridge.js'
const bytes=Buffer.from('legacy skill text'), digest=createHash('sha256').update(bytes).digest('hex')
const fixture=()=>({manifest:{name:'sample-addon',display_name:'Sample Addon',kind:'workflow',version:'1.1.0',license:'owner-defined',skills:[],assets:[{kind:'skill',name:'skill-a',entry:'skills/a.md',files:['skills/a.md']}],files:[{path:'skills/a.md',sha256:digest}]},pipeline:{stages:[{id:'S01',title:'Classify',need_human:false,op:null},{id:'S02',title:'Review',need_human:true,op:null}],state_machine:{states:['PENDING','NEED_HUMAN','DONE','FAILED'],idempotency_key:'request_id'}},files:{'skills/a.md':bytes.toString('base64')}})
test('legacy addon maps into signed unified capability and preserves files and human gates',()=>{
 const {privateKey}=generateKeyPairSync('ed25519')
 const envelope=convertLegacyAddonToEnvelope(fixture(),{publisherId:'owner',keyId:'owner-key',signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString()})
 assert.equal(envelope.manifest.package_type,'capability')
 assert.equal(envelope.manifest.package_id,'sample-addon')
 assert.equal(Buffer.from(envelope.files['skills/a.md'],'base64').toString(),'legacy skill text')
 assert.equal(envelope.manifest.payload.capabilities[0].workflow[1].need_human,true)
 assert.equal(envelope.manifest.payload.capabilities[0].workflow[1].runtime_stage_id,'2_shot')
 assert.equal(envelope.manifest.payload.legacy_bundle.privacy.auto_execute,false)
 assert.equal(envelope.manifest.signature.algorithm,'Ed25519')
})
test('legacy bridge rejects incomplete, tampered, unsafe and ambiguous pipeline input',()=>{
 const {privateKey}=generateKeyPairSync('ed25519'), options={publisherId:'owner',keyId:'owner-key',signingPrivateKeyPem:privateKey.export({type:'pkcs8',format:'pem'}).toString()}
 const missing=fixture(); delete missing.files['skills/a.md']; assert.throws(()=>convertLegacyAddonToEnvelope(missing,options),/exactly match/)
 const tampered=fixture(); tampered.files['skills/a.md']=Buffer.from('changed').toString('base64'); assert.throws(()=>convertLegacyAddonToEnvelope(tampered,options),/digest mismatch/)
 const unsafe=fixture(); unsafe.manifest.files[0].path='../escape'; assert.throws(()=>convertLegacyAddonToEnvelope(unsafe,options),/Unsafe/)
 const badGate=fixture(); badGate.pipeline.stages[0].need_human='false'; assert.throws(()=>convertLegacyAddonToEnvelope(badGate,options),/explicit boolean/)
})
