// Real UI -> Next proxy -> FastAPI -> disposable SQLite; AI alone is mocked.
import {readFileSync} from 'node:fs';
import {test, expect, authenticateAdmin} from './helpers.js';
import {configurationHash} from '../../../Frontend/src/lib/configurationPublication.js';

async function mutate(page, path, data, method='POST') {
  const identity=await (await page.request.get('/api/auth/me')).json();
  return page.request.fetch(path, {method, headers:{'X-CSRF-Token':identity.csrf_token, Origin:process.env.ECOAICLE_ADMIN_ORIGIN}, data});
}
async function confirm(page, endpoint) {
  const response=page.waitForResponse(r=>r.url().endsWith(endpoint) && r.request().method()==='POST');
  await page.locator('dialog.admin-dialog').getByRole('button',{name:'ยืนยัน',exact:true}).click();
  const result=await response;
  expect(result.status(),await result.text()).toBe(200);
  return result.json();
}
async function infer(page, version, mapping, reason) {
  const response=await page.request.post('/api/classify',{multipart:{file:{name:'fixture.jpg',mimeType:'image/jpeg',buffer:readFileSync('../tests/backend/fixtures/09f5ffc8-9339-4d50-99d7-d7909ce1a0a2.jpg')}}});
  expect(response.status(),await response.text()).toBe(200);
  const result=await response.json();
  expect(result.kiosk_configuration_version_id).toBe(version);
  expect(result.mapping_version).toBe(mapping);
  expect(result.bin_id).toBe('ICT-001-B04');
  expect(result.waste_category).toBe('paper');
  if(reason)expect(result.mapping_reason).toBe(reason);
  return result;
}

test('configuration MVP: location and bin writes persist through the real admin proxy', async ({page})=>{
  await authenticateAdmin(page);
  const id=`MVP-${Date.now()}`;
  await page.goto('/back-office/locations');
  await page.getByRole('button',{name:'+ เพิ่มสถานที่'}).click();
  const dialog=page.locator('dialog.admin-dialog');
  await dialog.getByLabel('รหัสสถานที่').fill(id);
  await dialog.getByLabel('ชื่อสถานที่').fill('MVP location');
  await dialog.getByRole('combobox',{name:'สถานะ',exact:true}).selectOption('true');
  await dialog.getByRole('button',{name:'บันทึกสถานที่',exact:true}).click();
  await expect(dialog).not.toBeVisible();
  await page.reload();
  await expect(page.locator('.location-card').filter({hasText:id})).toBeVisible();
  await page.goto('/back-office/bins');
  await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption(id);
  await page.getByRole('button',{name:'+ เพิ่มถัง'}).click();
  await dialog.getByLabel('ชื่อถัง',{exact:true}).fill('MVP bin');
  await dialog.getByRole('button',{name:'บันทึกถัง',exact:true}).click();
  await expect(dialog).not.toBeVisible();
  await page.reload();
  await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption(id);
  await expect(page.locator('.bin-card')).toContainText('MVP bin');
});

test('configuration MVP: draft, simulation, Rulebook publish/rollback, Kiosk activation, inference and isolation', async ({page,browser})=>{
  test.setTimeout(90000);
  await authenticateAdmin(page);
  const original=await (await page.request.get('/api/admin/locations/ICT-001')).json();
  const originalVersion=original.published_version;
  const cfg=structuredClone(original.published);
  // Remove a preceding mobile/desktop fixture marker, retaining real safety rules.
  cfg.mapping_rulebook.ordered_rules=cfg.mapping_rulebook.ordered_rules.filter(r=>r.id!=='custom_mvp_paper');
  cfg.mapping_rulebook.ordered_rules.splice(5,0,{id:'custom_mvp_paper',rule_type:'custom',conditions:{waste_categories:['paper']},bin_id:'ICT-001-B04',mapping_reason:'mvp_browser_paper'});
  await page.goto('/back-office/rulebooks');
  await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption('ICT-001');
  await page.getByText('รายละเอียดขั้นสูง · เงื่อนไขระบบและ JSON เต็ม',{exact:true}).click();
  await page.getByRole('textbox',{name:'JSON ฉบับร่าง'}).fill(JSON.stringify(cfg,null,2));
  await page.getByRole('button',{name:'ใช้การแก้ไขขั้นสูง',exact:true}).click();
  await page.getByRole('button',{name:'บันทึกฉบับร่าง',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('บันทึกฉบับร่างแล้ว');
  await page.reload();
  await expect(page.getByText('มีฉบับร่าง',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'ตรวจสอบกฎ',exact:true}).click();
  await expect(page.getByRole('status')).toContainText(/ตรวจสอบผ่าน|ตรวจรูปแบบผ่าน/);
  await page.getByRole('tab',{name:'ทดลองคัดแยก',exact:true}).click();
  await page.getByRole('combobox',{name:'ประเภทขยะ',exact:true}).selectOption('paper');
  await page.getByRole('combobox',{name:'ชนิดวัสดุ',exact:true}).selectOption('paper');
  const simulated=page.waitForResponse(r=>r.url().endsWith('/ICT-001/simulate'));
  await page.getByRole('button',{name:'ทดลองดูผล',exact:true}).click();
  const simulation=await simulated;
  expect(simulation.status()).toBe(200);
  expect((await simulation.json()).decision.bin_id).toBe('ICT-001-B04');
  await expect(page.getByRole('status')).toContainText('จำลองด้วยระบบจัดเส้นทางจริงแล้ว');
  await page.getByRole('button',{name:'เผยแพร่ฉบับนี้',exact:true}).click();
  const published=await confirm(page,'/ICT-001/publish');
  expect(published.mapping_version).not.toBe(originalVersion);
  await page.reload();
  await expect(page.getByText(`ฉบับที่ใช้งาน: ${published.mapping_version}`,{exact:true})).toBeVisible();

  // Backend confirmation and optimistic concurrency protections remain intact.
  const next=structuredClone(published.config);
  next.mapping_version=`stale-${Date.now()}`;next.mapping_rulebook.version=next.mapping_version;
  const digest=await configurationHash(next);
  const endpoint='/api/admin/locations/ICT-001/publish';
  expect((await mutate(page,endpoint,{config:next,confirmed:false,content_hash:digest,expected_previous_version:published.mapping_version})).status()).toBe(422);
  expect((await mutate(page,endpoint,{config:next,confirmed:true,content_hash:digest,expected_previous_version:originalVersion})).status()).toBe(409);
  expect((await mutate(page,endpoint,{config:next,confirmed:true,content_hash:'0'.repeat(64),expected_previous_version:published.mapping_version})).status()).toBe(409);

  async function activate(mapping) {
    await page.goto('/back-office/kiosk');
    await page.getByRole('combobox',{name:'ชุดกฎที่เผยแพร่',exact:true}).selectOption(mapping);
    await page.getByRole('button',{name:'บันทึกฉบับร่าง Kiosk',exact:true}).click();
    await expect(page.getByRole('status')).toContainText('บันทึกฉบับร่าง Kiosk แล้ว');
    await page.getByRole('button',{name:'ตรวจสอบฉบับร่าง Kiosk',exact:true}).click();
    await expect(page.getByRole('status')).toContainText('ตรวจสอบฉบับร่าง Kiosk ผ่าน');
    await page.getByRole('button',{name:'เผยแพร่และเปิดใช้ Kiosk',exact:true}).click();
    const result=await confirm(page,'/ICT-001/kiosk/publish');
    await expect(page.getByTestId('active-kiosk-version')).toHaveText(result.configuration_version_id);
    return result;
  }
  const first=await activate(published.mapping_version);
  const inferred=await infer(page,first.configuration_version_id,published.mapping_version,'mvp_browser_paper');
  const versions=await (await page.request.get('/api/admin/locations/ICT-001/kiosk/versions')).json();
  const firstSnapshot=versions.items.find(v=>v.id===first.configuration_version_id);
  // Exact AI revision is checked in persisted scan history, not inferred from global settings.
  const history=await (await page.request.get('/api/scan-history?limit=100')).json();
  const scan=history.items.find(s=>s.request_id===inferred.request_id);
  expect(scan.kiosk_configuration_version_id).toBe(first.configuration_version_id);
  expect(scan.configuration_version).toBe(firstSnapshot.ai_configuration_version);
  expect(scan.kiosk_configuration_hash).toBe(firstSnapshot.content_hash);

  await page.goto('/back-office/rulebooks');
  await page.getByRole('tab',{name:'ประวัติฉบับ',exact:true}).click();
  await page.getByRole('row').filter({has:page.getByRole('cell',{name:originalVersion,exact:true})}).getByRole('button',{name:'นำฉบับนี้กลับมาใช้',exact:true}).click();
  const rolledRules=await confirm(page,`/ICT-001/versions/${originalVersion}/rollback`);
  expect(rolledRules.mapping_version).not.toBe(published.mapping_version);
  // Rulebook publication alone must not mutate an already active Kiosk snapshot.
  await infer(page,first.configuration_version_id,published.mapping_version,'mvp_browser_paper');
  const second=await activate(rolledRules.mapping_version);
  expect(second.configuration_version_id).not.toBe(first.configuration_version_id);
  await infer(page,second.configuration_version_id,rolledRules.mapping_version);

  await page.getByRole('row').filter({has:page.getByRole('cell',{name:first.configuration_version_id,exact:true})}).getByRole('button',{name:'นำ Kiosk ฉบับนี้กลับมาใช้',exact:true}).click();
  await confirm(page,`/ICT-001/kiosk/versions/${first.configuration_version_id}/rollback`);
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(first.configuration_version_id);
  await infer(page,first.configuration_version_id,published.mapping_version,'mvp_browser_paper');

  const other=`OTHER-${Date.now()}`;
  expect((await mutate(page,'/api/admin/locations',{id:other,name:'Other location',active:true},'POST')).status()).toBe(200);
  // Global admins can select another location, but cannot attach ICT-001's Rulebook/version to it.
  expect((await mutate(page,`/api/admin/locations/${other}/kiosk/draft`,{mapping_version:published.mapping_version,ai_configuration_version:firstSnapshot.ai_configuration_version,expected_revision:0},'PUT')).status()).toBe(422);
  // Provision a second, fully isolated configuration (admin scope remains global).
  for(const bin of original.bins) {
    expect((await mutate(page,`/api/admin/locations/${other}/bins`,{
      id:bin.id.replace('ICT-001',other),bin_number:bin.bin_number,name:bin.name,
      waste_stream:JSON.parse(bin.waste_stream),active:!!bin.active,display_order:bin.display_order,
      color:bin.color,instructions:bin.instructions,
    })).status()).toBe(200);
  }
  const otherConfig=JSON.parse(JSON.stringify(published.config).replaceAll('ICT-001',other));
  otherConfig.location_name='Other location';
  otherConfig.mapping_version=`${other}-v1`;otherConfig.mapping_rulebook.version=otherConfig.mapping_version;
  // ICT's rigid-plastic RDF exception is location-specific; keep the existing
  // non-ICT safety validator, rather than cloning that exception to another site.
  const rdf=otherConfig.mapping_rulebook.ordered_rules.find(r=>r.id==='rdf_fuel');
  rdf.eligible_material_subtypes=rdf.eligible_material_subtypes.filter(s=>s!=='rigid_plastic');
  delete rdf.mapping_reason_by_material_subtype.rigid_plastic;
  delete rdf.minimum_confidence_by_material_subtype.rigid_plastic;
  const otherPublication=await mutate(page,`/api/admin/locations/${other}/publish`,{config:otherConfig,confirmed:true,content_hash:await configurationHash(otherConfig),expected_previous_version:null});
  expect(otherPublication.status(),await otherPublication.text()).toBe(200);
  expect((await mutate(page,`/api/admin/locations/${other}/kiosk/draft`,{mapping_version:otherConfig.mapping_version,ai_configuration_version:firstSnapshot.ai_configuration_version,expected_revision:0},'PUT')).status()).toBe(200);
  const otherValidation=await (await mutate(page,`/api/admin/locations/${other}/kiosk/validate`,{})).json();
  const otherActivated=await (await mutate(page,`/api/admin/locations/${other}/kiosk/publish`,{confirmed:true,content_hash:otherValidation.content_hash,expected_draft_revision:otherValidation.draft_revision,expected_revision:otherValidation.activation_revision})).json();
  expect(otherActivated.configuration_version_id).toBeTruthy();
  expect((await mutate(page,`/api/admin/locations/${other}/kiosk/versions/${first.configuration_version_id}/rollback`,{confirmed:true,content_hash:first.content_hash,expected_revision:1})).status()).toBe(404);
  const otherVersions=await (await page.request.get(`/api/admin/locations/${other}/kiosk/versions`)).json();
  expect(otherVersions.items.every(v=>v.location_id===other && v.id!==first.configuration_version_id)).toBe(true);
  await page.reload();
  await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption(other);
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(otherActivated.configuration_version_id);
  await page.getByRole('combobox',{name:'สถานที่',exact:true}).selectOption('ICT-001');
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(first.configuration_version_id);
  const audit=await (await page.request.get('/api/admin/audit-logs?limit=500')).json();
  expect(audit.items.some(e=>e.resource_type==='rulebook' && e.action==='publish' && e.resource_id==='ICT-001')).toBe(true);
  expect(audit.items.some(e=>e.resource_type==='kiosk_configuration' && e.action==='rollback' && e.resource_id==='ICT-001')).toBe(true);
  const anonymous=await browser.newContext();
  try {
    for(const path of ['/api/admin/locations/ICT-001/kiosk','/api/admin/locations/ICT-001/versions'])expect((await anonymous.request.get(`${process.env.PLAYWRIGHT_BASE_URL}${path}`)).status()).toBe(401);
    expect((await anonymous.request.post(`${process.env.PLAYWRIGHT_BASE_URL}/api/admin/locations/ICT-001/kiosk/publish`,{data:{}})).status()).toBe(401);
  } finally {await anonymous.close();}
});

test('configuration MVP: stale Kiosk confirmation is rejected and cancellation never activates', async ({page})=>{
  await authenticateAdmin(page);
  await page.goto('/back-office/kiosk');
  await expect(page.getByTestId('active-kiosk-version')).not.toHaveText('ยังไม่มี');
  const active=await page.getByTestId('active-kiosk-version').textContent();
  await page.getByRole('button',{name:'บันทึกฉบับร่าง Kiosk',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('บันทึกฉบับร่าง Kiosk แล้ว');
  await page.getByRole('button',{name:'ตรวจสอบฉบับร่าง Kiosk',exact:true}).click();
  await page.getByRole('button',{name:'เผยแพร่และเปิดใช้ Kiosk',exact:true}).click();
  await expect(page.locator('dialog.admin-dialog')).toBeVisible();
  const latest=await (await page.request.get('/api/admin/locations/ICT-001/kiosk')).json();
  expect((await mutate(page,'/api/admin/locations/ICT-001/kiosk/draft',{
    mapping_version:latest.draft.mapping_version,ai_configuration_version:latest.draft.ai_configuration_version,
    expected_revision:latest.endpoint.draft_revision,
  },'PUT')).status()).toBe(200);
  const response=page.waitForResponse(r=>r.url().endsWith('/ICT-001/kiosk/publish'));
  await page.locator('dialog.admin-dialog').getByRole('button',{name:'ยืนยัน',exact:true}).click();
  expect((await response).status()).toBe(409);
  await expect(page.getByRole('status')).toContainText('ฉบับร่างเปลี่ยนแล้ว');
  await expect(page.locator('dialog.admin-dialog')).not.toBeVisible();
  await page.getByRole('button',{name:'โหลดข้อมูลล่าสุด',exact:true}).click();
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(active);
  await page.getByRole('button',{name:'ตรวจสอบฉบับร่าง Kiosk',exact:true}).click();
  await page.getByRole('button',{name:'เผยแพร่และเปิดใช้ Kiosk',exact:true}).click();
  await page.locator('dialog.admin-dialog').getByRole('button',{name:'ยกเลิก',exact:true}).click();
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(active);
  await page.getByRole('spinbutton',{name:'ฉบับการตั้งค่า AI',exact:true}).fill('999999');
  await page.getByRole('button',{name:'บันทึกฉบับร่าง Kiosk',exact:true}).click();
  await expect(page.getByRole('status')).toContainText('ไม่พบฉบับการตั้งค่า AI');
  await expect(page.getByTestId('active-kiosk-version')).toHaveText(active);
});
