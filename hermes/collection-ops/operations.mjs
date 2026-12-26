import { createHash, randomUUID } from 'node:crypto';
import * as fs from 'node:fs/promises';
import path from 'node:path';

export const sha256 = value => createHash('sha256').update(String(value)).digest('hex');
export const canonical = value => JSON.stringify(value, (_, v) => v && typeof v === 'object' && !Array.isArray(v)
  ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b))) : v);
const required = (v, code) => { if (!v) throw new Error(code); };
const clone = v => JSON.parse(JSON.stringify(v));
const safeId = v => typeof v === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(v);

export function validateRequest(input) {
  const r = clone(input);
  required(r.schema_version === 1 && safeId(r.operation_id), 'INVALID_OPERATION');
  required(r.origin?.message_id && r.origin?.actor_id && r.origin?.chat_id, 'ORIGIN_REQUIRED');
  required(r.account_id && /^\d{4}-\d{2}-\d{2}$/.test(r.business_date), 'ACCOUNT_AND_EXPLICIT_DATE_REQUIRED');
  required(Array.isArray(r.items) && r.items.length > 0, 'ITEMS_REQUIRED');
  r.mode ??= 'preview';
  required(['preview', 'execute', 'reconcile'].includes(r.mode), 'INVALID_MODE');
  const ids = new Set(), specs = new Set();
  for (const item of r.items) {
    required(safeId(item.item_id) && !ids.has(item.item_id), 'UNIQUE_ITEM_ID_REQUIRED');
    ids.add(item.item_id);
    required(['create', 'edit', 'draft_sop'].includes(item.action), 'INVALID_ACTION');
    required(item.spec?.sop?.version && typeof item.spec.sop.text === 'string' && item.spec.sop.text.trim(), 'SOP_REQUIRED');
    required(item.spec.sop.sha256 === sha256(item.spec.sop.text), 'SOP_HASH_MISMATCH');
    required(['future_only', 'specified_tasks', 'draft_only'].includes(item.spec.sop.scope), 'SOP_SCOPE_REQUIRED');
    if (item.action === 'draft_sop') continue;
    required(item.spec.sop.scope !== 'draft_only', 'DRAFT_SOP_CANNOT_WRITE_TASK');
    required(item.action !== 'edit' || item.spec.sop.scope === 'specified_tasks', 'FUTURE_SOP_CANNOT_EDIT');
    const s = item.spec;
    const key = canonical([item.action, item.target_task_id ?? null, s.task_name, s.person?.id, s.project?.id,
      s.device?.id, s.sop.sha256, s.collection_hours, s.delivery_hours, s.open_annotation]);
    required(!specs.has(key), 'DUPLICATE_ITEM_IN_BATCH');
    specs.add(key);
    required(s.task_name && [...s.task_name].length <= 20, 'TASK_NAME_REQUIRED_MAX_20');
    required(s.project?.id && s.project?.name && s.person?.id && s.person?.name && s.device?.id && s.device?.label, 'EXACT_IDENTITIES_REQUIRED');
    required(s.device.binding_person_id && s.device.binding_evidence && s.device.valid_on === r.business_date, 'DATED_DEVICE_BINDING_REQUIRED');
    required(s.device.binding_person_id === s.person.id || (s.device.exception?.evidence && s.device.exception?.authorized_by), 'SHARED_DEVICE_EXCEPTION_REQUIRED');
    for (const key of ['collection_hours', 'delivery_hours']) {
      required(typeof s[key] === 'number' && Number.isFinite(s[key]) && s[key] > 0, 'POSITIVE_HOURS_REQUIRED');
    }
    required(typeof s.open_annotation === 'boolean', 'ANNOTATION_VALUE_REQUIRED');
    if (item.action === 'edit') {
      required(item.target_task_id && item.expected_current, 'EDIT_REQUIRES_TARGET_AND_EXPECTED_VALUES');
      required(!(r.exclude_task_ids ?? []).map(String).includes(String(item.target_task_id)), 'EXCLUDED_TASK');
      required(Object.keys(item.expected_current).length > 0, 'EDIT_SNAPSHOT_REQUIRED');
    }
    if (r.mode === 'execute') {
      required(r.authorization?.evidence && r.authorization?.actor_id === r.origin.actor_id &&
        r.authorization?.actions?.includes(item.action), 'EXISTING_AUTHORIZATION_EVIDENCE_REQUIRED');
    }
  }
  return r;
}

// Execution mode can change after a preview; business identity/payload cannot.
export function identityPayload(r) {
  const { mode, ...payload } = r;
  return payload;
}

async function atomicJson(file, value) {
  await fs.mkdir(path.dirname(file), { recursive: true });
  const temporary = `${file}.${randomUUID()}.tmp`;
  const handle = await fs.open(temporary, 'wx');
  try { await handle.writeFile(JSON.stringify(value, null, 2)); await handle.sync(); }
  finally { await handle.close(); }
  await fs.rename(temporary, file);
}

async function readJson(file) {
  try { return JSON.parse(await fs.readFile(file, 'utf8')); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
}

export async function acquireAccountLock(root, account) {
  const lock = path.join(root, 'locks', sha256(account));
  await fs.mkdir(path.dirname(lock), { recursive: true });
  try { await fs.mkdir(lock); }
  catch (e) {
    if (e.code !== 'EEXIST') throw e;
    // No TTL steal: a slow browser turn or a live user must never be bypassed.
    throw new Error('ACCOUNT_BUSY_OR_STALE_LOCK_REQUIRES_RECONCILIATION');
  }
  try { await atomicJson(path.join(lock, 'owner.json'), { pid: process.pid, at: new Date().toISOString() }); }
  catch (e) { await fs.rm(lock, { recursive: true }); throw e; }
  return async () => fs.rm(lock, { recursive: true });
}

export async function recoverAccountLock(root, account) {
  const lock = path.join(root, 'locks', sha256(account));
  const owner = await readJson(path.join(lock, 'owner.json'));
  required(owner && Number.isInteger(owner.pid), 'LOCK_OWNER_UNKNOWN_DO_NOT_STEAL');
  try { process.kill(owner.pid, 0); throw new Error('LOCK_OWNER_STILL_ALIVE'); }
  catch (e) { if (e.code !== 'ESRCH') throw e; }
  // Process death is established, not inferred from a timeout. The operation
  // file remains untouched: subsequent execution must reconcile submissions.
  await fs.rm(lock, {recursive:true});
  return {recovered:true, next_action:'reconcile_existing_operation'};
}

export function compareDetails(actual, spec, request) {
  const checks = {};
  const wanted = {
    task_name: spec.task_name, project_id: String(spec.project.id), project_name: spec.project.name,
    person_id: String(spec.device.binding_person_id), device_id: String(spec.device.id),
    business_date: request.business_date, collection_hours: spec.collection_hours,
    delivery_hours: spec.delivery_hours, open_annotation: spec.open_annotation,
    sop_sha256: spec.sop.sha256,
  };
  if(spec.scene) wanted.scene=spec.scene;
  if(spec.device.endpoint_sn) wanted.endpoint_sn=spec.device.endpoint_sn;
  if(actual?.assignment_type==='sn'){
    wanted.binding_person_id=wanted.person_id;
    delete wanted.person_id;
    if(spec.device.endpoint_sn){
      wanted.binding_endpoint_sn=spec.device.endpoint_sn;
      delete wanted.endpoint_sn;
    }
    wanted.claim_status=actual.claim_status==='claimed_by_target'?'claimed_by_target':'unclaimed';
  }
  for (const [k, v] of Object.entries(wanted)) checks[k] = actual?.[k] === v;
  return checks;
}

function all(checks) { return Object.values(checks).every(v => v === true); }

export async function runOperation(input, adapter, { root, now = () => new Date(), maxReadAttempts = 3, sleep = ms => new Promise(r => setTimeout(r, ms)) } = {}) {
  required(path.isAbsolute(root ?? ''), 'PRIVATE_ABSOLUTE_STATE_ROOT_REQUIRED');
  const account = typeof input.resolve === 'function' ? input.account_id : validateRequest(input).account_id;
  required(account,'ACCOUNT_REQUIRED');
  const release = await acquireAccountLock(root, account);
  try {
    const request = validateRequest(typeof input.resolve === 'function' ? await input.resolve() : input);
    required(request.account_id === account, 'WRONG_ACCOUNT_OR_ROLE');
    return await runLocked(request,adapter,{root,now,maxReadAttempts,sleep});
  } finally {await release();}
}

async function runLocked(request,adapter,{root,now,maxReadAttempts,sleep}) {
  const file = path.join(root, 'operations', `${request.operation_id}.private.json`);
  let state;
  const save = async () => { state.updated_at = now().toISOString(); await atomicJson(file, state); };
  const evidence = async (name, value) => {
    const location = path.join(root, 'evidence', request.operation_id, `${name}-${randomUUID()}.private.json`);
    await atomicJson(location, value);
    return location;
  };
  const read = async callback => {
    for (let n = 0; ; n++) {
      try { return await callback(); }
      catch (e) {
        if (e.status === 429) {
          const seconds = Number(e.retryAfter);
          const date = Date.parse(e.retryAfter);
          const delay = Number.isFinite(seconds) && seconds >= 0 ? seconds * 1000 : Number.isFinite(date) ? Math.max(0, date - now()) : 300000;
          state.retry_at = new Date(+now() + delay).toISOString();
          throw e; // Persist wait; do not tie up the browser or hammer the service.
        }
        if (!e.retryable || n + 1 >= maxReadAttempts) throw e;
        await sleep(Math.min(1000 * 2 ** n, 4000));
      }
    }
  };
  const verify = async (item, record, taskId) => {
    const actual = await read(() => adapter.read(String(taskId), request, item));
    record.evidence_path = await evidence(item.item_id, actual);
    record.task_id = String(taskId);
    if(actual?.assignment_type) record.assignment_type=actual.assignment_type;
    if(actual?.claim_status) record.claim_status=actual.claim_status;
    record.checks = compareDetails(actual, item.spec, request);
    record.checks.task_id = String(actual?.task_id) === String(taskId);
    if (item.action === 'edit') record.checks.target_id = String(item.target_task_id) === String(taskId);
    record.status = all(record.checks) ? 'verified' : 'unverified';
    record.error = record.status === 'verified' ? null : 'DETAIL_MISMATCH';
    await save();
  };
  try {
    state = await readJson(file);
    const fingerprint = sha256(canonical(identityPayload(request)));
    if (state) required(state.fingerprint === fingerprint, 'OPERATION_ID_PAYLOAD_CONFLICT');
    else {
      // A new ID must not silently replay the same source message. A real second
      // batch needs another source message, with the explicit intent retained.
      const sourcePath = path.join(root, 'sources', `${sha256(canonical(request.origin))}.private.json`);
      const previous = await readJson(sourcePath);
      // Extra metadata (e.g. reply thread) must never turn a replay into a new source.
      const stable = path.join(root, 'sources', sha256(canonical([request.origin.chat_id, request.origin.message_id])) + '.private.json');
      const same = await readJson(stable);
      required(!same || same.operation_id === request.operation_id, 'SOURCE_MESSAGE_ALREADY_HAS_OPERATION');
      required(!previous || previous.operation_id === request.operation_id, 'SOURCE_MESSAGE_ALREADY_HAS_OPERATION');
      await atomicJson(stable, { operation_id: request.operation_id });
      await atomicJson(sourcePath, { operation_id: request.operation_id });
      state = { schema_version: 1, operation_id: request.operation_id, fingerprint, request: identityPayload(request), items: {} };
      await save();
    }
    if(state.cancelled_at)return {status:'cancelled',operation_id:request.operation_id};
    if(state.superseded_by) return {status:'superseded',operation_id:request.operation_id,superseded_by:state.superseded_by};
    delete state.last_error;
    if (state.retry_at && Date.parse(state.retry_at) > +now()) return { status: 'waiting', retry_at: state.retry_at, operation_id: request.operation_id };
    delete state.retry_at;
    const stopAfterUnknown = rec => rec?.status === 'unverified' || rec?.status === 'submitted';
    const recovering = Object.values(state.items).some(stopAfterUnknown);
    const needsBrowser = request.items.some(i => i.action !== 'draft_sop' && state.items[i.item_id]?.status !== 'verified');
    if (needsBrowser) {
      const context = await read(() => adapter.inspect(request));
      required(context.account_id === request.account_id && context.can_manage_tasks === true, 'WRONG_ACCOUNT_OR_ROLE');
      required(context.busy !== true, 'BROWSER_BUSY_WAIT_DO_NOT_BYPASS');
    }
    for (const item of request.items) {
      const record = state.items[item.item_id] ??= { status: 'pending' };
      if (record.status === 'verified') continue;
      if (item.action === 'draft_sop') {
        record.status = 'prepared';
        record.evidence_path = await evidence(item.item_id, { sop: item.spec.sop, action: 'draft_sop', external_writes: 0 });
        await save();
        continue;
      }
      try {
        // This path is used after *every* uncertain submission, including a
        // process crash between our write-ahead checkpoint and the UI click.
        if (['submitted', 'unverified'].includes(record.status)) {
          const match = await read(() => adapter.lookup(request, item, record));
          record.reconciliation_path = await evidence(`${item.item_id}-lookup`, match);
          if (match.task_ids?.length === 1 && match.complete === true && match.task_ids[0] != null && String(match.task_ids[0]).trim()) {
            await verify(item, record, match.task_ids[0]);
            continue;
          }
          if (match.complete === true && match.task_ids?.length === 0 && match.absence_confirmed === true && record.error !== 'DETAIL_MISMATCH') {
            record.status = 'prepared';
            record.error = 'ABSENCE_CONFIRMED_RESUME_REQUIRES_EXECUTE';
            await save();
            // This invocation only reconciles; another explicit execute is
            // needed to fill a confirmed gap. No automatic double click.
            continue;
          }
          record.status = 'unverified'; record.error = 'OUTCOME_UNKNOWN_QUERY_ONLY';
          await save(); continue;
        }
        if (recovering || request.mode === 'reconcile') continue;
        if (item.action === 'edit') {
          const current = await read(() => adapter.read(String(item.target_task_id), request, item, 'before'));
          required(Object.entries(item.expected_current).every(([k, v]) => canonical(k==='person_id' && current.assignment_type==='sn'?current.binding_person_id:current[k]) === canonical(v)), 'CONCURRENT_CHANGE_RECONFIRM');
        }
        const prepared = await adapter.prepare(request, item);
        required(prepared.autosave === false, 'AUTOSAVE_FORM_READ_ONLY');
        record.checks = compareDetails(prepared.details, item.spec, request);
        record.evidence_path = await evidence(`${item.item_id}-preflight`, prepared);
        record.baseline_task_ids = prepared.existing_task_ids ?? [];
        required(all(record.checks), 'PREFLIGHT_MISMATCH');
        record.status = 'prepared'; record.error = null; await save();
        if (request.mode === 'preview') { await adapter.discard(request, item); continue; }
        // Edit optimistic check immediately before submission as well as before
        // opening the form. Adapters must use a separately opened read view.
        if (item.action === 'edit') {
          const current = await read(() => adapter.read(String(item.target_task_id), request, item, 'concurrency'));
          required(Object.entries(item.expected_current).every(([k, v]) => canonical(k==='person_id' && current.assignment_type==='sn'?current.binding_person_id:current[k]) === canonical(v)), 'CONCURRENT_CHANGE_RECONFIRM');
        }
        record.status = 'submitted'; record.submitted_at = now().toISOString(); await save();
        // Never retry this method, even for a timeout or a 429.
        const receipt = await adapter.submit(request, item);
        record.submit_receipt_path = await evidence(`${item.item_id}-submit`, receipt);
        record.status = 'unverified'; await save();
        const match = await read(() => adapter.lookup(request, item, record));
        if (match.task_ids?.length === 1 && match.complete === true && match.task_ids[0] != null && String(match.task_ids[0]).trim()) await verify(item, record, match.task_ids[0]);
        else { record.error = 'OUTCOME_UNKNOWN_QUERY_ONLY'; await save(); }
      } catch (error) {
        if (error.status === 429) {
          const seconds = Number(error.retryAfter);
          const date = Date.parse(error.retryAfter);
          const delay = Number.isFinite(seconds) && seconds >= 0 ? seconds * 1000 : Number.isFinite(date) ? Math.max(0, date - now()) : 300000;
          state.retry_at = new Date(+now() + delay).toISOString();
        }
        record.error = error.message;
        record.status = ['submitted', 'unverified'].includes(record.status) ? 'unverified' : 'failed';
        await save();
        // Avoid leaving a prepared UI behind after a validation failure. Do
        // not close a possible submission while its outcome remains unknown.
        if (record.status === 'failed' && adapter.discard) {
          try { await adapter.discard(request, item); } catch { /* keep evidence */ }
        }
        if (error.status === 429 || error.message.includes('BUSY') || record.status === 'failed') break;
      }
      if (stopAfterUnknown(record)) break;
    }
    return { operation_id: request.operation_id, status: request.items.every(i => state.items[i.item_id]?.status === 'verified') ? 'verified' :
        request.items.every(i => ['verified','prepared'].includes(state.items[i.item_id]?.status)) &&
        request.items.every(i => !state.items[i.item_id]?.error) ? 'prepared' : 'pending',
      items: Object.entries(state.items).map(([item_id, { status, task_id, assignment_type, claim_status, checks, error, evidence_path }]) => ({ item_id, status, task_id, assignment_type, claim_status, checks, error, evidence_path })),
      retry_at: state.retry_at, state_path: file };
  } catch (error) {
    if (state) { state.last_error = error.message; await save(); }
    throw error;
  }
}
