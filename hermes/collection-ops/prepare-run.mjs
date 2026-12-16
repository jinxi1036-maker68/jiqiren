import * as fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { randomUUID } from 'node:crypto';
import { validateRequest } from './operations.mjs';

import { fileURLToPath } from 'node:url';
const defaultHome=fileURLToPath(new URL('../../',import.meta.url));
const [requestFile, configFile=path.join(defaultHome,'tools/company-collection-ops/runtime.private.json'),
  privateRoot=path.join(defaultHome,'state/collection-ops')] = process.argv.slice(2);
for(const value of [requestFile,configFile,privateRoot]) if(!path.isAbsolute(value??'')) throw new Error('THREE_ABSOLUTE_PATHS_REQUIRED');
const home=path.resolve(path.dirname(configFile),'../..');
if(path.basename(configFile)!=='runtime.private.json' || path.resolve(privateRoot)!==path.join(home,'state','collection-ops'))
  throw new Error('USE_ONE_PRIVATE_LEDGER');
const request=validateRequest(JSON.parse(await fs.readFile(requestFile,'utf8')));
const {sha256,canonical}=await import('./operations.mjs');
const fingerprint=sha256(canonical(request));
const stored=path.join(privateRoot,'requests',fingerprint+'.private.json');
await fs.mkdir(path.dirname(stored),{recursive:true});
try {await fs.writeFile(stored,JSON.stringify(request),{flag:'wx',mode:0o600});}
catch(e){ if(e.code!=='EEXIST'||canonical(JSON.parse(await fs.readFile(stored,'utf8')))!==canonical(request)) throw e; }
const directory=path.join(privateRoot,'runs');await fs.mkdir(directory,{recursive:true});
const entry=path.join(directory,`run-${randomUUID()}.mjs`);
const operations=new URL('./operations.mjs',import.meta.url).href;
const adapter=new URL('./ego-adapter.mjs',import.meta.url).href;
// File paths are JS string literals, not shell interpolation. No credential or
// business payload is embedded into a shell command.
await fs.writeFile(entry,`import {readFile} from 'node:fs/promises';
import {runOperation,sha256,canonical,validateRequest} from ${JSON.stringify(operations)};
import {existingEgoAdapter} from ${JSON.stringify(adapter)};
const request=JSON.parse(await readFile(${JSON.stringify(stored)},'utf8'));
const config=JSON.parse(await readFile(${JSON.stringify(configFile)},'utf8'));
if(sha256(canonical(validateRequest(request)))!==${JSON.stringify(fingerprint)}) throw new Error('REQUEST_CHANGED_AFTER_PREPARATION');
const runtime={listTaskSpaces,useTaskSpace:typeof useTaskSpace==='function'?useTaskSpace:null,
 createTaskSpace:typeof createTaskSpace==='function'?createTaskSpace:null};
let live;
const adapter=new Proxy({}, {get:(_,key)=>async (...args)=>{
 live??=await existingEgoAdapter(runtime,config);
 return live[key](...args);
}});
const result=await runOperation(request,adapter,{root:${JSON.stringify(privateRoot)}});
console.log(JSON.stringify(result));
if(result.status!=='cancelled' && result.status!=='superseded' && result.status!=='verified' && !(result.status==='prepared' && (request.mode!=='execute'||request.items.every(i=>i.action==='draft_sop'))))
  throw new Error('NOT_VERIFIED_CHECK_LEDGER_DO_NOT_RESUBMIT');
`,{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({operation_id:request.operation_id,mode:request.mode,entry:pathToFileURL(entry).href,
  invoke:`ego-browser nodejs -e "await import('${pathToFileURL(entry).href}')"`}));
