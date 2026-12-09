import { NextResponse } from 'next/server';
import { spawn } from 'node:child_process';
import path from 'node:path';
import { isUiPreview } from '@/lib/uiPreview';
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
// Pure development computation. No credentials, network, storage, or inference.
const script = `import sys,json
from internal_api.mapping_config import validate_location_config
from internal_api.mapping_service import MappingService
try:
 data=json.load(sys.stdin)
 config=validate_location_config(data['config'])
 result={'valid':True}
 if data.get('attributes') is not None:
  service=MappingService(config)
  attrs=data['attributes']
  decision=service.resolve(location_id=config.location_id,**attrs)
  result['decision']=decision.to_dict()
  result['preparation_note']='Preparation instructions remain defined by the reference preparation configuration.'
 print(json.dumps(result,ensure_ascii=False))
except (ValueError,TypeError,KeyError) as e:
 print(json.dumps({'valid':False,'error':str(e)}))
`;
export async function POST(request) {
 if (!isUiPreview()) return new NextResponse(null,{status:404});
 const origin=request.headers.get('origin');const host=request.headers.get('host');if(!origin||!host||new URL(origin).host!==host) return new NextResponse(null,{status:403});
 const chunks=[];let bytes=0;const reader=request.body?.getReader();if(!reader)return new NextResponse(null,{status:400});
 while(true){const {done,value}=await reader.read();if(done)break;bytes+=value.length;if(bytes>65536){await reader.cancel();return new NextResponse(null,{status:413});}chunks.push(Buffer.from(value));}
 let payload;try{payload=JSON.parse(Buffer.concat(chunks).toString());}catch{return new NextResponse(null,{status:400});}
 try{
 const result=await new Promise((resolve,reject)=>{const child=spawn('python3',['-c',script],{cwd:path.resolve(process.cwd(),'..'),env:{PATH:process.env.PATH,PYTHONIOENCODING:'utf-8'},stdio:['pipe','pipe','pipe']});let output='';const timer=setTimeout(()=>{child.kill();reject(new Error('Simulation timed out'));},5000);child.stdout.on('data',d=>{output+=d;if(output.length>65536)child.kill();});child.stdin.on('error',()=>{});child.on('error',reject);child.on('close',code=>{clearTimeout(timer);if(code!==0)reject(new Error('Simulation engine unavailable'));else{try{resolve(JSON.parse(output));}catch{reject(new Error('Invalid simulation result'));}}});child.stdin.end(JSON.stringify(payload));});
 return NextResponse.json(result,{headers:{'Cache-Control':'no-store'}});
 }catch{return NextResponse.json({valid:false,error:'Local Python simulation engine unavailable. No changes were made.'},{status:503});}
}
