// Compatibility entry only; the old positional form and raw-DOM fallback are retired.
import { runFromFile } from '../../../../tools/company-collection-ops/entry.mjs';
export { validateRequest } from '../../../../tools/company-collection-ops/operations.mjs';
export async function runLdpTaskForm(requestFile, runtime=globalThis) {
  if(typeof requestFile!=='string') throw new Error('VERSIONED_REQUEST_FILE_REQUIRED_SEE_OPERATION_INTERFACE');
  return runFromFile(requestFile,runtime);
}
if(typeof globalThis.taskSpace==='function' && globalThis.__LDP_TASK_FORM_NO_AUTORUN__!==true) {
  console.log(JSON.stringify(await runFromFile(globalThis.__LDP_TASK_REQUEST_FILE__,{taskSpace,listTaskSpaces})));
}
