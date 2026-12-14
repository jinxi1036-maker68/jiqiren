import fs from 'node:fs/promises';
import path from 'node:path';
import {canonical,sha256,runOperation,acquireAccountLock,compareDetails} from './operations.mjs';
import {existingEgoAdapter} from './ego-adapter.mjs';

const requireOk=(v,msg)=>{if(!v)throw Error(msg)};
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date());
export function checkSop(text){
  requireOk(typeof text==='string'&&text.trim()&&text.length<=6000,'SOP_REQUIRED');
  const banned=/(面向|依次|逐个|确认收集完成|完成本次采集动作|完成所有(?:的)?动作)/;
  const bad=text.split('\n').flatMap((line,i)=>banned.test(line)?[i+1]:[]);
  requireOk(!bad.length,'REPHRASE_ACTION_LINES:'+bad.join(','));
  return text.trim();
}
export function selectBinding(rows,person,suffix){
  requireOk(typeof person==='string'&&person.trim().length>0&&/^[A-Za-z0-9-]{4,}$/.test(suffix),'PERSON_AND_DEVICE_SUFFIX_REQUIRED');
  const matches=rows.map(row=>{
    const [id,endpoint]=row['设备 ID'].trim().split('\n');
    const [name,phone]=row['采集员'].trim().split('\n');
    return {id,endpoint,name,phone:phone?.replace(/\D/g,'')};
  }).filter(r=>r.id.toUpperCase().endsWith(suffix.toUpperCase())&&
    (r.name===person || (person.length>=2&&r.name.endsWith(person))));
  requireOk(matches.length===1&&matches[0].endpoint&&matches[0].phone?.length===11,'NEED_UNIQUE_NAME_AND_SN');
  return matches[0];
}
async function findBinding(a,person,suffix){
  const v=selectBinding(await a.table('/device-management','设备 ID / 端侧 SN',suffix),person,suffix);
  const users=await a.table('/users','请输入姓名',v.name);
  const matches=users.filter(u=>u['姓名']===v.name && u['手机号'].replace(/\D/g,'')===v.phone &&
    u['状态']==='启用'&&u['角色'].includes('采集员'));
  requireOk(matches.length===1,'NEED_ACTIVE_COLLECTOR');
  const id=matches[0]['ID'];
  a.justResolved={id,name:v.name,sn:v.id,endpoint:v.endpoint};
  return {person:{id,name:v.name},device:{id:v.id,label:v.id,binding_person_id:id,endpoint_sn:v.endpoint,
    valid_on:today(),binding_evidence:'Live device row and unique enabled collector with same phone'}};
}

export async function recent(root,chat,account){
  const dir=path.join(root,'operations');
  const files=await fs.readdir(dir).catch(e=>{if(e.code==='ENOENT')return [];throw e});
  const found=[];
  for(const name of files.filter(f=>f.endsWith('.private.json'))){
    const state=JSON.parse(await fs.readFile(path.join(dir,name),'utf8'));
    const r=state.request;
    if(state.superseded_by||r.origin.chat_id!==chat||r.account_id!==account)continue;
    requireOk(state.fingerprint===sha256(canonical(r)),'LEDGER_MISMATCH');
    for(const i of r.items){
      const rec=state.items[i.item_id];
      if(rec?.status==='verified'&&rec.task_id)found.push({spec:i.spec,id:String(rec.task_id),date:r.business_date,
        claim:rec.claim_status,operation:r.operation_id,at:state.updated_at});
    }
  }
  return found.sort((a,b)=>b.at.localeCompare(a.at));
}
export function buildRequest(args,origin,account,base,binding,day=today()){
  const edit=args.action==='edit_sop';
  requireOk(edit||args.action==='create','UNSUPPORTED_ACTION');
  requireOk(base.date===day,'USE_FULL_REQUEST_FOR_OTHER_DATES');
  requireOk(['preview','execute'].includes(args.mode??'preview'),'INVALID_MODE');
  requireOk(origin.message_id&&origin.chat_id&&origin.actor_id,'FRESH_EVENT_REQUIRED');
  const s=structuredClone(base.spec);
  const key=sha256(canonical([origin.chat_id,origin.message_id]));
  if(edit){
    requireOk(args.sop&&!args.person&&!args.sn&&!args.task_name,'SOP_EDIT_ONLY');
  }else{
    requireOk(binding?.person&&binding?.device,'BINDING_REQUIRED');
    Object.assign(s,binding);
    if(args.task_name)s.task_name=args.task_name;
  }
  if(args.sop){
    const text=checkSop(args.sop);
    s.sop={text,sha256:sha256(text),version:'msg-'+key.slice(0,12),scope:'specified_tasks'};
  }else{
    requireOk(args.copy_sop===true&&!edit,'EXPLICIT_COPY_OR_SOP_REQUIRED');
    checkSop(s.sop.text);
  }
  const action=edit?'edit':'create';
  const item={action,item_id:'1',spec:s};
  if(edit){
    item.target_task_id=base.id;
    item.expected_current={task_name:s.task_name,project_id:String(s.project.id),project_name:s.project.name,
      device_id:s.device.id,person_id:s.person.id,business_date:base.date,scene:s.scene,
      collection_hours:s.collection_hours,delivery_hours:s.delivery_hours,open_annotation:s.open_annotation,
      sop_sha256:base.spec.sop.sha256};
  }
  return {schema_version:1,operation_id:'quick-'+key.slice(0,24),account_id:account,business_date:day,
    mode:args.mode??'preview',origin,authorization:{actor_id:origin.actor_id,actions:[action],
      evidence:'Direct Feishu group event, approved routine collection scope, reference #'+base.id},
    exclude_task_ids:[],items:[item]};
}

export async function runQuick(input,home,runtime){
  const {args,origin}=input;
  const root=path.join(home,'state/collection-ops');
  const cfg=JSON.parse(await fs.readFile(path.join(home,'tools/company-collection-ops/runtime.private.json'),'utf8'));
  const rows=await recent(root,origin.chat_id,cfg.account_id);
  const prior=rows.find(x=>x.id===String(args.task_id));
  if(args.action==='status'){
    const seen=new Set();
    return {status:'historical',items:rows.filter(x=>(!args.task_id||x===prior)&&!seen.has(x.id)&&seen.add(x.id)).slice(0,5)
      .map(x=>({task_id:x.id,name:x.spec.task_name,suffix:x.spec.device.id.slice(-5),date:x.date,verified_at:x.at,claim_then:x.claim}))};
  }
  requireOk(prior,'REFERENCE_NOT_VERIFIED_IN_THIS_CHAT');
  const started=Date.now();
  let resolved;
  let live;
  const init=async()=>live??=await existingEgoAdapter(runtime,cfg);
  if(args.action==='lookup'){
    const release=await acquireAccountLock(root,cfg.account_id);
    try{
      const a=await init(),ctx=await a.inspect();
      requireOk(!ctx.busy&&ctx.account_id===cfg.account_id,'BUSY_OR_WRONG_ACCOUNT');
      const current=await a.read(prior.id,{business_date:prior.date},{spec:prior.spec});
      const checks=compareDetails(current,prior.spec,{business_date:prior.date});
      return {status:'observed',space:a.task.name,task_id:current.task_id,claim:current.claim_status,
        differs_from_receipt:Object.keys(checks).filter(k=>!checks[k]),elapsed_ms:Date.now()-started};
    }finally{await release();}
  }
  const adapter=new Proxy({}, {get:(_,key)=>async(...v)=>(await init())[key](...v)});
  const resolve=async()=>{
    requireOk(prior.date===today(),'USE_FULL_REQUEST_FOR_OTHER_DATES');
    if(args.action==='create'){
      if(args.sop)checkSop(args.sop);
      const a=await init();
      const ctx=await a.inspect();
      requireOk(!ctx.busy&&ctx.account_id===cfg.account_id,'BUSY_OR_WRONG_ACCOUNT');
      const binding=await findBinding(a,args.person,args.sn);
      resolved={person:binding.person.name,suffix:binding.device.id.slice(-5)};
      return buildRequest(args,origin,cfg.account_id,prior,binding);
    }
    return buildRequest(args,origin,cfg.account_id,prior);
  };
  const result=await runOperation({account_id:cfg.account_id,resolve},adapter,{root});
  return {operation_id:result.operation_id,status:result.status,elapsed_ms:Date.now()-started,resolved,
    space:live?.task?.name,items:result.items?.map(x=>({task_id:x.task_id,status:x.status,error:x.error,
      failed:Object.keys(x.checks??{}).filter(k=>!x.checks[k]),claim:x.claim_status,checks:Object.keys(x.checks??{}).length}))};
}
