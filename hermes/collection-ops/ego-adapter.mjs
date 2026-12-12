import { bindForm, readBoundForm } from './form-fields.mjs';
import { sha256 } from './operations.mjs';

const css = selector => `loc=css:${selector}`;
const field = (key, child) => css(`[data-collection-field="${key}"] ${child}`);

export class EgoAdapter {
  constructor(page, config) { this.page = page; this.config = config; this.projects = new Map(); }
  async inspect(request) {
    const url = await this.page.url();
    if (!url.startsWith('https://ldp.lingrobotics.com/') || url.includes('/login')) throw new Error('LOGIN_REQUIRED');
    const observed = await this.page.evaluate(() => ({
      // Read only visible account text; do not read cookies or localStorage.
      accounts: [...document.querySelectorAll('a')].filter(a => a.getBoundingClientRect().width > 0).map(a => a.innerText.trim()),
      can_manage_tasks: [...document.querySelectorAll('button')].some(b => b.innerText.trim() === '新建任务'),
      dialogs: [...document.querySelectorAll('.ant-modal')].filter(e => e.getBoundingClientRect().width > 0).length,
    }));
    const matches = observed.accounts.filter(x => x === this.config.account_display_name);
    return { account_id: matches.length === 1 ? this.config.account_id : null,
      identity_basis: 'visible account name; not an API user-id assertion',
      can_manage_tasks: observed.can_manage_tasks, busy: observed.dialogs > 0 && !this.ownsDialog };
  }
  async button(text) {
    // Snapshot refs and exact text avoid icon+text accessible-name ambiguity.
    const matches = await this.page.evaluate(value => [...document.querySelectorAll('button')]
      .filter(e => e.getBoundingClientRect().width > 0 && e.innerText.replace(/\s/g, '') === value.replace(/\s/g, ''))
      .map(e => ({ className: e.className, text: e.innerText })), text);
    if (matches.length !== 1) throw new Error(`BUTTON_NOT_UNIQUE:${text}`);
    await this.page.click(`text=${JSON.stringify(matches[0].text)}`);
  }
  async choose(key, expected, search) {
    await bindForm(this.page);
    await this.page.click(field(key, '.ant-select-selector'));
    if (search) await this.page.fill(field(key, 'input[role="combobox"]'), search);
    await this.page.waitForFunction(value => [...document.querySelectorAll('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')]
      .some(e => e.innerText.trim() === value), expected, { timeout:8000 });
    const option = await this.page.evaluate(value => {
      const visible = [...document.querySelectorAll('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')].filter(e => e.innerText.trim() === value);
      const accessible = [...document.querySelectorAll('[role="option"]')].filter(e => e.getAttribute('aria-label') === value);
      return { count:visible.length, id:accessible.length === 1 ? accessible[0].textContent.trim() : null };
    }, expected);
    if (option.count !== 1) throw new Error('OPTION_NOT_UNIQUE');
    // title comes from the just-observed exact option, never a positional index.
    await this.page.click(css(`.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option[title=${JSON.stringify(expected)}]`));
    if (key === 'project' && option.id) this.projects.set(expected, option.id);
    return option;
  }
  async prepare(request, item) {
    if (this.config.autosave_verified !== false || !this.config.autosave_evidence)
      throw new Error('AUTOSAVE_NOT_ESTABLISHED_READ_ONLY');
    if (request.mode === 'execute' && this.config.write_adapter_status !== 'verified')
      throw new Error('LIVE_CONTRACT_PENDING_OBSERVATION');
    if (item.action === 'edit') {
      await this.openTask(item.target_task_id, 'edit');
    } else {
      await this.button('新建任务');
      await this.page.waitForSelector(css('.ant-modal'), {state:'visible'});
      this.ownsDialog = true;
    }
    // Form no-autosave behavior must be established on this deployed layout;
    // never infer it merely because a save button exists.

    await bindForm(this.page);
    await this.page.fill(field('task_name', 'input'), item.spec.task_name);
    await this.choose('project', item.spec.project.name);
    await this.choose('device', item.spec.device.label, item.spec.device.id);
    await bindForm(this.page);
    for (const key of ['collection_hours', 'delivery_hours']) await this.page.fill(field(key, 'input'), String(item.spec[key]));
    await this.page.fill(field('sop', 'textarea'), item.spec.sop.text);
    const before = await readBoundForm(this.page);
    if (before.open_annotation !== item.spec.open_annotation) await this.page.click(field('open_annotation', '[role="switch"]'));
    const form = await readBoundForm(this.page);
    return { autosave:false, details:this.normalize(form), observed:form,
      existing_task_ids: item.action === 'create' ? await this.listCandidateIds(item.spec.task_name) : [String(item.target_task_id)] };
  }
  normalize(form) {
    // A missing platform field stays missing. In particular, the new SN/claim
    // UI does not prove the intended worker has claimed a task.
    return { task_name:form.task_name, project_id:this.projects.get(form.project_name) ?? null,
      project_name:form.project_name, device_id:form.device_label,
      person_id:null, business_date:null, collection_hours:form.collection_hours,
      delivery_hours:form.delivery_hours, open_annotation:form.open_annotation, sop_sha256:sha256(form.sop) };
  }
  async discard() {
    if (!this.ownsDialog) return;
    await this.page.click(css('.ant-modal button[aria-label="Close"]'));
    await this.page.waitForSelector(css('.ant-modal'), {state:'hidden'});
    this.ownsDialog = false;
  }
  async submit() {
    if (!this.ownsDialog) throw new Error('NO_OWNED_PREPARED_DIALOG');
    if (this.config.write_adapter_status !== 'verified') throw new Error('LIVE_CONTRACT_PENDING_OBSERVATION');
    const button = css('.ant-modal button.ant-btn-primary');
    const controls = await this.page.evaluate(() => [...document.querySelectorAll('.ant-modal button.ant-btn-primary')]
      .filter(e=>e.getBoundingClientRect().width && !e.disabled).map(e=>e.innerText.replace(/\s/g,'')));
    if(controls.length!==1 || !['确定','提交','创建','保存'].includes(controls[0])) throw new Error('SUBMIT_NOT_UNIQUE');
    await this.page.click(button); // exactly once; timeout is an unknown result
    this.ownsDialog = false;
    return { click_dispatched:true, outcome:'unverified' };
  }
  async listCandidateIds(name) {
    // Only visible, observed rows. A partial page is never proof of absence.
    return this.page.evaluate(value => [...document.querySelectorAll('tr[data-row-key]')].filter(r => [...r.querySelectorAll('button')].some(b => b.innerText.trim() === value))
      .map(r => r.getAttribute('data-row-key')), name);
  }
  async lookup(request, item, record) {
    if (item.action === 'edit') return {task_ids:[String(item.target_task_id)], complete:true};
    const candidates = await this.listCandidateIds(item.spec.task_name);
    return {task_ids:candidates.filter(id => !(record.baseline_task_ids ?? []).includes(id)), complete:false, absence_confirmed:false,
      reason:'Visible page only; absence requires explicit complete UI reconciliation'};
  }
  async openTask(id, action = 'detail') {
    if (this.ownsDialog) throw new Error('SEPARATE_READ_VIEW_REQUIRED_FOR_EDIT_CONCURRENCY_CHECK');
    const row = await this.page.evaluate(taskId => {
      const rows=[...document.querySelectorAll('tr[data-row-key]')].filter(e=>e.getAttribute('data-row-key')===taskId && e.getBoundingClientRect().width>0);
      return { count:rows.length };
    }, String(id));
    if (row.count !== 1) throw new Error('TASK_NOT_VISIBLE_QUERY_BY_ID_FIRST');
    const selector = `tr[data-row-key=${JSON.stringify(String(id))}]`;
    if (action === 'edit') await this.page.click(css(`${selector} button[aria-label="编辑"]`));
    else {
      // The task-name button is the one button without an aria-label in the
      // name cell; this must still resolve uniquely on the current page.
      const buttons=await this.page.evaluate(s=>[...document.querySelector(s).querySelectorAll('button')].filter(b=>!b.getAttribute('aria-label')&&b.innerText.trim()).map(b=>b.innerText.trim()),selector);
      if(buttons.length!==1) throw new Error('DETAIL_LINK_NOT_UNIQUE');
      await this.page.click(css(`${selector} button:text-is(${JSON.stringify(buttons[0])})`));
    }
    await this.page.waitForSelector(css('.ant-modal'), {state:'visible'});this.ownsDialog=true;
  }
  async read(id) {
    await this.openTask(id);
    try {
      await bindForm(this.page);
      const details=this.normalize(await readBoundForm(this.page));
      return {task_id:String(id),...details};
    } finally { await this.discard(); }
  }
}

export async function existingEgoAdapter(runtime, config) {
  const spaces=await runtime.listTaskSpaces();
  const entry=spaces.find(s=>s.id===config.space_id);
  if(entry && entry.ownership!=='agent') throw new Error('BROWSER_BUSY_WAIT_DO_NOT_BYPASS');
  // IDs can disappear after a browser restart. Reconnect only to an explicitly
  // authorized replacement. Never open a new space, claim tabs or switch users.
  const approved = entry ? [entry] : spaces.filter(s=>s.ownership==='agent' &&
    config.approved_replacement_spaces?.includes(s.id));
  if(approved.length!==1) throw new Error('BROWSER_BUSY_OR_UNAVAILABLE_WAIT_DO_NOT_CREATE_SPACE');
  const task=await runtime.taskSpace(approved[0].id);
  const pages=await task.pages();
  const managed=pages.filter(p=>p.label===config.page_label);
  if(managed.length!==1) throw new Error('MANAGED_PAGE_REQUIRED_DO_NOT_ADOPT_USER_PAGE');
  return new EgoAdapter(managed[0],config);
}
