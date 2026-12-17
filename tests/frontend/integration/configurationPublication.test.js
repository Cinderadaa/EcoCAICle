import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {canonicalConfiguration, configurationHash} from '../../../Frontend/src/lib/configurationPublication.js';
import {POST, PUT, GET, DELETE} from '../../../Frontend/app/api/admin/[...path]/route.js';

const request = (path, method, body) => new Request(`http://localhost/api/admin/${path}`, {method, ...(body === undefined ? {} : {body:JSON.stringify(body)})});

test('Rulebook large UTF-8 bodies are forwarded within 1 MiB; other routes retain 8 KiB', async () => {
  const previous = globalThis.fetch;
  let forwarded = 0;
  globalThis.fetch = async (_url, options) => { forwarded++; assert.ok(options.body.length); return Response.json({ok:true}); };
  try {
    for (const path of ['draft','validate','simulate','publish','rulebook/preview']) {
      const route = path==='draft'?PUT:POST;
      const segments = ['locations','ICT-001',...path.split('/')];
      assert.equal((await route(request(segments.join('/'), path==='draft'?'PUT':'POST', {config:'ก'.repeat(12000)}), {params:{path:segments}})).status, 200);
      assert.equal((await route(request(segments.join('/'), path==='draft'?'PUT':'POST', {config:'ก'.repeat(350000)}), {params:{path:segments}})).status, 413);
    }
    assert.equal(forwarded, 5);
    assert.equal((await PUT(request('ai/configuration','PUT',{data:'x'.repeat(9000)}), {params:{path:['ai','configuration']}})).status, 413);
    assert.equal((await PUT(request('locations/ICT-001/kiosk/draft','PUT',{data:'x'.repeat(9000)}), {params:{path:['locations','ICT-001','kiosk','draft']}})).status, 413);
    assert.equal(forwarded, 5);
    assert.equal((await GET(request('locations/ICT-001/rulebook/preview','GET'), {params:{path:['locations','ICT-001','rulebook','preview']}})).status, 404);
  } finally {globalThis.fetch=previous;}
});

test('Kiosk proxy allows only the lifecycle methods and paths required by the UI', async () => {
  const previous = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ok:true});
  try {
    for (const [route,method,suffix] of [[GET,'GET',''],[GET,'GET','/versions'],[PUT,'PUT','/draft'],[POST,'POST','/validate'],[POST,'POST','/publish'],[POST,'POST','/versions/test-version/rollback']]) {
      const path=`locations/ICT-001/kiosk${suffix}`;
      assert.equal((await route(request(path,method,method==='GET'?undefined:{}),{params:{path:path.split('/')}})).status,200);
    }
    for (const [route,method,suffix] of [[POST,'POST',''],[GET,'GET','/draft'],[DELETE,'DELETE',''],[POST,'POST','/versions/id/deactivate'],[POST,'POST','/arbitrary']]) {
      const path=`locations/ICT-001/kiosk${suffix}`;
      assert.equal((await route(request(path,method,method==='GET'?undefined:{}),{params:{path:path.split('/')}})).status,404);
    }
  } finally {globalThis.fetch=previous;}
});

test('Canonical JSON and SHA-256 match Python for ICT-001 and numeric/unicode fixtures', async () => {
  const rawConfig=readFileSync('Backend/internal_api/config/locations/ICT-001.json','utf8');
  const fixtures=[rawConfig, JSON.stringify(JSON.parse(rawConfig)), '{"ไทย":"ขวด\\nน้ำ","z":1.0,"tiny":0.000001,"a":1e-7,"big":1e20,"minus":-0.0,"😀":2,"\uffff":1}', '{"values":[1e-4,0.00001,1e16,1e+21,1.25,1.0,1,-0,0.0,true,null]}'];
  for (const raw of fixtures) {
    const reference=spawnSync('.venv/bin/python',['-c','import sys,json; print(json.dumps(json.loads(sys.stdin.read()),ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False),end="")'],{input:raw,encoding:'utf8'});
    assert.equal(reference.status,0,reference.stderr);
    assert.equal(canonicalConfiguration(raw,true),reference.stdout);
    assert.equal(await configurationHash(raw,true),createHash('sha256').update(reference.stdout).digest('hex'));
  }
});
