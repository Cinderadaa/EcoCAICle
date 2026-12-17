import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {test,expect,authenticateAdmin} from './helpers.js';

async function mutate(page,path,data,method='POST') {
  const identity=await (await page.request.get('/api/auth/me')).json();
  return page.request.fetch(path,{method,headers:{Origin:process.env.ECOAICLE_ADMIN_ORIGIN,'X-CSRF-Token':identity.csrf_token},data});
}
async function responseClick(page,button,suffix,method='POST',status=200) {
  const pending=page.waitForResponse(r=>r.url().endsWith(suffix)&&r.request().method()===method);
  await button.click();const response=await pending;
  expect(response.status(),await response.text()).toBe(status);return response.json();
}
async function selectLocation(page,path,id) {
  await page.goto(path);await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption(id);
}
async function publish(page,id) {
  await page.getByRole('button',{name:'เผยแพร่ฉบับนี้',exact:true}).click();
  return responseClick(page,page.locator('dialog').getByRole('button',{name:'ยืนยัน',exact:true}),`/${id}/publish`);
}
async function activate(page,id,mapping) {
  await selectLocation(page,'/back-office/kiosk',id);
  await page.getByRole('combobox',{name:'ชุดกฎที่เผยแพร่',exact:true}).selectOption(mapping);
  await responseClick(page,page.getByRole('button',{name:'บันทึกฉบับร่าง Kiosk',exact:true}),`/${id}/kiosk/draft`,'PUT');
  await responseClick(page,page.getByRole('button',{name:'ตรวจสอบฉบับร่าง Kiosk',exact:true}),`/${id}/kiosk/validate`);
  await page.getByRole('button',{name:'เผยแพร่และเปิดใช้ Kiosk',exact:true}).click();
  const result=await responseClick(page,page.locator('dialog').getByRole('button',{name:'ยืนยัน',exact:true}),`/${id}/kiosk/publish`);
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(result.configuration_version_id);
  return {...result,url:await page.getByTestId('kiosk-url').getAttribute('href')};
}
function workbook(rows) {
  // Real single-sheet OOXML, generated in memory; no fixture files or external libraries.
  return execFileSync('../.venv/bin/python',['-c',`import sys,json,io,zipfile
from xml.sax.saxutils import escape
rows=json.load(sys.stdin); out=io.BytesIO()
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
 z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Rules" sheetId="1" r:id="rId1"/></sheets></workbook>')
 z.writestr('xl/_rels/workbook.xml.rels','<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
 content=''.join('<row>'+''.join('<c r="'+chr(65+i)+str(n+1)+'" t="inlineStr"><is><t>'+escape(v)+'</t></is></c>' for i,v in enumerate(row))+'</row>' for n,row in enumerate(rows))
 z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+content+'</sheetData></worksheet>')
sys.stdout.buffer.write(out.getvalue())`],{input:JSON.stringify(rows)});
}
async function cameraScan(context,url,location,bin,version) {
  const page=await context.newPage();
  await page.addInitScript(()=>{
    const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
    const ctx=canvas.getContext('2d');const started=Date.now();
    const draw=()=>{const phase=Math.floor((Date.now()-started)/3000)%2;for(let y=0;y<480;y+=16)for(let x=0;x<640;x+=16){ctx.fillStyle=(x/16+y/16+phase)%2?'rgb(70,70,70)':'rgb(180,180,180)';ctx.fillRect(x,y,16,16);}};
    draw();setInterval(draw,40);navigator.mediaDevices.getUserMedia=async()=>canvas.captureStream(25);
  });
  try {
    await page.goto(url);await expect(page.getByLabel('สถานที่ Kiosk')).toContainText(location);
    const pending=page.waitForResponse(r=>r.url().includes(`/api${url}/classify`),{timeout:45000});
    await page.getByRole('button').first().click();
    const response=await pending;expect(response.status(),await response.text()).toBe(200);
    const result=await response.json();expect(result.bin_id).toBe(bin);expect(result.kiosk_configuration_version_id).toBe(version);
    await expect(page.locator('.analysis-screen__result-title')).toContainText(result.bin_name);
  } finally {await page.close();}
}

test('Rulebook form and CSV/XLSX/JSON imports publish into isolated stable Kiosk URLs',async({page,context})=>{
  test.setTimeout(120000);await authenticateAdmin(page);
  const original=await (await page.request.get('/api/admin/locations/ICT-001')).json();
  const a=`FORM-${Date.now()}`,b=`FILE-${Date.now()}`;
  for(const id of [a,b]) {
    expect((await mutate(page,'/api/admin/locations',{id,name:id,active:true})).status()).toBe(200);
    for(const bin of original.bins)expect((await mutate(page,`/api/admin/locations/${id}/bins`,{
      id:bin.id.replace('ICT-001',id),name:bin.name,bin_number:bin.bin_number,active:!!bin.active,
      waste_stream:JSON.parse(bin.waste_stream),display_order:bin.display_order,color:bin.color,instructions:bin.instructions,
    })).status()).toBe(200);
  }
  const categoryTargets=original.published.category_mapping;
  await selectLocation(page,'/back-office/rulebooks',a);
  await page.getByText('สร้างชุดกฎ / นำเข้าไฟล์',{exact:true}).click();
  const creation=page.locator('details').filter({has:page.getByText('สร้างชุดกฎ / นำเข้าไฟล์',{exact:true})});
  for(const [category,bin] of Object.entries(categoryTargets))await creation.getByLabel(`ปลายทาง ${category}`,{exact:true}).selectOption(bin.replace('ICT-001',a));
  await creation.getByRole('combobox',{name:'ถังสำรอง',exact:true}).selectOption(`${a}-B01`);
  await creation.getByRole('spinbutton',{name:'เกณฑ์ความมั่นใจ',exact:true}).fill('0.7');
  await creation.getByRole('checkbox').check();
  const form=await responseClick(page,creation.getByRole('button',{name:'ตรวจสอบและดูตัวอย่าง',exact:true}),`/${a}/rulebook/preview`);
  expect(form.config.location_id).toBe(a);
  const before=await (await page.request.get(`/api/admin/locations/${a}`)).json();
  expect(before.draft).toBeNull();expect(before.published_version).toBeNull();
  await responseClick(page,creation.getByRole('button',{name:'ยืนยันบันทึกเป็น Draft',exact:true}),`/${a}/draft`,'PUT');
  const publishedA=await publish(page,a);const kioskA=await activate(page,a,publishedA.mapping_version);
  expect(kioskA.url).toMatch(/^\/kiosk\/[A-Za-z0-9_-]{32}$/);

  await selectLocation(page,'/back-office/rulebooks',b);
  await page.getByText('สร้างชุดกฎ / นำเข้าไฟล์',{exact:true}).click();
  await creation.getByRole('combobox',{name:'วิธีสร้างชุดกฎ'}).selectOption('file');
  const rows=Object.entries(categoryTargets).map(([key,bin])=>({kind:'category',key,bin_id:(key==='paper'?'ICT-001-B01':bin).replace('ICT-001',b),value:''}));
  rows.push({kind:'setting',key:'fallback_bin_id',bin_id:`${b}-B01`,value:''},{kind:'setting',key:'confidence_threshold',bin_id:'',value:'0.7'});
  const headers=['kind','key','bin_id','value'];const table=[headers,...rows.map(r=>headers.map(h=>r[h]))];
  const invalidFiles=[{name:'broken.csv',buffer:Buffer.from('wrong,header\nx,y')},{name:'broken.xlsx',buffer:Buffer.from('invalid zip')},{name:'foreign.json',buffer:Buffer.from(JSON.stringify(original.published))}];
  for(const file of invalidFiles) {
    await creation.getByLabel('ไฟล์ชุดกฎ').setInputFiles({...file,mimeType:'application/octet-stream'});
    await responseClick(page,creation.getByRole('button',{name:'ตรวจสอบและดูตัวอย่าง',exact:true}),`/${b}/rulebook/preview`,'POST',422);
    await expect(creation.getByRole('button',{name:'ยืนยันบันทึกเป็น Draft',exact:true})).toHaveCount(0);
  }
  await creation.getByLabel('ไฟล์ชุดกฎ').setInputFiles({name:'too-big.json',mimeType:'application/json',buffer:Buffer.alloc(700001,32)});
  await creation.getByRole('button',{name:'ตรวจสอบและดูตัวอย่าง',exact:true}).click();
  await expect(creation.getByRole('status')).toContainText('700000');
  let fullConfig;
  for(const [name,buffer] of [['rules.csv',Buffer.from(table.map(row=>row.join(',')).join('\n'))],['rules.xlsx',workbook(table)],['rows.json',Buffer.from(JSON.stringify(rows))]]) {
    await creation.getByLabel('ไฟล์ชุดกฎ').setInputFiles({name,mimeType:'application/octet-stream',buffer});
    const preview=await responseClick(page,creation.getByRole('button',{name:'ตรวจสอบและดูตัวอย่าง',exact:true}),`/${b}/rulebook/preview`);
    expect(preview.config.category_mapping.paper).toBe(`${b}-B01`);fullConfig=preview.config;
    await responseClick(page,creation.getByRole('button',{name:'ยืนยันบันทึกเป็น Draft',exact:true}),`/${b}/draft`,'PUT');
  }
  await creation.getByLabel('ไฟล์ชุดกฎ').setInputFiles({name:'full.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(fullConfig))});
  await responseClick(page,creation.getByRole('button',{name:'ตรวจสอบและดูตัวอย่าง',exact:true}),`/${b}/rulebook/preview`);
  await responseClick(page,creation.getByRole('button',{name:'ยืนยันบันทึกเป็น Draft',exact:true}),`/${b}/draft`,'PUT');
  const publishedB=await publish(page,b);const kioskB=await activate(page,b,publishedB.mapping_version);
  expect(kioskB.url).not.toBe(kioskA.url);
  await cameraScan(context,kioskA.url,a,`${a}-B04`,kioskA.configuration_version_id);
  await cameraScan(context,kioskB.url,b,`${b}-B01`,kioskB.configuration_version_id);

  const image=readFileSync('../tests/backend/fixtures/09f5ffc8-9339-4d50-99d7-d7909ce1a0a2.jpg');
  async function infer(kiosk,location,bin,version) {
    const result=await page.request.post(`/api${kiosk.url}/classify?location_id=${b}`,{headers:{'x-kiosk-id':kioskB.url.split('/').pop()},multipart:{file:{name:'fixture.jpg',mimeType:'image/jpeg',buffer:image},location_id:b,configuration_version_id:kioskB.configuration_version_id}});
    expect(result.status(),await result.text()).toBe(200);const payload=await result.json();
    expect(payload.location_id).toBe(location);expect(payload.bin_id).toBe(bin);expect(payload.kiosk_configuration_version_id).toBe(version);return payload;
  }
  await Promise.all([infer(kioskA,a,`${a}-B04`,kioskA.configuration_version_id),infer(kioskB,b,`${b}-B01`,kioskB.configuration_version_id)]);
  await selectLocation(page,'/back-office/rulebooks',a);
  await page.locator('article.visual-rule-card').filter({hasText:'custom_category_paper'}).getByRole('button',{name:'แก้ไข',exact:true}).click();
  await page.locator('dialog').locator(`input[type=radio][value="${a}-B01"]`).check();
  await page.locator('dialog').getByRole('button',{name:'บันทึกกฎ',exact:true}).click();
  await responseClick(page,page.getByRole('button',{name:'บันทึกฉบับร่าง',exact:true}),`/${a}/draft`,'PUT');
  const updated=await publish(page,a);
  await infer(kioskA,a,`${a}-B04`,kioskA.configuration_version_id);
  const activated=await activate(page,a,updated.mapping_version);
  expect(activated.url).toBe(kioskA.url);expect(activated.configuration_version_id).not.toBe(kioskA.configuration_version_id);
  const final=await infer(activated,a,`${a}-B01`,activated.configuration_version_id);
  await infer(kioskB,b,`${b}-B01`,kioskB.configuration_version_id);
  const history=await (await page.request.get('/api/scan-history?limit=100')).json();
  expect(history.items.find(s=>s.request_id===final.request_id).location_id).toBe(a);
  expect((await page.request.post(`/api/kiosk/${'z'.repeat(32)}/classify`,{multipart:{file:{name:'fixture.jpg',mimeType:'image/jpeg',buffer:image}}})).status()).toBe(404);
  expect((await page.request.get(`/kiosk/${'z'.repeat(32)}`)).status()).toBe(404);
  const legacy=await page.request.post('/api/classify',{multipart:{file:{name:'fixture.jpg',mimeType:'image/jpeg',buffer:image}}});
  expect(legacy.status()).toBe(200);expect((await legacy.json()).location_id).toBe('ICT-001');
});
