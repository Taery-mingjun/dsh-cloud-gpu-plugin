import { createHash } from 'node:crypto'
import { spawn, type ChildProcessWithoutNullStreams } from 'node:child_process'
import { createInterface } from 'node:readline'
import { realpath, readFile, lstat } from 'node:fs/promises'
import { isAbsolute, relative, resolve, sep } from 'node:path'

export interface PluginManifest { name:string; version:string; command:string; args?:string[]; env?:Record<string,string>; permissions:string[] }
export interface PluginApproval { manifestHash:string; permissions:string[]; approvedAt:string }
export interface PluginHostOptions {
  pluginRoot:string
  approvalStore:{ get(id:string):Promise<PluginApproval|null>; approve(id:string,value:PluginApproval):Promise<void> }
  requestApproval(input:{pluginId:string;name:string;command:string;permissions:string[];manifestHash:string}):Promise<boolean>
  authorizeHostRequest(pluginId:string,method:string,params:unknown):Promise<boolean>
  handleHostRequest(pluginId:string,method:string,params:unknown):Promise<unknown>
  timeoutMs?:number; maxMessageBytes?:number
  logger?:{warn?:(message:string)=>void}
}
const PERMISSIONS=new Set(['workbench.read','assets.read','assets.write','remote.read','remote.write'])
const HOST_METHODS=new Set(['workbench/overview','assets/list','assets/import','remote/status','remote/transfer'])
const canonical=(v:unknown):string=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{' + Object.entries(v as Record<string,unknown>).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>JSON.stringify(k)+':'+canonical(x)).join(',')+'}':JSON.stringify(v)
const inside=(root:string,target:string)=>{const r=relative(root,target);return r!==''&&r!=='..'&&!r.startsWith('..'+sep)&&!isAbsolute(r)}
const rpcError=(id:string|number,code:number,message:string)=>({jsonrpc:'2.0',id,error:{code,message}})
const PLUGIN_ENV_KEYS = new Set(['PATH','HOME','USERPROFILE','TMP','TEMP','TMPDIR','SYSTEMROOT','WINDIR','LANG','LC_ALL','PYTHONUNBUFFERED','PYTHONIOENCODING'])
function buildPluginEnvironment(pluginId:string, declared:Record<string,string> = {}):NodeJS.ProcessEnv {
 const env:NodeJS.ProcessEnv={}
 for(const key of PLUGIN_ENV_KEYS) if(typeof process.env[key]==='string') env[key]=process.env[key]
 for(const [key,value] of Object.entries(declared)) {
  if(!PLUGIN_ENV_KEYS.has(key)||typeof value!=='string') throw new Error('Plugin environment variable is not allowlisted: '+key)
  env[key]=value
 }
 env.CGW_PLUGIN_ID=pluginId
 env.PYTHONUNBUFFERED='1'
 env.PYTHONIOENCODING='utf-8'
 return env
}
function resolvePluginExecutable(command:string):string {
 if(!['python','python3','python.exe','python3.exe'].includes(command.toLowerCase())) return command
 return process.env.CGW_PYTHON?.trim() || (process.platform==='win32'?'python':'python3')
}
function terminateProcessTree(child:ChildProcessWithoutNullStreams):void {
 if(!child.pid) { child.kill(); return }
 if(process.platform==='win32') {
  const killer=spawn('taskkill',['/pid',String(child.pid),'/T','/F'],{windowsHide:true,stdio:'ignore'})
  killer.unref()
  child.kill()
  return
 }
 try { process.kill(-child.pid,'SIGTERM') } catch { child.kill(); return }
 const force=setTimeout(()=>{try{process.kill(-child.pid!,'SIGKILL')}catch{}},1000)
 force.unref()
}

/** Separate OS process with explicit manifest approval; this is not an OS sandbox. */
export class PluginProcessHost {
 constructor(private readonly options:PluginHostOptions){}
 async run(pluginId:string,commandId:string,params:unknown={}):Promise<unknown>{
  if(!/^[a-z0-9][a-z0-9._-]{2,127}$/.test(pluginId))throw new Error('Invalid plugin id')
  const root=await realpath(this.options.pluginRoot),folder=resolve(root,pluginId),fi=await lstat(folder)
  if(!fi.isDirectory()||fi.isSymbolicLink()||!inside(root,await realpath(folder)))throw new Error('Unsafe plugin directory')
  const mfPath=resolve(folder,'plugin.json'),mi=await lstat(mfPath)
  if(!mi.isFile()||mi.isSymbolicLink())throw new Error('Unsafe plugin manifest')
  const mf=JSON.parse(await readFile(mfPath,'utf8')) as PluginManifest
  if(!mf||typeof mf.name!=='string'||typeof mf.version!=='string'||typeof mf.command!=='string'||!mf.command.trim()||!Array.isArray(mf.permissions)||mf.permissions.some(p=>!PERMISSIONS.has(p))||(mf.args&&!Array.isArray(mf.args))||(mf.env&&(typeof mf.env!=='object'||Object.values(mf.env).some(v=>typeof v!=='string'))))throw new Error('Plugin manifest rejected')
  const digest=createHash('sha256').update(canonical(mf)).digest('hex'),old=await this.options.approvalStore.get(pluginId)
  const same=old?.manifestHash===digest&&canonical([...old.permissions].sort())===canonical([...mf.permissions].sort())
  if(!same){if(!await this.options.requestApproval({pluginId,name:mf.name,command:mf.command,permissions:mf.permissions,manifestHash:digest}))throw new Error('Plugin execution was not approved');await this.options.approvalStore.approve(pluginId,{manifestHash:digest,permissions:[...mf.permissions],approvedAt:new Date().toISOString()})}
  const local=mf.command.startsWith('.')||mf.command.includes('/')||mf.command.includes('\\'),exe=resolve(folder,mf.command)
  if(local&&(!inside(folder,exe)||!inside(folder,await realpath(exe))))throw new Error('Plugin executable escaped its directory')
  const child=spawn(local?exe:resolvePluginExecutable(mf.command),mf.args??[],{cwd:folder,env:buildPluginEnvironment(pluginId,mf.env),stdio:['pipe','pipe','pipe'],windowsHide:true,detached:process.platform!=='win32'})
  return this.invoke(child,pluginId,commandId,params)
 }
 private invoke(child:ChildProcessWithoutNullStreams,pluginId:string,commandId:string,params:unknown):Promise<unknown>{
  const timeout=Math.min(120000,Math.max(1000,this.options.timeoutMs??30000)),max=Math.min(1048576,Math.max(4096,this.options.maxMessageBytes??1048576))
  const lines=createInterface({input:child.stdout,crlfDelay:Infinity}),pending=new Map<string|number,{resolve:(v:unknown)=>void;reject:(e:Error)=>void}>()
  let bytes=0,done=false,commandActive=false,next=1,resolveMain!:(v:unknown)=>void,rejectMain!:(e:Error)=>void
  const result=new Promise<unknown>((resolve,reject)=>{resolveMain=resolve;rejectMain=reject})
  const timer=setTimeout(()=>finish(new Error('Plugin command timed out')),timeout)
  const finish=(error?:Error,value?:unknown)=>{if(done)return;done=true;clearTimeout(timer);lines.close();terminateProcessTree(child);for(const p of pending.values())p.reject(error??new Error('Plugin stopped'));pending.clear();error?rejectMain(error):resolveMain(value)}
  const send=(method:string,params:unknown)=>new Promise<unknown>((resolve,reject)=>{const id=next++;pending.set(id,{resolve,reject});child.stdin.write(JSON.stringify({jsonrpc:'2.0',id,method,params})+'\n')})
  child.stderr.on('data',()=>this.options.logger?.warn?.('[plugin:'+pluginId+'] stderr output suppressed'))
  child.once('error',e=>finish(e));child.once('exit',code=>{if(!done)finish(new Error('Plugin exited ('+code+')'))})
  lines.on('line',line=>{bytes+=Buffer.byteLength(line,'utf8');if(bytes>max){finish(new Error('Plugin message limit exceeded'));return}
   let m:any;try{m=JSON.parse(line)}catch{return}if(!m||m.jsonrpc!=='2.0')return
   if(m.method&&m.id!==undefined){void(async()=>{const id=m.id;if(!commandActive||!HOST_METHODS.has(m.method)||!await this.options.authorizeHostRequest(pluginId,m.method,m.params)){child.stdin.write(JSON.stringify(rpcError(id,-32001,'Host permission denied'))+'\n');return}try{const v=await this.options.handleHostRequest(pluginId,m.method,m.params);child.stdin.write(JSON.stringify({jsonrpc:'2.0',id,result:v})+'\n')}catch(e){child.stdin.write(JSON.stringify(rpcError(id,-32000,e instanceof Error?e.message:String(e)))+'\n')}})();return}
   if(m.id!==undefined&&pending.has(m.id)){const p=pending.get(m.id)!;pending.delete(m.id);m.error?p.reject(new Error(String(m.error.message??'Plugin error'))):p.resolve(m.result)}
  })
  void(async()=>{try{const init=await send('initialize',{protocolVersion:1,workbenchVersion:'0.1'});const commands=(init as any)?.commands;if(!Array.isArray(commands)||!commands.some((c:any)=>c&&c.id===commandId))throw new Error('Plugin did not advertise requested command');commandActive=true;await send('command/run',{id:commandId,context:params??{}}).then(v=>finish(undefined,v))}catch(e){finish(e instanceof Error?e:new Error(String(e)))}})()
  return result
 }
}
