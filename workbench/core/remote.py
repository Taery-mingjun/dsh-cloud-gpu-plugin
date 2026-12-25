# -*- coding: utf-8 -*-
"""Default-deny SSH/SFTP adapter. Uses system OpenSSH; secrets remain in the OS SSH agent."""
import json, os, re, shlex, subprocess, threading, time
from pathlib import Path
from core import paths
_ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
_HOST=re.compile(r'^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$')
_LOCK=threading.RLock()
_COMMANDS={
 'gpu.status':('nvidia-smi',),
 'disk.usage':('df','-h'),
 'comfy.health':('python','-c',\"import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8188/system_stats', timeout=5).status)\"),
}
class RemoteError(Exception): pass
def _root():
 p=paths.resolve_user_root()/'remote';p.mkdir(parents=True,exist_ok=True);return p
def _audit(event):
 row=dict(event);row['at']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
 with _LOCK:
  with (_root()/'audit.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\\n')
def _path():return _root()/'targets.json'
def list_targets():
 try:items=json.loads(_path().read_text(encoding='utf-8'))
 except (OSError,ValueError):return []
 return [{k:v for k,v in x.items() if k in ('id','label','host','port','user','project_id','account_id','approved','commands')} for x in items if isinstance(x,dict)] if isinstance(items,list) else []
def register_target(target,human_approved=False):
 if human_approved is not True:raise PermissionError('Human approval is required to register a remote target')
 if not isinstance(target,dict):raise RemoteError('target must be an object')
 tid,host,user=target.get('id'),target.get('host'),target.get('user')
 if not isinstance(tid,str) or not _ID.fullmatch(tid):raise RemoteError('invalid target id')
 if not isinstance(host,str) or not _HOST.fullmatch(host):raise RemoteError('invalid host')
 if not isinstance(user,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{0,31}',user):raise RemoteError('invalid SSH user')
 port=target.get('port',22)
 if type(port)is not int or not 1<=port<=65535:raise RemoteError('invalid SSH port')
 known=Path(target.get('known_hosts',str(Path.home()/'.ssh'/'known_hosts'))).expanduser().resolve()
 if not known.is_file():raise RemoteError('known_hosts must exist; verify host key before registration')
 cmds=target.get('commands',['gpu.status','disk.usage','comfy.health'])
 if not isinstance(cmds,list) or any(c not in _COMMANDS for c in cmds):raise RemoteError('unsupported remote command')
 clean={'id':tid,'label':str(target.get('label',tid))[:80],'host':host,'port':port,'user':user,'project_id':str(target.get('project_id',''))[:128],'account_id':str(target.get('account_id',''))[:128],'known_hosts':str(known),'approved':True,'commands':sorted(set(cmds))}
 with _LOCK:
  try:items=json.loads(_path().read_text(encoding='utf-8'))
  except (OSError,ValueError):items=[]
  items=[x for x in items if not isinstance(x,dict) or x.get('id')!=tid];items.append(clean)
  tmp=_path().with_suffix('.tmp');tmp.write_text(json.dumps(items,ensure_ascii=False,indent=2)+'\\n',encoding='utf-8');os.replace(tmp,_path())
 _audit({'event':'target.registered','target_id':tid,'project_id':clean['project_id'],'account_id':clean['account_id']})
 return {k:v for k,v in clean.items() if k!='known_hosts'}
def _target(tid):
 try:items=json.loads(_path().read_text(encoding='utf-8'))
 except (OSError,ValueError):items=[]
 for x in items if isinstance(items,list) else []:
  if isinstance(x,dict) and x.get('id')==tid and x.get('approved') is True:return x
 raise RemoteError('unknown or unapproved remote target')
def _ssh(t):
 return ['ssh','-p',str(t['port']),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+t['known_hosts'],'-o','ConnectTimeout=10','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=2',t['user']+'@'+t['host']]
def execute_readonly(target_id,command_id,*,agent_call=False,human_confirmed=False,timeout=20):
 t=_target(target_id)
 if agent_call and human_confirmed is not True:raise PermissionError('Agent remote operations require per-operation human approval')
 if command_id not in t.get('commands',[]) or command_id not in _COMMANDS:raise PermissionError('remote command is not approved for this target')
 started=time.monotonic();out={'target_id':target_id,'command_id':command_id,'status':'UNKNOWN'}
 try:
  cmd=' '.join(shlex.quote(x) for x in _COMMANDS[command_id])
  r=subprocess.run(_ssh(t)+[cmd],capture_output=True,text=True,timeout=min(max(int(timeout),3),30),check=False,shell=False)
  out.update({'status':'READY' if r.returncode==0 else 'ERROR','exit_code':r.returncode,'stdout':r.stdout[-12000:],'stderr':r.stderr[-4000:]})
 except subprocess.TimeoutExpired:out.update({'status':'TIMEOUT','error':'remote command timed out'})
 except FileNotFoundError:out.update({'status':'UNKNOWN','error':'OpenSSH client is not installed'})
 out['duration_ms']=int((time.monotonic()-started)*1000)
 _audit({'event':'remote.command','target_id':target_id,'command_id':command_id,'status':out['status'],'exit_code':out.get('exit_code')})
 return out
def sftp_transfer(target_id,direction,remote_path,local_path,*,human_confirmed=False,timeout=120):
 if human_confirmed is not True:raise PermissionError('SFTP transfers require explicit human confirmation')
 if direction not in ('download','upload'):raise RemoteError('invalid transfer direction')
 if not isinstance(remote_path,str) or not remote_path.startswith('/') or '\\x00' in remote_path or '..' in Path(remote_path).parts:raise RemoteError('unsafe remote path')
 local=Path(local_path).expanduser().resolve()
 if direction=='upload' and (not local.is_file() or local.is_symlink()):raise RemoteError('upload source must be a regular file')
 if direction=='download' and local.exists():raise RemoteError('destination exists; refusing to overwrite')
 t=_target(target_id)
 batch=('get '+shlex.quote(remote_path)+' '+shlex.quote(str(local))) if direction=='download' else ('put '+shlex.quote(str(local))+' '+shlex.quote(remote_path))
 r=subprocess.run(['sftp','-P',str(t['port']),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+t['known_hosts'],'-b','-',t['user']+'@'+t['host']],input=batch+'\\n',capture_output=True,text=True,timeout=min(max(int(timeout),5),300),check=False)
 _audit({'event':'remote.sftp','target_id':target_id,'direction':direction,'status':'READY' if r.returncode==0 else 'ERROR'})
 return {'status':'READY' if r.returncode==0 else 'ERROR','exit_code':r.returncode,'output':r.stdout[-4000:],'error':r.stderr[-4000:]}
