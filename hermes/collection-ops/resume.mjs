// Replay from the immutable private specification. Never infer a second batch.
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {sha256,canonical} from './operations.mjs';
const [id,mode='status']=process.argv.slice(2);
if (!/^[a-z0-9][a-z0-9_.-]{0,119}$/i.test(id||'') || !['status','reconcile','preview','execute'].includes(mode))
  throw new Error('OPERATION_ID_AND_MODE_REQUIRED');
const root=fileURLToPath(new URL('../../state/collection-ops/',import.meta.url));
const state=JSON.parse(await readFile(path.join(root,'operations',id+'.private.json'),'utf8'));
if(state.operation_id!==id||state.fingerprint!==sha256(canonical(state.request))) throw new Error('LEDGER_MISMATCH');
const items=state.request.items.map(i=>{const r=state.items[i.item_id]??{};
  return {item_id:i.item_id,action:i.action,task_id:r.task_id??i.target_task_id,status:r.status??'pending',
    assignment_type:r.assignment_type,claim_status:r.claim_status,error:r.error,failed_checks:Object.keys(r.checks??{}).filter(k=>!r.checks[k]),evidence:r.evidence_path};});
if(state.cancelled_at){
 console.log(JSON.stringify({operation_id:id,status:'cancelled',reason:state.reason}));
}else if(state.superseded_by){
 console.log(JSON.stringify({operation_id:id,status:'superseded',superseded_by:state.superseded_by}));
}else if(mode==='status'){
 console.log(JSON.stringify({operation_id:id,business_date:state.request.business_date,items,
   exclude_task_ids:state.request.exclude_task_ids,retry_at:state.retry_at,last_error:state.last_error}));
}else{
 if(mode==='execute'&&items.some(i=>['unverified','submitted'].includes(i.status))) throw new Error('RECONCILE_ONLY');
 const request={...state.request, mode};
 const file=path.join(root,'requests',sha256(canonical(request))+'.private.json');
 await mkdir(path.dirname(file),{recursive:true});
 try { await writeFile(file,JSON.stringify(request),{flag:'wx',mode:0o600}); }
 catch(e){if(e.code!=='EEXIST'||canonical(JSON.parse(await readFile(file,'utf8')))!==canonical(request))throw e;}
 process.argv=[process.execPath,process.argv[1],file];
 await import('./prepare-run.mjs');
}
