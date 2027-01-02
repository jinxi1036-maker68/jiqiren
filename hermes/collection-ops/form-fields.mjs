// Label matching is independent of row position. Unknown required inputs stop
// preparation; moving or inserting optional rows cannot shift another field.
export const FIELD_LABELS = Object.freeze({
  task_name: /^任务名称\*?$/,
  project: /^所属项目\*?$/,
  device: /采集设备\s*SN/,
  collection_hours: /^采集总时长要求[（(]小时[）)]\*?$/,
  delivery_hours: /^交付总时长要求[（(]小时[）)]\*?$/,
  sop: /^(描述)?SOP\*?$/i,
  open_annotation: /^开放标注$/,
});

export function resolveFields(rows) {
  if(rows.some(r=>!r.key)||new Set(rows.map(r=>r.key)).size!==rows.length) throw new Error('ROW_IDENTITY_CONFLICT');
  const normalize = label => String(label??'').normalize('NFKC').replace(/\s/g,'').replace(/^\*/,'').replace(/[：:](\*?)$/,'$1');
  const result = {};
  for (const [key, pattern] of Object.entries(FIELD_LABELS)) {
    const candidates = rows.filter(r => pattern.test(normalize(r.label)) || (key === 'device' && /采集设备\s*SN/.test(r.text)));
    if (candidates.length !== 1) throw new Error(`FIELD_NOT_UNIQUE:${key}:${candidates.length}`);
    result[key] = candidates[0].key;
  }
  const scene=rows.filter(r=>/^采集场景\*?$/.test(normalize(r.label)));
  if(scene.length>1) throw new Error('SCENE_NOT_UNIQUE');
  if(scene.length) result.scene=scene[0].key;
  const known = new Set(Object.values(result));
  if(known.size!==Object.keys(result).length) throw new Error('FIELD_ROLE_CONFLICT');
  for (const row of rows) if (row.required && row.editable && !known.has(row.key)) throw new Error(`NEW_REQUIRED_FIELD:${row.label}`);
  return result;
}

export async function observeForm(page) {
  return page.evaluate(() => {
    const visible = e => !!e && e.getBoundingClientRect().width > 0 && getComputedStyle(e).visibility !== 'hidden';
    const dialogs = [...document.querySelectorAll('.ant-modal,.ant-drawer-open .ant-drawer-content')].filter(visible);
    if (dialogs.length !== 1) throw new Error('FORM_NOT_UNIQUE');
    const rows = [...dialogs[0].querySelectorAll('.form-row:has(> .form-label),.ant-form-item:not(:has(.collection-task-form__duration)),.assignment-field,.tag-field,.collection-task-form__duration,.collection-task-form__switch')];
    return rows.map((r, index) => {
      const label = (r.matches('.collection-task-form__duration') ? r.querySelector('input[aria-label]')?.ariaLabel :
        r.querySelector(':scope > .form-label,:scope > .ant-form-item-label,:scope > .ant-form-item-row > .ant-form-item-label,:scope > span:first-child')?.innerText.trim()) ?? '';
      return { key: `row-${index}`, label, text: r.innerText,
        required: r.className.includes('--required') || label.includes('*') || !!r.querySelector('[required],[aria-required=true],.ant-form-item-required'),
        editable: !!r.querySelector('input,textarea,select,[role=switch],[role=combobox],[contenteditable=true]'),
        // index is only an observation handle for this render, never a field
        // definition. We re-discover and mark the matching semantic row below.
      };
    });
  });
}

// A transient re-render is safe to re-observe. Do not retry a submission,
// unknown required fields or ambiguous choices.
export async function bindForm(page) {
  try { return await markFields(page); }
  catch (e) {
    if (!/^(FORM_CHANGED_DURING_DISCOVERY|FIELD_NOT_UNIQUE:[^:]+:0)$/.test(e.message)) throw e;
    await new Promise(resolve=>setTimeout(resolve,200));
    return markFields(page);
  }
}

async function markFields(page) {
  const rows = await observeForm(page);
  const fields = resolveFields(rows);
  await page.evaluate(({ rows, fields }) => {
    const visible = e => e.getBoundingClientRect().width > 0 && getComputedStyle(e).visibility !== 'hidden';
    const dialogs = [...document.querySelectorAll('.ant-modal,.ant-drawer-open .ant-drawer-content')].filter(visible);
    if(dialogs.length!==1)throw new Error('FORM_NOT_UNIQUE');
    const dialog=dialogs[0];
    for (const old of document.querySelectorAll('[data-collection-field]')) old.removeAttribute('data-collection-field');
    const current = [...dialog.querySelectorAll('.form-row:has(> .form-label),.ant-form-item:not(:has(.collection-task-form__duration)),.assignment-field,.tag-field,.collection-task-form__duration,.collection-task-form__switch')];
    if(current.length!==rows.length)throw new Error('FORM_CHANGED_DURING_DISCOVERY');
    for(const [index,row] of current.entries()){
      const needed=row.className.includes('--required') || !!row.querySelector('[required],[aria-required=true],.ant-form-item-required');
      if(needed&&!rows[index].required)throw new Error('FORM_CHANGED_DURING_DISCOVERY');
    }
    for (const [name, key] of Object.entries(fields)) {
      const observed = rows.find(r => r.key === key);
      const matches = current.filter(r => ((r.matches('.collection-task-form__duration') ? r.querySelector('input[aria-label]')?.ariaLabel :
        r.querySelector(':scope > .form-label,:scope > .ant-form-item-label,:scope > .ant-form-item-row > .ant-form-item-label,:scope > span:first-child')?.innerText.trim()) ?? '') === observed.label);
      if (matches.length !== 1) throw new Error('FORM_CHANGED_DURING_DISCOVERY');
      matches[0].setAttribute('data-collection-field', name);
    }
  }, { rows, fields });
  return { rows, fields };
}

export async function readBoundForm(page) {
  return page.evaluate(() => {
    const row = key => document.querySelector(`[data-collection-field="${key}"]`);
    const value = key => row(key)?.querySelector('input,textarea')?.value ?? '';
    const selection = key => row(key)?.querySelector('.ant-select-selection-item')?.innerText?.trim() ?? '';
    const toggle=row('open_annotation')?.querySelector('[role=switch]')?.getAttribute('aria-checked');
    if(!['true','false'].includes(toggle))throw Error('MISSING_ANNOTATION_CONTROL');
    return { task_name: value('task_name'), project_name: selection('project'), device_label: selection('device'), scene: selection('scene'),
      collection_hours: Number(value('collection_hours')), delivery_hours: Number(value('delivery_hours')),
      sop: value('sop'), open_annotation: toggle === 'true' };
  });
}
