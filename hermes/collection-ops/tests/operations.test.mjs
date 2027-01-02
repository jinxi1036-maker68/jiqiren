import test from 'node:test';
import assert from 'node:assert/strict';
import * as fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { runOperation, sha256, validateRequest, acquireAccountLock, recoverAccountLock } from '../operations.mjs';
import { spawnSync } from 'node:child_process';
import { resolveFields } from '../form-fields.mjs';

export function fixture() {
  return { schema_version:1, operation_id:'op-001', origin:{message_id:'synthetic-message-1',actor_id:'actor-a',chat_id:'chat-a'},
    account_id:'account-manager', business_date:'2026-12-09', mode:'execute',
    authorization:{actor_id:'actor-a', evidence:'synthetic explicit instruction',actions:['create','edit']}, exclude_task_ids:[],
    items:[{item_id:'1',action:'create',spec:{task_name:'合成收纳任务',person:{id:'person-a',name:'合成员工甲'},
      project:{id:'project-a',name:'合成项目1920x1080'},device:{id:'SYNTHETIC-SN-01',label:'SYNTHETIC-SN-01',binding_person_id:'person-a',binding_evidence:'synthetic dated confirmation',valid_on:'2026-12-09'},
      collection_hours:6,delivery_hours:6,open_annotation:true,sop:{version:'synthetic-v1',text:'1. 合成步骤\n2. 合成复位',sha256:sha256('1. 合成步骤\n2. 合成复位'),scope:'future_only'}}}] };
}
const normalized = (r,i,id) => ({task_id:id,task_name:i.spec.task_name,project_id:i.spec.project.id,project_name:i.spec.project.name,
  person_id:i.spec.device.binding_person_id, device_id:i.spec.device.id,business_date:r.business_date,
  collection_hours:i.spec.collection_hours,delivery_hours:i.spec.delivery_hours,open_annotation:i.spec.open_annotation,sop_sha256:i.spec.sop.sha256});
export class FakePlatform {
  rows = new Map(); submissions = 0; preparations = 0; discarded = 0;
  async inspect(r) { return {account_id:r.account_id,can_manage_tasks:true}; }
  async prepare(r,i) { this.preparations++; this.pending=normalized(r,i,i.target_task_id??String(100+this.submissions)); return {autosave:false,details:this.pending}; }
  async discard() { this.discarded++; }
  async submit() { this.submissions++; this.rows.set(this.pending.task_id,this.pending); return {dialogClosed:true}; }
  async lookup(r,i) { return {complete:true,task_ids:[...this.rows.values()].filter(t=>t.task_name===i.spec.task_name && t.device_id===i.spec.device.id).map(t=>t.task_id)}; }
  async read(id) { return this.rows.get(id); }
}
async function setup(t) {
  const root=await fs.mkdtemp(path.join(os.tmpdir(),'hermes-collection-test-'));
  t.after(()=>fs.rm(root,{recursive:true,force:true}));
  return {root, sleep:async()=>{}};
}

test('01 SOP drafting never opens or changes platform tasks',async t=>{
  const opts=await setup(t),r=fixture(); r.items[0].action='draft_sop';r.items[0].spec.sop.scope='draft_only';
  const platform=new FakePlatform(); const receipt=await runOperation(r,platform,opts);
  assert.equal(receipt.items[0].status,'prepared'); assert.equal(platform.preparations,0);assert.equal(platform.submissions,0);
});
test('02 future-only SOP cannot edit an existing task',()=>{
  const r=fixture();r.items[0].action='edit';r.items[0].target_task_id='100';r.items[0].expected_current={};
  assert.throws(()=>validateRequest(r),/FUTURE_SOP_CANNOT_EDIT/);
});
test('03 excluded task is rejected before any platform call',()=>{
  const r=fixture();r.items[0].action='edit';r.items[0].spec.sop.scope='specified_tasks';r.items[0].target_task_id='excluded-1';r.items[0].expected_current={};r.exclude_task_ids=['excluded-1'];
  assert.throws(()=>validateRequest(r),/EXCLUDED_TASK/);
});
test('04 resume is idempotent, another explicit source creates second batch',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();
  assert.equal((await runOperation(r,p,opts)).status,'verified');await runOperation(r,p,opts);assert.equal(p.submissions,1);
  const second=structuredClone(r);second.operation_id='op-002';
  await assert.rejects(runOperation(second,p,opts),/SOURCE_MESSAGE_ALREADY/);
  second.origin.message_id='synthetic-explicit-second-batch';second.batch_intent='再建一批';second.items[0].spec.task_name='合成收纳任务第二批';
  await runOperation(second,p,opts);assert.equal(p.submissions,2);
});
test('05 same person and SN, distinct item/task is not skipped',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();r.items.push(structuredClone(r.items[0]));r.items[1].item_id='2';r.items[1].spec.task_name='合成不同任务';
  const receipt=await runOperation(r,p,opts);assert.equal(p.submissions,2);assert.equal(receipt.status,'verified');
});
test('06 changed/shared binding needs dated exception; wrong account stops',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();r.items[0].spec.device.binding_person_id='person-b';
  assert.throws(()=>validateRequest(r),/SHARED_DEVICE_EXCEPTION/);
  r.items[0].spec.device.exception={evidence:'synthetic owner exception',authorized_by:'actor-a'};
  p.inspect=async()=>({account_id:'collector-other',can_manage_tasks:false});
  await assert.rejects(runOperation(r,p,opts),/WRONG_ACCOUNT/);assert.equal(p.submissions,0);
});
test('07 similar project names or different IDs never verify',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();const original=p.prepare.bind(p);
  p.prepare=async(...args)=>{const v=await original(...args);v.details.project_id='other-project';return v;};
  const result=await runOperation(r,p,opts);assert.equal(result.items[0].status,'failed');assert.equal(p.submissions,0);
});
test('08 six hours independent of SOP step count; preview never submits',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();r.mode='preview';
  const result=await runOperation(r,p,opts);assert.equal(result.items[0].checks.collection_hours,true);assert.equal(p.pending.collection_hours,6);assert.equal(p.submissions,0);assert.equal(p.discarded,1);
});
test('09 closed modal without persisted row remains unverified',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();p.submit=async()=>{p.submissions++;return {dialogClosed:true};};
  const result=await runOperation(r,p,opts);assert.equal(result.items[0].status,'unverified');await runOperation(r,p,opts);assert.equal(p.submissions,1);
});
test('10 disconnect after submit reconciles without double write; 429 waits',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform(),submit=p.submit.bind(p);
  p.submit=async()=>{await submit();throw new Error('connection lost');};
  assert.equal((await runOperation(r,p,opts)).items[0].status,'unverified');
  assert.equal((await runOperation(r,p,opts)).status,'verified');assert.equal(p.submissions,1);
  const r2=fixture();r2.operation_id='op-rate';r2.origin.message_id='rate-message';
  p.inspect=async()=>{const e=new Error('rate limited');e.status=429;e.retryAfter=300;throw e;};
  await assert.rejects(runOperation(r2,p,opts),/rate limited/);
  const saved=JSON.parse(await fs.readFile(path.join(opts.root,'operations','op-rate.private.json'),'utf8'));
  assert.ok(Date.parse(saved.retry_at)>Date.now());
  assert.equal((await runOperation(r2,p,opts)).status,'waiting');
});
test('11 resumed next day preserves explicit date and exact person ID',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();opts.now=()=>new Date('2026-12-10T02:00:00Z');
  await runOperation(r,p,opts);assert.equal(p.pending.business_date,'2026-12-09');
  const wrong=structuredClone(r);wrong.items[0].spec.person.id='homophone-other';await assert.rejects(runOperation(wrong,p,opts),/SHARED_DEVICE|PAYLOAD_CONFLICT/);
});
test('12 inserted/reordered fields preserve meaning; unknown required stops',()=>{
  const labels=['任务名称*','所属项目*','采集设备 SN','采集总时长要求（小时）*','交付总时长要求（小时）*','描述SOP*','开放标注'];
  const rows=labels.map((label,n)=>({label,key:`key-${n}`,text:label,required:label.includes('*'),editable:true}));
  assert.equal(resolveFields(rows.reverse()).collection_hours,'key-3');rows.unshift({label:'新必填*',text:'新必填',key:'new',required:true,editable:true});
  assert.throws(()=>resolveFields(rows),/NEW_REQUIRED_FIELD/);
});
test('13 report measures are not silently converted into platform/QA truth',async()=>{
  const {parseReport}=await import('../reports.mjs');
  const r=parseReport({business_date:'2026-12-09',reported:{people:3,average_hours:4}});
  assert.equal(r.calculated.reported_total_hours,12);assert.equal(r.platform_collected_hours,null);assert.equal(r.qa_effective_hours,null);
});
test('14 compact resume retains immutable payload, lock prevents overlap',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();r.mode='preview';await runOperation(r,p,opts);
  const persisted=JSON.parse(await fs.readFile(path.join(opts.root,'operations','op-001.private.json'),'utf8'));
  assert.equal(persisted.request.items[0].spec.sop.sha256,r.items[0].spec.sop.sha256);
  const wrong=structuredClone(r);wrong.items[0].spec.delivery_hours=1;await assert.rejects(runOperation(wrong,p,opts),/PAYLOAD_CONFLICT/);
  const release=await acquireAccountLock(opts.root,r.account_id);await assert.rejects(runOperation(r,p,opts),/ACCOUNT_BUSY/);await release();
});

test('edit rejects team change, including immediately before submission',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();const i=r.items[0];i.action='edit';i.spec.sop.scope='specified_tasks';i.target_task_id='42';i.expected_current={collection_hours:6};
  let reads=0;p.read=async()=>({task_id:'42',collection_hours:++reads===1?6:8});
  const result=await runOperation(r,p,opts);assert.equal(result.items[0].error,'CONCURRENT_CHANGE_RECONFIRM');assert.equal(p.submissions,0);
});

test('dead process lock recovers into reconciliation without another submission',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform(),submit=p.submit.bind(p);
  p.submit=async()=>{await submit();throw new Error('lost response');};
  await runOperation(r,p,opts);
  await acquireAccountLock(opts.root,r.account_id);
  await assert.rejects(recoverAccountLock(opts.root,r.account_id),/STILL_ALIVE/);
  const child=spawnSync(process.execPath,['-e','process.stdout.write(String(process.pid))'],{encoding:'utf8'});
  assert.equal(child.status,0);
  await fs.writeFile(path.join(opts.root,'locks',sha256(r.account_id),'owner.json'),JSON.stringify({pid:Number(child.stdout)}));
  await recoverAccountLock(opts.root,r.account_id);
  assert.equal((await runOperation(r,p,opts)).status,'verified');assert.equal(p.submissions,1);
});

test('readback ReferenceError halts batch, next invocation only reconciles',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();
  const next=structuredClone(r.items[0]); next.item_id='2'; next.spec.task_name='下一件';r.items.push(next);
  const lookup=p.lookup.bind(p); p.lookup=async()=>{ throw new ReferenceError('TNAME is not defined'); };
  const first=await runOperation(r,p,opts);
  assert.equal(first.items[0].status,'unverified');assert.equal(p.submissions,1);
  p.lookup=lookup;
  assert.equal((await runOperation(r,p,opts)).status,'pending');assert.equal(p.submissions,1);
  assert.equal((await runOperation(r,p,opts)).status,'verified');assert.equal(p.submissions,2);
});
test('partial results and duplicate matches cannot establish completion', async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();
  p.lookup=async()=>({task_ids:['100'],complete:false});
  assert.equal((await runOperation(r,p,opts)).items[0].status,'unverified');
  p.lookup=async()=>({task_ids:['100','101'],complete:true});
  assert.equal((await runOperation(r,p,opts)).items[0].status,'unverified');
  assert.equal(p.submissions,1);
});
test('changed source metadata and duplicate item numbering do not bypass ledger', async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();
  await runOperation(r,p,opts);
  r.operation_id='other';r.origin.thread_id='new-thread';
  await assert.rejects(runOperation(r,p,opts),/SOURCE_MESSAGE_ALREADY/);
  r.items.push({...r.items[0],item_id:'again'});
  assert.throws(()=>validateRequest(r),/DUPLICATE_ITEM/);
});
test('unconfirmed autosave never opens a form',async()=>{
  const {EgoAdapter}=await import('../ego-adapter.mjs');
  const a=new EgoAdapter({},{});await assert.rejects(a.prepare(fixture(),fixture().items[0]),/AUTOSAVE/);
});

test('short resume recovers stored specs after original input changes',async t=>{
  const {root}=await setup(t);
  const codeDir=path.join(root,'tools/company-collection-ops'),stateDir=path.join(root,'state/collection-ops');
  await fs.mkdir(codeDir,{recursive:true});
  for (const name of ['operations','ego-adapter','live-create','form-fields','prepare-run','resume'])
    await fs.copyFile(new URL('../'+name+'.mjs',import.meta.url),path.join(codeDir,name+'.mjs'));
  await fs.writeFile(path.join(codeDir,'runtime.private.json'),'{}');
  const request=fixture(),file=path.join(root,'input.json');
  request.items[0].action='draft_sop';request.items[0].spec.sop.scope='draft_only';
  await fs.writeFile(file,JSON.stringify(request));
  const invoke=(script,...args)=>{
    const v=spawnSync(process.execPath,[path.join(codeDir,script+'.mjs'),...args],{encoding:'utf8'});
    assert.equal(v.status,0,v.stderr);return JSON.parse(v.stdout);
  };
  const cmd=invoke('prepare-run',file);
  await fs.writeFile(file,'{}');
  const receipt=spawnSync(process.execPath,['--input-type=module','-e',
    'globalThis.taskSpace=null;globalThis.listTaskSpaces=null;await import('+JSON.stringify(cmd.entry)+')'],{encoding:'utf8'});
  assert.equal(receipt.status,0,receipt.stderr);
  const result=invoke('resume',request.operation_id);
  assert.equal(result.items[0].status,'prepared');
  assert.equal(result.business_date,request.business_date);
  assert.ok((await fs.readdir(path.join(stateDir,'operations'))).length===1);
});
test('no adoption or creation if workspace was closed or is user-owned',async()=>{
  const {existingEgoAdapter}=await import('../ego-adapter.mjs');
  for(const ownership of ['user','agentDelegatedToUser','agent']){
    const rt={listTaskSpaces:async()=>[{id:ownership==='agent'?2:1,ownership}],
      taskSpace:()=>assert.fail('must not access another space')};
    await assert.rejects(existingEgoAdapter(rt,{space_id:1}),/BUSY/);
  }
});

import {resolveDevice,resolveChoice,candidates,verifyDispatch} from '../live-create.mjs';
import {compareDetails} from '../operations.mjs';
import {existingEgoAdapter} from '../ego-adapter.mjs';

test('reuse a named agent page even after the numeric id changes',async()=>{
  const page={};
  const task={name:'managed',ownership:'agent',tabs:async()=>[{label:'p1',openedBy:'agent'}],page:()=>page};
  const rt={listTaskSpaces:async()=>[{id:9,name:task.name,ownership:task.ownership}],
    useTaskSpace:async name=>{assert.equal(name,task.name);return task;},createTaskSpace:()=>assert.fail()};
  const config={space_id:1,space_name:'managed',page_label:'p1',reopen_closed_space:true};
  assert.equal((await existingEgoAdapter(rt,config)).page,page);
  task.tabs=async()=>[{label:'p1',openedBy:'unknown'}];
  await assert.rejects(existingEgoAdapter(rt,config),/DO_NOT_ADOPT/);
  task.ownership='agentDelegatedToUser';
  await assert.rejects(existingEgoAdapter(rt,config),/BUSY/);
});
test('closed managed space can be restored under the same approved name',async()=>{
  const page={goto:async url=>assert.match(url,/data-collection$/),waitForSelector:async()=>{}};
  const rt={listTaskSpaces:async()=>[],createTaskSpace:async name=>({name,ownership:'agent',
    tabs:async()=>[{label:'p1',openedBy:'agent'}],page:()=>page})};
  const config={space_name:'managed',page_label:'p1'};
  await assert.rejects(existingEgoAdapter(rt,config),/BUSY/);
  assert.equal((await existingEgoAdapter(rt,{...config,reopen_closed_space:true})).page,page);
});
test('shared physical SN needs a unique matching collector and endpoint',()=>{
  const s=fixture().items[0].spec;
  const row={'设备 ID':s.device.id+'\nE-X','采集员':s.person.name+'\n0000'};
  const wrong={'设备 ID':s.device.id+'\nE-Y','采集员':'其他\n1111'};
  assert.equal(resolveDevice([wrong,row],s,'0000'),'E-X');
  assert.throws(()=>resolveDevice([row,row],s,'0000'),/NOT_UNIQUE/);
  const option='('+s.person.name+'@test)'+s.device.id+'(E-X)';
  assert.equal(resolveChoice([option.replace('E-X','E-Y'),option],s.person.name,s.device.id,'E-X'),option);
  s.device.endpoint_sn='E-Z';
  assert.throws(()=>resolveDevice([row],s,'0000'),/BINDING_CHANGED/);
});
test('matching by name, full SN and creation date excludes yesterday and other tasks',()=>{
  const r=fixture(),s=r.items[0].spec;
  const row={'任务ID':'101','时间':'创建\n2026.12.09 09:00','任务名称':s.task_name+'\n所属项目：x','采集设备':s.device.id};
  assert.deepEqual(candidates([row,{...row,'时间':'创建\n2026.12.08'},{...row,'采集设备':s.device.id+'B'},
    {...row,'任务名称':'其他'}],s,r.business_date),['101']);
});
test('non-pi dispatch is distinct from binding and claim',()=>{
  const r=fixture(),s=r.items[0].spec;
  s.scene='模拟类 / 合成场景';s.device.endpoint_sn='E-X';
  const ids=[s.device.id],bound={person_id:s.person.id,endpoint:'E-X'};
  const row={taskId:'101',name:s.task_name,projectId:s.project.id,projectName:s.project.name,
    assignmentMode:'standard',assignmentType:'device',collectorAccountIds:[],deviceIds:ids,deviceDisplayIds:ids,deviceEdgeIds:ids,claim:null};
  const dispatch=verifyDispatch(row,'101',s,bound);
  assert.equal(dispatch.claim_status,'unclaimed');assert.equal(dispatch.person_id,undefined);
  const actual={...normalized(r,r.items[0],'101'),person_id:null,scene:s.scene,...dispatch};
  assert.ok(Object.values(compareDetails(actual,s,r)).every(Boolean));
  assert.equal(compareDetails({...actual,binding_endpoint_sn:'wrong'},s,r).binding_endpoint_sn,false);
  for(const change of [{deviceIds:['wrong']},{deviceEdgeIds:[]},{collectorAccountIds:['other']},{claim:{}},{taskId:'102'}])
    assert.throws(()=>verifyDispatch({...row,...change},'101',s,bound));
});
test('superseded zero-write preview cannot run even from an old generated file',async t=>{
  const opts=await setup(t),r=fixture(),p=new FakePlatform();
  await runOperation({...r,mode:'preview'},p,opts);
  const file=path.join(opts.root,'operations',r.operation_id+'.private.json');
  const saved=JSON.parse(await fs.readFile(file,'utf8'));
  await fs.writeFile(file,JSON.stringify({...saved,superseded_by:'replacement'}));
  assert.equal((await runOperation(r,p,opts)).superseded_by,'replacement');
  assert.equal(p.submissions,0);
});

import {checkSop,selectBinding,buildRequest,runQuick} from '../quick-task.mjs';
test('quick mode rejects passive filler and ambiguous device suffixes before writing',()=>{
  for(const text of ['面向桌子','依次放好','逐个完成','确认收集完成','完成本次采集动作'])
    assert.throws(()=>checkSop('1. 拿起物品\n2. '+text),/REPHRASE_ACTION_LINES:2/);
  const one={'设备 ID':'SN-TEST123\nEDGE-0001','采集员':'合成甲\n00000000000'};
  const two={'设备 ID':'SN-TEST123\nEDGE-0002','采集员':'合成乙\n11111111111'};
  assert.equal(selectBinding([one,two],'合成甲','T123').endpoint,'EDGE-0001');
  assert.throws(()=>selectBinding([one,one],'合成甲','T123'),/NEED_UNIQUE/);
  assert.throws(()=>selectBinding([two],'合成甲','T123'),/NEED_UNIQUE/);
});
test('compact input defaults to preview, requires explicit reuse, pins the sender and original hash',()=>{
  const r=fixture(),s=r.items[0].spec,base={id:'10',spec:s,date:r.business_date};
  const make=args=>buildRequest(args,r.origin,r.account_id,base,{device:s.device,person:s.person},base.date);
  assert.throws(()=>make({action:'create'}),/EXPLICIT_COPY/);
  const c=make({action:'create',copy_sop:true});
  assert.equal(c.mode,'preview'); assert.equal(c.authorization.actor_id,r.origin.actor_id);
  const e=make({action:'edit_sop',sop:'1. 拿起物品',mode:'execute'});
  assert.equal(e.items[0].target_task_id,base.id);
  assert.equal(e.items[0].expected_current.sop_sha256,s.sop.sha256);
  assert.equal(e.items[0].spec.sop.sha256,sha256('1. 拿起物品'));
  assert.throws(()=>make({action:'edit_sop',sn:'new',sop:'1. 拿起物品'}),/SOP_EDIT_ONLY/);
});
test('quick status reads only the current group and needs no browser or network',async t=>{
  const {root:home}=await setup(t),r=fixture();
  const root=path.join(home,'state','collection-ops');
  await runOperation(r,new FakePlatform(),{root});
  const dir=path.join(home,'tools','company-collection-ops');
  await fs.mkdir(dir,{recursive:true});await fs.writeFile(path.join(dir,'runtime.private.json'),JSON.stringify({account_id:r.account_id}));
  const status=origin=>runQuick({args:{action:'status'},origin},home,null);
  assert.equal((await status(r.origin)).items[0].task_id,'100');
  assert.equal((await status({...r.origin,chat_id:'other'})).items.length,0);
});
test('single-call execution resolves only while locked and performs exactly one submission',async t=>{
  const opts=await setup(t),r=fixture(),a=new FakePlatform();
  const q={account_id:r.account_id,resolve:async()=>{
    await assert.rejects(acquireAccountLock(opts.root,r.account_id),/BUSY/);
    return r;
  }};
  assert.equal((await runOperation(q,a,opts)).status,'verified');
  assert.equal((await runOperation(q,a,opts)).status,'verified');
  assert.equal(a.submissions,1);assert.equal(a.preparations,1);
});
test('SOP-only edits refuse any incidental form change and protect the saved version',async()=>{
  const {LiveCreate}=await import('../live-create.mjs');
  const live=new LiveCreate({},{});
  live.before={observed:{sop:'old',device_label:'SN-A',scene:'class'},sop_sha256:sha256('old')};
  assert.equal(live.editDetails({...live.before.observed,sop:'new'}).sop_sha256,sha256('new'));
  assert.throws(()=>live.editDetails({...live.before.observed,scene:'other',sop:'new'}),/OTHER_FIELDS/);
});

test('claimed SN requires both actual collector ID and exact physical serial',()=>{
  const s=fixture().items[0].spec,ids=[s.device.id],bound={person_id:s.person.id,endpoint:'test'};
  const row={taskId:'1',name:s.task_name,assignmentMode:'standard',assignmentType:'device',
    collectorAccountIds:[],deviceIds:ids,deviceDisplayIds:ids,deviceEdgeIds:ids,
    projectId:s.project.id,projectName:s.project.name,
    claim:{claimId:'abc',claimedAt:'today',deviceSn:s.device.id,userId:s.person.id}};
  assert.equal(verifyDispatch(row,'1',s,bound).claim_status,'claimed_by_target');
  for(const bad of [{deviceSn:'other'},{userId:'other'}]){
    assert.throws(()=>verifyDispatch({...row,claim:{...row.claim,...bad}},'1',s,bound),/CLAIM/);
  }
});
test('manually completed and cancelled operations cannot be resubmitted',async t=>{
  const opts=await setup(t),p=new FakePlatform(),r=fixture();
  await runOperation({...r,mode:'preview'},p,opts);
  const f=path.join(opts.root,'operations',r.operation_id+'.private.json');
  await fs.writeFile(f,JSON.stringify({...JSON.parse(await fs.readFile(f,'utf8')),cancelled_at:'2026-12-10'}));
  assert.equal((await runOperation(r,p,opts)).status,'cancelled');assert.equal(p.submissions,0);
});

import {batch,planTemplate,savedRequest} from '../quick-task.mjs';
import {canonical} from '../operations.mjs';
test('yesterday is opt-in, create only and rebind every target before batch execution',async t=>{
  const r=fixture(),s=r.items[0].spec,day=r.business_date;
  const old={id:'91',spec:s,date:'2026-12-08'};
  const args={action:'create',copy_sop:true,task_id:'91'};
  assert.throws(()=>planTemplate(args,old,day,false),/OTHER_DATES/);
  assert.throws(()=>planTemplate({action:'edit_sop'},old,day,true),/OTHER_DATES/);
  const base=planTemplate(args,old,day,true);
  const bindings=['x','y'].map(id=>({person:{name:'demo'+id,id},device:{...s.device,id:'SN-'+id,binding_person_id:id}}));
  const make=b=>batch(args,r.origin,r.account_id,base,b,day);
  assert.throws(()=>validateRequest(make([bindings[0],bindings[0]])),/DUPLICATE_ITEM/);
  const q=make(bindings);q.intent_hash=sha256(canonical(args));q.mode='execute';
  const opts=await setup(t),p=new FakePlatform();
  assert.equal((await runOperation(q,p,opts)).status,'verified');
  assert.equal(p.submissions,2);
  const saved=await savedRequest(opts.root,r.origin,r.account_id,{...args,mode:'execute'},day);
  assert.equal((await runOperation(saved,p,opts)).status,'verified');
  assert.equal(p.submissions,2);
  await assert.rejects(savedRequest(opts.root,r.origin,r.account_id,{...args,sop:'changed'},day),/PAYLOAD/);
  const resume={action:'resume',operation_id:q.operation_id,mode:'execute'};
  await assert.rejects(savedRequest(opts.root,{...r.origin,actor_id:'other'},r.account_id,resume,day),/ACTOR/);
  const result=await savedRequest(opts.root,{...r.origin,message_id:'continue'},r.account_id,resume,day);
  assert.equal(result.origin.message_id,r.origin.message_id);
});
test('first task requires an explicit project, scene, title and SOP',()=>{
  const day='2026-01-01',args={action:'create',template:{project_id:'1',project_name:'Example',scene:'a/b',
    collection_hours:6,delivery_hours:6,open_annotation:true},task_name:'fixture',sop:'demo'};
  assert.equal(planTemplate(args,null,day,false).spec.scene,'a/b');
  assert.throws(()=>planTemplate({...args,sop:''},null,day,false),/EXPLICIT/);
});
test('an interrupted batch reconciles without silently sending the rest',async t=>{
  const r=fixture(),s=r.items[0].spec,opts=await setup(t),p=new FakePlatform();
  const args={action:'create',copy_sop:true,mode:'execute'};
  const q=batch(args,r.origin,r.account_id,{spec:s,id:'1',date:r.business_date},
    ['a','b'].map(id=>({person:{name:id,id},device:{...s.device,id,binding_person_id:id}})),r.business_date);
  const original=p.submit.bind(p);
  p.submit=async()=>{await original();throw Error('connection lost')};
  assert.equal((await runOperation(q,p,opts)).status,'pending');
  const resume=await savedRequest(opts.root,r.origin,r.account_id,{action:'resume',operation_id:q.operation_id,mode:'execute'},r.business_date);
  assert.equal(resume.mode,'reconcile');
  assert.equal((await runOperation(resume,p,opts)).items[0].status,'verified');
  assert.equal(p.submissions,1);
});

test('only transient form changes get a second observation, never a submission',async()=>{
  const {bindForm}=await import('../form-fields.mjs');
  for(const [message,expected] of [['FIELD_NOT_UNIQUE:sop:0',2],['FORM_CHANGED_DURING_DISCOVERY',2],
                                    ['FIELD_NOT_UNIQUE:sop:2',1],['NEW_REQUIRED_FIELD:unknown',1]]){
    let calls=0;
    await assert.rejects(bindForm({evaluate:async()=>{calls++;throw Error(message)}}));
    assert.equal(calls,expected);
  }
});

test('changes in typography preserve unique semantics; conflicts stop',()=>{
  const rows=['＊任务名称：','所属项目：','采集设备 ＳＮ','采集总时长要求（小时）','交付总时长要求(小时)','描述SOP','开放标注']
    .map((label,i)=>({label,text:label,key:'k'+i}));
  assert.equal(resolveFields(rows).device,'k2');
  assert.throws(()=>resolveFields([...rows,rows[0]]),/ROW_IDENTITY_CONFLICT/);
  rows[0].text='采集设备 SN';rows.splice(2,1);
  assert.throws(()=>resolveFields(rows),/FIELD_ROLE_CONFLICT/);
});
test('historical binding is owner-only, limited to visible verified receipts',async t=>{
  const {root:home}=await setup(t),r=fixture();
  await runOperation(r,new FakePlatform(),{root:path.join(home,'state','collection-ops')});
  const dir=path.join(home,'tools','company-collection-ops');
  await fs.mkdir(dir,{recursive:true});
  await fs.writeFile(path.join(dir,'runtime.private.json'),JSON.stringify({account_id:r.account_id,owner_dm:'owner'}));
  const query=(chat_id,owner_groups)=>runQuick({args:{action:'status',history_only:true,task_id:'100'},origin:{chat_id},owner_groups},home,null);
  await assert.rejects(query('chat-a',[]),/OWNER_ONLY/);
  assert.equal((await query('owner',[])).items.length,0);
  const found=await query('owner',['chat-a']);
  assert.equal(found.items[0].person,r.items[0].spec.person.name);
  assert.equal(found.status,'history_only');
});
