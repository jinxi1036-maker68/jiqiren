import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { runOperation } from './operations.mjs';
import { existingEgoAdapter } from './ego-adapter.mjs';

export async function runFromFile(requestFile, runtime = globalThis) {
  if(!path.isAbsolute(requestFile??'')) throw new Error('EXPLICIT_ABSOLUTE_REQUEST_FILE_REQUIRED');
  const home=fileURLToPath(new URL('../../',import.meta.url));
  const config=JSON.parse(await readFile(path.join(home,'tools/company-collection-ops/runtime.private.json'),'utf8'));
  const request=JSON.parse(await readFile(requestFile,'utf8'));
  const adapter=await existingEgoAdapter(runtime,config);
  return runOperation(request,adapter,{root:path.join(home,'state/collection-ops')});
}
