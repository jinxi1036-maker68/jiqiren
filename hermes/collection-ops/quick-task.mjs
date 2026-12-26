import fs from 'node:fs/promises';
import path from 'node:path';
import {canonical,sha256,runOperation,acquireAccountLock,compareDetails} from './operations.mjs';
import {existingEgoAdapter} from './ego-adapter.mjs';

const requireOk=(v,msg)=>{if(!v)throw Error(msg)};
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date());
export function checkSop(text){
  requireOk(typeof text==='string'&&text.trim()&&text.length<=6000,'SOP_REQUIRED');
  const banned=/(面向|依次|逐个|逐一|确认(?:全部|任务|操作|采集)?完成|写字|读书|确认收集完成|完成本次采集动作|完成所有(?:的)?动作)/;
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
    if(state.superseded_by||state.cancelled_at||!(Array.isArray(chat)?chat:[chat]).includes(r.origin.chat_id)||r.account_id!==account)continue;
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
    requireOk(args.sop&&!args.targets&&!args.person&&!args.sn&&!args.task_name,'SOP_EDIT_ONLY');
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
      evidence:'Direct Feishu event, approved routine collection scope, reference #'+base.id},
    exclude_task_ids:[],items:[item]};
}

export function planTemplate(args,prior,day,previousDay){
  if(args.template){
    const t=args.template;
    requireOk(args.action==='create'&&!args.task_id&&args.task_name&&args.sop&&!args.copy_sop,'EXPLICIT_NEW_SPEC_REQUIRED');
    requireOk(/^\d+$/.test(t.project_id)&&t.project_name&&t.scene?.split('/').length===2,'PROJECT_SCENE_REQUIRED');
    return {date:day,id:'explicit',spec:{project:{id:t.project_id,name:t.project_name},scene:t.scene,
      collection_hours:t.collection_hours,delivery_hours:t.delivery_hours,open_annotation:t.open_annotation}};
  }
  requireOk(prior,'REFERENCE_NOT_VERIFIED_IN_THIS_CHAT');
  if(prior.date===day)return prior;
  const yesterday=new Date(Date.parse(day+'T00:00:00Z')-86400000).toISOString().slice(0,10);
  requireOk(previousDay&&prior.date===yesterday&&args.action==='create','USE_FULL_REQUEST_FOR_OTHER_DATES');
  return {...prior,date:day};
}

export function batch(args,origin,account,base,bindings,day){
  requireOk(bindings.length>0,'TARGETS_REQUIRED');
  const req=buildRequest(args,origin,account,base,bindings[0],day);
  req.items=bindings.map((b,i)=>({...buildRequest(args,origin,account,base,b,day).items[0],item_id:String(i+1)}));
  return req;
}

export async function savedRequest(root,origin,account,args,day){
  const resume=args.action==='resume';
  const id=resume?args.operation_id:'quick-'+sha256(canonical([origin.chat_id,origin.message_id])).slice(0,24);
  requireOk(/^quick-[a-f0-9]{24}$/.test(id),'ORIGINAL_QUICK_OPERATION_REQUIRED');
  let state;
  try{state=JSON.parse(await fs.readFile(path.join(root,'operations',id+'.private.json'),'utf8'));}
  catch(e){if(!resume&&e.code==='ENOENT')return null;throw Error('ORIGINAL_OPERATION_NOT_FOUND');}
  const r=state.request;
  requireOk(r.account_id===account&&r.operation_id===id&&r.origin.chat_id===origin.chat_id&&r.origin.actor_id===origin.actor_id&&
    state.fingerprint===sha256(canonical(r)),'ORIGINAL_ACTOR_AND_LEDGER_REQUIRED');
  const {mode='preview',...intent}=args;
  if(!resume)requireOk(r.intent_hash===sha256(canonical(intent)),'OPERATION_ID_PAYLOAD_CONFLICT');
  else requireOk(Object.keys(intent).every(k=>['action','operation_id'].includes(k)),'RESUME_WITHOUT_CHANGES');
  const done=r.items.every(i=>state.items[i.item_id]?.status==='verified');
  const unknown=Object.values(state.items).some(x=>['unverified','submitted'].includes(x.status));
  requireOk(done||unknown||state.cancelled_at||state.superseded_by||r.business_date===day,'STALE_REQUEST_QUERY_ONLY');
  return {...r,mode:unknown?'reconcile':mode};
}

export async function runQuick(input,home,runtime){
  const {args,origin}=input;
  const root=path.join(home,'state/collection-ops');
  const cfg=JSON.parse(await fs.readFile(path.join(home,'tools/company-collection-ops/runtime.private.json'),'utf8'));
  const visible=[origin.chat_id];
  if(cfg.owner_dm&&origin.chat_id===cfg.owner_dm&&Array.isArray(input.owner_groups))visible.push(...input.owner_groups);
  const rows=['device','resume'].includes(args.action)?[]:await recent(root,visible,cfg.account_id);
  const prior=rows.find(x=>x.id===String(args.task_id));
  if(args.action==='status' && args.history_only===true){
    requireOk(cfg.owner_dm && origin.chat_id===cfg.owner_dm,'OWNER_ONLY');
    const suffix=String(args.sn||'').toLowerCase();
    requireOk(/^[a-z0-9]{4,18}$/.test(suffix)||/^\d+$/.test(args.task_id||''),'HISTORY_KEY');
    const selected=rows.filter(x=>args.task_id ? x.id===String(args.task_id) :
      [x.spec.device.id,x.spec.device.endpoint_sn].some(v=>v&&String(v).toLowerCase().endsWith(suffix)));
    return {status:'history_only',items:selected.slice(0,8).map(x=>({
      id:x.id,date:x.date,person:x.spec.person.name,project:x.spec.project.name,
      suffix:String(x.spec.device.endpoint_sn||x.spec.device.id).slice(-5)}))};
  }
  if(args.action==='status'){
    const seen=new Set();
    return {status:'historical',items:rows.filter(x=>(!args.task_id||x===prior)&&!seen.has(x.id)&&seen.add(x.id)).slice(0,5)
      .map(x=>({task_id:x.id,name:x.spec.task_name,suffix:x.spec.device.id.slice(-5),date:x.date,verified_at:x.at,claim_then:x.claim}))};
  }
  requireOk(['device','lookup','create','edit_sop','resume'].includes(args.action),'UNSUPPORTED_ACTION');
  const started=Date.now();
  let resolved;
  let live;
  const init=async()=>live??=await existingEgoAdapter(runtime,cfg);
  if(['lookup','device'].includes(args.action)){
    if(args.action==='lookup')requireOk(prior,'REFERENCE_NOT_VERIFIED_IN_THIS_CHAT');
    const release=await acquireAccountLock(root,cfg.account_id);
    try{
      const a=await init(),ctx=await a.inspect();
      requireOk(!ctx.busy&&ctx.account_id===cfg.account_id,'BUSY_OR_WRONG_ACCOUNT');
      if(args.action==='device'){
        const b=await findBinding(a,args.person,args.sn);
        return {status:'observed',space:a.task.name,person:b.person.name,suffix:b.device.id.slice(-5),
          active:true,matched:true,observed_on:today(),elapsed_ms:Date.now()-started};
      }
      const current=await a.read(prior.id,{business_date:prior.date},{spec:prior.spec});
      const checks=compareDetails(current,prior.spec,{business_date:prior.date});
      return {status:'observed',space:a.task.name,task_id:current.task_id,claim:current.claim_status,
        differs_from_receipt:Object.keys(checks).filter(k=>!checks[k]),elapsed_ms:Date.now()-started};
    }finally{await release();}
  }
  const adapter=new Proxy({}, {get:(_,key)=>async(...v)=>(await init())[key](...v)});
  const resolve=async()=>{
    const day=today();
    const saved=await savedRequest(root,origin,cfg.account_id,args,day);
    if(saved){
      requireOk(saved.mode!=='execute'||!saved.items.some(i=>i.action==='edit')||cfg.sop_edit_verified===true,'SOP_EDIT_PREVIEW_ONLY');
      return saved;
    }
    const base=planTemplate(args,prior,day,input.previous_day);
    const {mode,...intent}=args;
    const intent_hash=sha256(canonical(intent));
    if(args.action==='edit_sop'){
      requireOk(mode!=='execute'||cfg.sop_edit_verified===true,'SOP_EDIT_PREVIEW_ONLY');
      return {...buildRequest(args,origin,cfg.account_id,base),intent_hash};
    }
    if(args.sop)checkSop(args.sop);
    else requireOk(args.copy_sop===true&&prior,'EXPLICIT_COPY_OR_SOP_REQUIRED');
    requireOk(!(args.targets&&(args.person||args.sn)),'CHOOSE_SINGLE_OR_BATCH');
    const targets=args.targets??[{person:args.person,sn:args.sn}];
    requireOk(Array.isArray(targets)&&targets.length&&targets.every(t=>t.person&&typeof t.sn==='string'&&/^[A-Za-z0-9-]{4,}$/.test(t.sn)),'TARGETS_REQUIRED');
    const a=await init(),ctx=await a.inspect();
    requireOk(!ctx.busy&&ctx.account_id===cfg.account_id,'BUSY_OR_WRONG_ACCOUNT');
    if(prior&&(!args.sop||prior.date!==day)){
      const request={business_date:prior.date};
      const current=await a.read(prior.id,request,{spec:prior.spec});
      const checks=compareDetails(current,prior.spec,request);
      requireOk(Object.values(checks).every(Boolean),'REFERENCE_CHANGED_CHECK_CURRENT_DETAILS');
    }
    const bindings=[];
    for(const t of targets)bindings.push(await findBinding(a,t.person,t.sn));
    resolved=bindings.map(v=>({person:v.person.name,suffix:v.device.id.slice(-5)}));
    requireOk(day===today(),'BUSINESS_DATE_CHANGED');
    const req=batch(args,origin,cfg.account_id,base,bindings,day);
    if(input.second_batch===true)req.batch_intent='再建一批';
    return {...req,intent_hash};
  };
  const result=await runOperation({account_id:cfg.account_id,resolve},adapter,{root});
  return {operation_id:result.operation_id,status:result.status,elapsed_ms:Date.now()-started,resolved,retry_at:result.retry_at,
    space:live?.task?.name,items:result.items?.map(x=>({item_id:x.item_id,task_id:x.task_id,status:x.status,error:x.error,
      failed:Object.keys(x.checks??{}).filter(k=>!x.checks[k]),claim:x.claim_status,checks:Object.keys(x.checks??{}).length}))};
}
