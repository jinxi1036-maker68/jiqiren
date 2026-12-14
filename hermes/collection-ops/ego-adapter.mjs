import {LiveCreate} from './live-create.mjs';
export {LiveCreate as EgoAdapter};

// Resolve the authorized name on each invocation. Numeric IDs are ephemeral.
// No claim/takeover, fallback space, or user tab, even if the label matches.
export async function existingEgoAdapter(runtime,config) {
  const spaces=await runtime.listTaskSpaces();
  const name=config.space_name;
  const named=spaces.filter(s=>name && s.name===name);
  if(!name || named.length>1 || named.some(s=>s.ownership!=='agent'))
    throw Error('BROWSER_BUSY_OR_UNAVAILABLE_WAIT');
  const fresh=!named.length;
  if(fresh && !(config.reopen_closed_space===true && runtime.createTaskSpace))
    throw Error('BROWSER_BUSY_OR_UNAVAILABLE_WAIT');
  const task=fresh?await runtime.createTaskSpace(name):await runtime.useTaskSpace(name);
  if(task.name!==name||task.ownership!=='agent')throw Error('BROWSER_BUSY_WAIT_DO_NOT_BYPASS');
  const tabs=await task.tabs();
  const managed=tabs.filter(t=>t.openedBy==='agent'&&t.label===(fresh?'p1':config.page_label));
  if(managed.length!==1 || tabs.length!==1)throw Error('MANAGED_PAGE_REQUIRED_DO_NOT_ADOPT_USER_PAGE');
  const page=task.page(managed[0].label);
  if(fresh){
    await page.goto('https://ldp.lingrobotics.com/data-collection');
    await page.waitForSelector('input[placeholder="请输入任务名称或ID"]',{timeout:14000});
  }
  const live=new LiveCreate(page,config);
  live.task=task;
  return live;
}
