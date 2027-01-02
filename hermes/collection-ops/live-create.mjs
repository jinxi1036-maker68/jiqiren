import {bindForm,readBoundForm} from './form-fields.mjs';
import {sha256,compareDetails,canonical} from './operations.mjs';

const site='https://ldp.lingrobotics.com';
const check=(ok,why)=>{if(!ok) throw new Error(why);};
const one=(values,why)=>{check(values.length===1,why);return values[0];};
const dayCN=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date());
const field=(k,sub)=>':is(.ant-modal,.ant-drawer-open .ant-drawer-content) [data-collection-field="'+k+'"] '+sub;
const compact=v=>v.replace(/\s+/g,'');
const unbox=(row,key)=>{check(row?.[key]!==undefined,'MISSING_COLUMN:'+key);return row[key].trim();};
const digits=v=>v.replace(/\D/g,'');
export function resolveDevice(rows,spec,phone){
  const matches=rows.filter(r=>unbox(r,'设备 ID').split('\n')[0]===spec.device.id &&
    unbox(r,'采集员').split('\n')[0]===spec.person.name && digits(unbox(r,'采集员'))===phone);
  const endpoint=unbox(one(matches,'DEVICE_BINDING_NOT_UNIQUE'),'设备 ID').split('\n')[1]?.trim();
  check(endpoint && /^[A-Za-z0-9-]+$/.test(endpoint),'ENDPOINT_SN_REQUIRED');
  if(spec.device.endpoint_sn) check(endpoint===spec.device.endpoint_sn,'DEVICE_BINDING_CHANGED');
  return endpoint;
}
export function resolveChoice(labels,person,sn,endpoint){
  return one(labels.filter(t=>t.includes('('+person+'@')&&t.includes(')'+sn+'('+endpoint+')')),'DEVICE_OPTION_NOT_UNIQUE');
}
export function candidates(rows,spec,day){
  return rows.filter(r=>unbox(r,'任务名称').split('\n')[0]===spec.task_name &&
    unbox(r,'采集设备').split('\n').includes(spec.device.id) &&
    unbox(r,'时间').replaceAll('.','-').includes('创建\n'+day)).map(r=>unbox(r,'任务ID'));
}


// A non-pi task stores one physical SN, not the transient person label that
// the edit dropdown reconstructs from the first matching device. Keep the
// verified live binding separate from the server's assignment and claim.
export function verifyDispatch(record,id,s,bound){
  check(String(record.taskId)===id && record.name===s.task_name,'DISPATCH_ID_MISMATCH');
  check(record.assignmentMode==='standard' && record.assignmentType==='device','UNEXPECTED_ASSIGNMENT');
  check(Array.isArray(record.collectorAccountIds)&&!record.collectorAccountIds.length &&
    !record.deviceGroupId,'DIRECT_ASSIGNMENT_CONFLICT');
  for(const key of ['deviceIds','deviceDisplayIds','deviceEdgeIds'])
    check(Array.isArray(record[key])&&record[key].length===1&&record[key][0]===s.device.id,'DISPATCH_SN_CONFLICT');
  check(String(record.projectId)===String(s.project.id)&&record.projectName===s.project.name,'DISPATCH_PROJECT_CONFLICT');
  const claim=record.claim;
  check(claim===null || (claim?.claimId && claim.claimedAt &&
    String(claim.userId)===String(bound.person_id) && claim.deviceSn===s.device.id),'CLAIM_PRESENT_OR_UNKNOWN_REVIEW');
  return {assignment_type:'sn',device_id:record.deviceIds[0],project_id:String(record.projectId),
    binding_person_id:bound.person_id,binding_endpoint_sn:bound.endpoint,claim_status:claim?'claimed_by_target':'unclaimed'};
}

// Read only the response to the visible task-ID search on this managed page.
// No new API call, token lookup, request replay, or network log persisted.
async function readDispatch(p,id){
  const matches=[];
  await p.cdp('Network.enable');
  try{
    await p.events();
    const since=await p.evaluate(()=>performance.now());
    await p.click('text="查询"',{label:'核实任务编号对应的实际下发记录'});
    await p.waitForFunction(({since,id})=>performance.getEntriesByType('resource').some(e=>{
      const url=new URL(e.name);
      return e.startTime>=since&&url.origin===location.origin&&url.pathname==='/api/collection-tasks'&&
        url.searchParams.get('taskName')===id;
    })&&!document.querySelector('.ant-spin-spinning'),{since,id},{timeout:12000});
    for(const e of await p.events()){
      if(e.method!=='Network.responseReceived'||e.params.response.status!==200)continue;
      const url=new URL(e.params.response.url);
      if(url.origin===site && url.pathname==='/api/collection-tasks' && url.searchParams.get('taskName')===id)
        matches.push(e.params.requestId);
    }
    const response=await p.cdp('Network.getResponseBody',{requestId:one(matches,'QUERY_RESPONSE_NOT_UNIQUE')});
    const found=[];
    function visit(x){
      if(!x||typeof x!=='object')return;
      if(String(x.taskId)===id&&Object.hasOwn(x,'assignmentType'))found.push(x);
      else for(const child of Object.values(x))visit(child);
    }
    visit(JSON.parse(response.base64Encoded?Buffer.from(response.body,'base64').toString('utf8'):response.body));
    return one(found,'DISPATCH_RECORD_NOT_UNIQUE');
  }finally{await p.cdp('Network.disable');}
}

export class LiveCreate {
  constructor(page,config){this.page=page;this.config=config;}
  async account(){
    const p=this.page;
    check(new URL(await p.url()).origin===site,'WRONG_SITE');
    const ok=await p.evaluate(acct=>[...document.querySelectorAll('a')].filter(a=>a.offsetWidth&&a.innerText.trim()===acct).length===1,this.config.account_display_name);
    check(ok,'WRONG_ACCOUNT_OR_LOGIN_REQUIRED');
  }
  async inspect(){
    const url=new URL(await this.page.url());
    check(url.origin===site && ['/data-collection','/device-management','/users','/collection-projects'].includes(url.pathname),'MANAGED_LDP_PAGE_REQUIRED');
    await this.account();
    const busy=await this.page.evaluate(()=>[...document.querySelectorAll('.ant-modal,.ant-drawer-content')].some(e=>e.offsetWidth&&e.getBoundingClientRect().left<innerWidth));
    return {busy,account_id:this.config.account_id,can_manage_tasks:true};
  }
  async table(path,placeholder,value){
    const p=this.page;
    await p.goto(site+path);
    await p.waitForFunction(()=>document.querySelector('.ant-pagination-total-text,.ldp-filter-summary__total')&&!document.querySelector('.ant-spin-spinning'),null,{timeout:14000});
    await this.account();
    if(placeholder){
      const input='input[placeholder='+JSON.stringify(placeholder)+']';
      await p.fill(input,value);
      const since=await p.evaluate(()=>performance.now());
      await p.click('text="查询"',{label:'核对后台匹配记录'});
      await p.waitForFunction(({since,value})=>performance.getEntriesByType('resource').some(e=>e.startTime>=since &&
        ['fetch','xmlhttprequest'].includes(e.initiatorType) && [...new URL(e.name).searchParams.values()].includes(value) &&
        (!e.responseStatus||e.responseStatus===200)),{since,value},{timeout:12000});
      await p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true)))));
    }
    await p.waitForFunction(()=>!document.querySelector('.ant-spin-spinning')&&!!document.querySelector('.ant-pagination-total-text,.ldp-filter-summary__total'),null,{timeout:8000});
    const view=await p.evaluate(()=>{
      const visible=e=>!!e.offsetWidth;
      const tables=[...document.querySelectorAll('table')].filter(t=>visible(t)&&t.querySelector('thead th'));
      const headers=[...new Set(tables.map(t=>JSON.stringify([...t.querySelectorAll('thead th')].map(c=>c.innerText.trim()))))];
      const cols=headers.length===1?JSON.parse(headers[0]):[];
      const rows=[...document.querySelectorAll('tr[data-row-key]')].filter(visible).map(tr=>{
        const cells=[...tr.querySelectorAll(':scope > td')];
        if(cells.length!==cols.length) throw Error('TABLE_LAYOUT_CHANGED');
        return Object.fromEntries(cells.map((c,i)=>[cols[i],c.innerText.trim()]));
      });
      const counts=[...new Set([...document.querySelectorAll('.ant-pagination-total-text,.ldp-filter-summary__total')].filter(visible).map(e=>e.innerText.match(/共\s*(\d+)/)?.[1]))];
      if(!rows.length && !document.querySelector('.ant-table-placeholder')?.innerText.includes('暂无符合筛选条件的数据'))throw Error('EMPTY_STATE_UNCONFIRMED');
      return {rows,total:counts.length===1?Number(counts[0]):-1};
    });
    check(view.total===view.rows.length,'INCOMPLETE_QUERY:'+path);
    return view.rows;
  }
  async binding(s){
    const cached=this.justResolved;
    this.justResolved=null;
    let subject;
    if(cached&&cached.id===s.person.id&&cached.name===s.person.name&&cached.sn===s.device.id&&cached.endpoint===s.device.endpoint_sn){
      // Just fetched on this page under the same account lock. Consume once.
      subject={person_id:cached.id,endpoint:cached.endpoint};
    }else{
      subject=await this.resolveSubject(s);
    }
    const projects=await this.table('/collection-projects');
    const project=one(projects.filter(v=>unbox(v,'项目名称').split('\n')[0]===s.project.name&&
      unbox(v,'项目状态')==='进行中'),'PROJECT_NOT_UNIQUE');
    check(unbox(project,'项目ID')===String(s.project.id),'PROJECT_ID_MISMATCH');
    this.bound={...subject,project_id:unbox(project,'项目ID')};
  }
  async resolveSubject(s){
    const users=await this.table('/users','请输入姓名',s.person.name);
    const u=one(users.filter(r=>unbox(r,'ID')===String(s.person.id)&&unbox(r,'姓名')===s.person.name&&
      unbox(r,'角色').includes('采集员')&&unbox(r,'状态')==='启用'),'PERSON_NOT_UNIQUE_OR_DISABLED');
    const phone=digits(unbox(u,'手机号'));check(phone.length===11,'MISSING_ACCOUNT_MATCH');
    const devices=await this.table('/device-management','设备 ID / 端侧 SN',s.device.id);
    const endpoint=resolveDevice(devices,s,phone);
    return {person_id:unbox(u,'ID'),endpoint};
  }
  async search(s,day){
    const rows=await this.table('/data-collection','请输入任务名称或ID',s.task_name);
    return candidates(rows,s,day);
  }
  async select(key,label){
    const p=this.page;
    await p.waitForFunction(t=>[...document.querySelectorAll('.ant-select-item-option')].some(e=>e.offsetWidth&&e.innerText.trim()===t),label,{timeout:7000});
    await p.evaluate(t=>{
      const opts=[...document.querySelectorAll('.ant-select-item-option')].filter(e=>e.offsetWidth&&e.innerText.trim()===t);
      if(opts.length!==1||opts[0].classList.contains('ant-select-item-option-disabled'))throw Error('OPTION_CHANGED');
      opts[0].click();
    },label);
    await p.waitForFunction(({k,t})=>document.querySelector('[data-collection-field="'+k+'"] .ant-select-selection-item')?.innerText.trim()===t,{k:key,t:label},{timeout:6000});
  }
  async scene(scene){
    const p=this.page;
    const parts=scene.split('/').map(s=>s.trim());check(parts.length===2&&parts.every(Boolean),'INDUSTRY_AND_VENUE_REQUIRED');
    await p.click(field('scene','.ant-select-selector'),{label:'按行业选择场景'});
    await p.waitForFunction(v=>[...document.querySelectorAll('.ant-select-tree-treenode')].some(e=>e.offsetWidth&&e.innerText===v),parts[0]);
    await p.evaluate(v=>{
      const group=[...document.querySelectorAll('.ant-select-tree-treenode')].filter(e=>e.offsetWidth&&e.innerText===v);
      if(group.length!==1)throw Error('INDUSTRY_NOT_UNIQUE');
      if(group[0].classList.contains('ant-select-tree-treenode-switcher-close'))group[0].querySelector('.ant-select-tree-switcher').click();
    },parts[0]);
    await p.waitForFunction(v=>[...document.querySelectorAll('.ant-select-tree-title')].some(e=>e.offsetWidth&&e.innerText===v),parts[1],{timeout:5000});
    await p.evaluate(v=>{
      const nodes=[...document.querySelectorAll('.ant-select-tree-title')].filter(e=>e.offsetWidth&&e.innerText===v);
      if(nodes.length!==1)throw Error('VENUE_NOT_UNIQUE');
      nodes[0].click();
    },parts[1]);
    await p.waitForFunction(v=>document.querySelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) .tag-field--required .ant-select-selection-item')?.innerText.replace(/\s/g,'')===v,compact(scene),{timeout:5000});
  }
  normalize(form,day,s){
    const label=form.device_label;
    const exact=label.includes(')'+s.device.id+'('+this.bound.endpoint+')')&&label.includes('('+s.person.name+'@');
    return {task_name:form.task_name,project_id:this.bound.project_id,project_name:form.project_name,
      person_id:exact?this.bound.person_id:null, device_id:exact?s.device.id:null,endpoint_sn:exact?this.bound.endpoint:null,
      scene:form.scene,collection_hours:form.collection_hours,delivery_hours:form.delivery_hours,
      open_annotation:form.open_annotation,sop_sha256:sha256(form.sop),business_date:day,claim_status:'not_verified'};
  }
  async prepareEdit(request,item){
    const p=this.page, s=item.spec;
    check(this.config.autosave_verified===false&&this.config.autosave_evidence,'AUTOSAVE_NOT_ESTABLISHED_READ_ONLY');
    check(this.ownsDialog&&this.before&&this.before.task_id===String(item.target_task_id),'EDIT_RELOAD_REQUIRED');
    check(request.mode!=='execute'||this.config.sop_edit_verified===true,'SOP_EDIT_PREVIEW_ONLY');
    check(request.business_date===dayCN()&&this.before.business_date===request.business_date,'EDIT_SAME_DAY_ONLY');
    check(this.before.claim_status==='unclaimed','ALREADY_CLAIMED_REVIEW_BEFORE_EDIT');
    check(item.expected_current.sop_sha256===this.before.sop_sha256&&this.before.assignment_type==='sn','ORIGINAL_SOP_REQUIRED');
    const checks=compareDetails(this.before,s,request);
    delete checks.sop_sha256;
    check(Object.values(checks).every(Boolean),'ONLY_SOP_MAY_CHANGE');
    check(!this.config.edit_disabled,'EDIT_DISABLED');
    check(s.sop.text.trim()!==this.before.observed.sop.trim(),'ALREADY_MATCHES_DO_NOT_SUBMIT');
    this.since=await p.evaluate(()=>performance.now());
    await p.fill(field('sop','textarea'),s.sop.text);
    await p.press(field('sop','textarea'),'Tab');
    await bindForm(p);
    const form=await readBoundForm(p);
    const details=this.editDetails(form);
    return {autosave:false,details,observed:form,existing_task_ids:[this.before.task_id]};
  }
  editDetails(form){
    const {sop,...rest}=form;
    const {sop:old,...original}=this.before.observed;
    check(JSON.stringify(rest)===JSON.stringify(original),'OTHER_FIELDS_CHANGED');
    return {...this.before,sop_sha256:sha256(sop),observed:form};
  }
  async concurrentRead(id,request,item){
    // Keep the editable draft in its own tab while reading the latest saved version.
    const p=await this.task.newPage();
    try{
      const other=new LiveCreate(p,this.config);
      other.bound=this.bound;
      const current=await other.read(id,request,item,'concurrency');
      check(other.snapshot===this.snapshot,'CONCURRENT_CHANGE_RECONFIRM');
      return current;
    }finally{await p.close();}
  }
  async prepare(request,item){
    if(item.action==='edit')return this.prepareEdit(request,item);
    const s=item.spec,p=this.page;
    check(item.action==='create','EDIT_REQUIRES_SEPARATE_VERIFICATION');
    check(this.config.autosave_verified===false && this.config.autosave_evidence,'AUTOSAVE_NOT_ESTABLISHED_READ_ONLY');
    check(request.business_date===dayCN(),'CHECK_BUSINESS_DATE');
    check(request.mode!=='execute'||this.config.write_adapter_status==='verified_create_sn_v1','PREVIEW_ONLY');
    check(typeof s.scene==='string'&&s.scene,'SCENE_REQUIRED');
    await this.binding(s);
    const baseline=await this.search(s,request.business_date);
    check(!baseline.length||(request.batch_intent==='再建一批'&&request.authorization?.evidence),'SAME_DAY_MATCH_RECONCILE_FIRST');
    await p.click('text="新建任务"',{label:'打开单条任务表单'});
    await p.waitForSelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content)',{state:'visible'});this.ownsDialog=true;
    check(await p.evaluate(()=>document.querySelector('.ant-modal-title,.ant-drawer-open .ant-drawer-title')?.innerText.trim()==='新建任务'),'NOT_CREATE_DIALOG');
    this.since=await p.evaluate(()=>performance.now());
    await bindForm(p);
    await p.fill(field('task_name','input'),s.task_name);
    await p.click(field('project','.ant-select-selector'),{label:'按项目全名核对选择'});
    await this.select('project',s.project.name);
    await bindForm(p);
    await this.scene(s.scene);
    await bindForm(p);
    await p.click(field('device','.ant-select-selector'),{label:'按绑定端侧编号查设备'});
    const query=this.bound.endpoint.split('-').at(-1);
    await p.fill(field('device','input[role=combobox]'),query);
    await p.waitForFunction(({sn,p})=>[...document.querySelectorAll('.ant-select-item-option')].some(e=>e.offsetWidth&&e.innerText.includes(sn)&&e.innerText.includes(p)),{sn:this.bound.endpoint,p:s.person.name},{timeout:8000});
    const labels=await p.evaluate(()=>[...document.querySelectorAll('.ant-select-item-option')].filter(e=>e.offsetWidth).map(e=>e.innerText.trim()));
    await this.select('device',resolveChoice(labels,s.person.name,s.device.id,this.bound.endpoint));
    await bindForm(p);
    for(const k of ['collection_hours','delivery_hours']){
      await p.fill(field(k,'input'),String(s[k]));
      await p.press(field(k,'input'),'Tab');
    }
    await p.fill(field('sop','textarea'),s.sop.text);
    const initial=await readBoundForm(p);
    check(typeof initial.open_annotation==='boolean','MISSING_ANNOTATION_CONTROL');
    if(initial.open_annotation!==s.open_annotation)await p.click(field('open_annotation','[role=switch]'),{label:'按明确要求调整标注'});
    await bindForm(p);
    const form=await readBoundForm(p);
    const details=this.normalize(form,dayCN(),s);
    this.baseline=baseline;
    return {autosave:false,details,existing_task_ids:baseline,observed:form};
  }
  async discard(){
    if(!this.ownsDialog)return;
    await this.page.click(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) button[aria-label="Close"]',{label:'关闭表单不提交'});
    await this.page.waitForFunction(()=>!document.querySelector('.ant-drawer-open,.ant-modal')||
      [...document.querySelectorAll('.ant-modal')].some(e=>e.innerText.includes('放弃未保存的修改？')),null,{timeout:6000});
    const discard=await this.page.evaluate(()=>{
      const dialog=[...document.querySelectorAll('.ant-modal')].filter(e=>e.offsetWidth&&e.innerText.includes('放弃未保存的修改？'));
      if(!dialog.length)return false;
      const buttons=[...dialog[0].querySelectorAll('button')].filter(e=>e.offsetWidth&&e.innerText.trim()==='放弃修改');
      if(dialog.length!==1||buttons.length!==1)throw Error('AMBIGUOUS_DISCARD');
      return true;
    });
    if(discard)await this.page.click('loc=role:button[name="放弃修改"]',{label:'丢弃本轮预检内容'});
    await this.page.waitForSelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content)',{state:'hidden'});this.ownsDialog=false;
  }
  async submit(request,item){
    const p=this.page;
    check(this.ownsDialog&&this.config.write_adapter_status==='verified_create_sn_v1','PREVIEW_ONLY');
    const edit=item.action==='edit';
    check(!edit||this.config.sop_edit_verified===true,'SOP_EDIT_PREVIEW_ONLY');
    check(request.mode==='execute'&&(item.action==='create'||edit)&&request.business_date===dayCN(),'EXECUTE_TODAY_ONLY');
    await this.account();
    await bindForm(p);
    const form=await readBoundForm(p);
    const details=edit?this.editDetails(form):this.normalize(form,dayCN(),item.spec);
    check(Object.values(compareDetails(details,item.spec,request)).every(Boolean),'FINAL_FORM_CHANGED');
    const expected=await p.evaluate(edit=>document.querySelector('.ant-drawer-open .collection-task-form')?(edit?'保存':'创建'):'确定',edit);
    check(await p.evaluate(({since,title,expected})=>!performance.getEntriesByType('resource').some(e=>e.startTime>=since&&new URL(e.name).pathname.startsWith('/api/collection-tasks')) &&
      document.querySelector('.ant-modal-title,.ant-drawer-open .ant-drawer-title')?.innerText.trim()===title&&
      [...document.querySelectorAll(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) button.ant-btn-primary')].filter(e=>e.offsetWidth&&!e.disabled).map(e=>e.innerText.replace(/\s/g,'')).join('|')===expected,{since:this.since,expected,title:edit?'编辑任务':'新建任务'}),'FORM_OR_SUBMISSION_STATE_CHANGED');
    this.ownsDialog=false;
    // Exactly one native DOM activation. A browser driver's retry on detachment can duplicate a write.
    await p.evaluate(expected=>{
      const b=[...document.querySelectorAll(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) button.ant-btn-primary')].filter(e=>e.offsetWidth&&!e.disabled);
      if(b.length!==1||b[0].innerText.replace(/\s/g,'')!==expected)throw Error('CONFIRM_CHANGED');
      b[0].click();
    },expected);
    await p.waitForSelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content)',{state:'hidden',timeout:12000});
    return {click_dispatched:true,outcome:'unverified'};
  }
  async lookup(request,item,record){
    if(item.action==='edit')return {task_ids:[String(item.target_task_id)],complete:true};
    check(item.action==='create','EDIT_REQUIRES_SEPARATE_VERIFICATION');
    const ids=await this.search(item.spec,request.business_date);
    return {task_ids:ids.filter(id=>!(record.baseline_task_ids??[]).includes(id)),complete:true,absence_confirmed:false};
  }
  async read(id,request,item,phase='final'){
    if(phase==='concurrency'&&this.ownsDialog)return this.concurrentRead(id,request,item);
    const p=this.page,s=item.spec;
    check(/^\d+$/.test(id),'TASK_ID_REQUIRED');
    if(phase!=='concurrency')await this.binding(s);
    const rows=await this.table('/data-collection','请输入任务名称或ID',id);
    const row=one(rows.filter(r=>r['任务ID']===id),'READBACK_ID_NOT_UNIQUE');
    const date=unbox(row,'时间').match(/创建\s*(\d{4}\.\d{2}\.\d{2})/)?.[1]?.replaceAll('.','-');
    check(unbox(row,'采集设备').split('\n').includes(s.device.id),'ROW_SN_MISMATCH');
    const raw=/^pi/i.test(s.device.id)?null:await readDispatch(p,id);
    const dispatch=raw?verifyDispatch(raw,id,s,this.bound):null;
    if(raw)this.snapshot=sha256(canonical(raw));
    await p.click('tr[data-row-key="'+id+'"] button[aria-label="编辑"]',{label:'只读回查该编号的任务字段'});
    await p.waitForSelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content)',{state:'visible'});this.ownsDialog=true;
    try{
      await p.waitForFunction(sn=>document.querySelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) .assignment-field .ant-select-selection-item')?.innerText.includes(')'+sn+'(')&&document.querySelector(':is(.ant-modal,.ant-drawer-open .ant-drawer-content) textarea')?.value,s.device.id,{timeout:8000});
      check(await p.evaluate(()=>document.querySelector('.ant-modal-title,.ant-drawer-open .ant-drawer-title')?.innerText.trim()==='编辑任务'),'NOT_EDIT_DIALOG');
      await bindForm(p);
      const form=await readBoundForm(p);
      if(dispatch){
        check(form.device_label.includes(')'+dispatch.device_id+'('),'EDIT_LABEL_DIFFERENT_SN');
        const {person_id,endpoint_sn,...details}=this.normalize(form,date,s);
        const actual={task_id:unbox(row,'任务ID'),...details,...dispatch,observed:form,
          label_matches_binding:Boolean(person_id&&endpoint_sn)};
        if(phase==='before')this.before=actual;
        return actual;
      }
      return {task_id:unbox(row,'任务ID'),...this.normalize(form,date,s),observed:form};
    }finally{if(phase!=='before'||!this.before)await this.discard();}
  }
}
