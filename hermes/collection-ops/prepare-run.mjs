import * as fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { randomUUID } from 'node:crypto';
import { validateRequest } from './operations.mjs';

const [requestFile, configFile, privateRoot] = process.argv.slice(2);
for(const value of [requestFile,configFile,privateRoot]) if(!path.isAbsolute(value??'')) throw new Error('THREE_ABSOLUTE_PATHS_REQUIRED');
const request=validateRequest(JSON.parse(await fs.readFile(requestFile,'utf8')));
const directory=path.join(privateRoot,'runs');await fs.mkdir(directory,{recursive:true});
const entry=path.join(directory,`run-${randomUUID()}.mjs`);
const operations=new URL('./operations.mjs',import.meta.url).href;
const adapter=new URL('./ego-adapter.mjs',import.meta.url).href;
// File paths are JS string literals, not shell interpolation. No credential or
// business payload is embedded into a shell command.
await fs.writeFile(entry,`import {readFile} from 'node:fs/promises';
import {runOperation} from ${JSON.stringify(operations)};
import {existingEgoAdapter} from ${JSON.stringify(adapter)};
const request=JSON.parse(await readFile(${JSON.stringify(requestFile)},'utf8'));
const config=JSON.parse(await readFile(${JSON.stringify(configFile)},'utf8'));
const runtime={taskSpace,listTaskSpaces};
const adapter=await existingEgoAdapter(runtime,config);
console.log(JSON.stringify(await runOperation(request,adapter,{root:${JSON.stringify(privateRoot)}})));
`,{encoding:'utf8',flag:'wx'});
console.log(JSON.stringify({operation_id:request.operation_id,mode:request.mode,entry:pathToFileURL(entry).href,
  invoke:`ego-browser nodejs -e "await import('${pathToFileURL(entry).href}')"`}));
