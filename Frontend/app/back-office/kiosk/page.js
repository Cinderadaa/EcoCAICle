'use client';
import {useEffect, useRef, useState} from 'react';
import {useWorkspace} from '@/components/admin/AdminWorkspace';
import {adminRequest} from '../../../src/lib/adminClient';
import {PageHeading, LocationSelect, Notice, Badge, Modal, Empty} from '@/components/admin/UI';

export default function KioskConfiguration() {
  const {locations, locationId, setLocationId} = useWorkspace();
  const [state, setState] = useState(null);
  const [mapping, setMapping] = useState('');
  const [aiVersion, setAiVersion] = useState('');
  const [validation, setValidation] = useState(null);
  const [confirmation, setConfirmation] = useState(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const base = `/api/admin/locations/${encodeURIComponent(locationId)}/kiosk`;

  async function read(id) {
    const root = `/api/admin/locations/${encodeURIComponent(id)}`;
    const [settings, versions, rules, ai] = await Promise.all([
      adminRequest(`${root}/kiosk`), adminRequest(`${root}/kiosk/versions`),
      adminRequest(`${root}/versions`), adminRequest('/api/admin/ai/configuration'),
    ]);
    return {settings, versions: versions.items, rules: rules.items, ai};
  }
  function apply(data) {
    setState(data);
    setMapping(data.settings.draft?.mapping_version || data.rules.find(v => !v.retired_at)?.version || '');
    setAiVersion(String(data.settings.draft?.ai_configuration_version || data.ai.version));
    setValidation(null);
    setConfirmation(null);
  }
  useEffect(() => {
    const current = ++generation.current;
    setState(null); setValidation(null); setConfirmation(null); setMessage('');
    if (locationId) read(locationId).then(data => { if (current === generation.current) apply(data); })
      .catch(e => { if (current === generation.current) setMessage(e.message); });
    return () => { generation.current++; };
  }, [locationId]);

  async function action(type, version) {
    const current = generation.current;
    setBusy(true); setMessage('');
    try {
      if (type === 'refresh') apply(await read(locationId));
      if (type === 'save') {
        await adminRequest(`${base}/draft`, {method:'PUT', body:JSON.stringify({
          mapping_version: mapping, ai_configuration_version: Number(aiVersion),
          expected_revision: state.settings.endpoint?.draft_revision || 0,
        })});
        apply(await read(locationId)); setMessage('บันทึกฉบับร่าง Kiosk แล้ว ยังไม่เปลี่ยนค่าที่ใช้งาน');
      }
      if (type === 'validate') {
        const result = await adminRequest(`${base}/validate`, {method:'POST', body:'{}'});
        setValidation(result); setMessage('ตรวจสอบฉบับร่าง Kiosk ผ่าน พร้อมยืนยันเผยแพร่');
      }
      if (type === 'prepare-publish') {
        // Revalidate persisted draft immediately before presenting explicit confirmation.
        const result = await adminRequest(`${base}/validate`, {method:'POST', body:'{}'});
        setValidation(result); setConfirmation({type:'publish', result});
      }
      if (type === 'prepare-rollback') {
        const latest = await adminRequest(base);
        setConfirmation({type:'rollback', version, revision:latest.endpoint?.revision});
      }
      if (type === 'confirm') {
        if (confirmation.type === 'publish') {
          const v = confirmation.result;
          const result = await adminRequest(`${base}/publish`, {method:'POST', body:JSON.stringify({
            confirmed:true, content_hash:v.content_hash,
            expected_draft_revision:v.draft_revision, expected_revision:v.activation_revision,
          })});
          apply(await read(locationId));
          setMessage(`เผยแพร่และเปิดใช้ Kiosk Configuration ${result.configuration_version_id} แล้ว`);
        } else {
          const v = confirmation.version;
          const result = await adminRequest(`${base}/versions/${encodeURIComponent(v.id)}/rollback`, {method:'POST', body:JSON.stringify({
            confirmed:true, content_hash:v.content_hash, expected_revision:confirmation.revision,
          })});
          apply(await read(locationId));
          setMessage(`นำ Kiosk Configuration ${result.configuration_version_id} กลับมาใช้งานแล้ว`);
        }
      }
    } catch (e) {
      if (current === generation.current) {
        setMessage(e.message); setConfirmation(null); setValidation(null);
      }
    } finally { setBusy(false); }
  }
  const endpoint = state?.settings.endpoint;
  const active = state?.versions.find(v => v.id === endpoint?.active_version_id);
  const snapshot = active ? JSON.parse(active.snapshot_json) : null;
  const unsaved = !state?.settings.draft || mapping !== state.settings.draft.mapping_version || Number(aiVersion) !== state.settings.draft.ai_configuration_version;
  return <>
    <PageHeading title="การตั้งค่า Kiosk" description="จัดการ snapshot ของสถานที่ โดยอ้างอิงชุดกฎที่เผยแพร่และฉบับ AI ที่บันทึกไว้" />
    <fieldset disabled={busy} className="admin-card"><LocationSelect locations={locations} value={locationId} onChange={setLocationId}/></fieldset>
    <Notice>{message}</Notice>
    {!state ? <Empty title={message ? 'โหลดการตั้งค่าไม่สำเร็จ' : 'กำลังโหลดการตั้งค่า'}><button disabled={busy || !locationId} onClick={()=>action('refresh')}>โหลดข้อมูลล่าสุด</button></Empty> : <>
      <section className="admin-card">
        <h2>ค่าที่ Kiosk ใช้งาน</h2><Badge>{endpoint?.status || 'ยังไม่มี snapshot ที่เปิดใช้'}</Badge>
        {endpoint && <p>URL ประจำ Kiosk: <a data-testid="kiosk-url" href={`/kiosk/${endpoint.id}`} target="_blank" rel="noreferrer">/kiosk/{endpoint.id}</a> — URL เดิมใช้ต่อได้เมื่อเปลี่ยน snapshot</p>}
        <p>ฉบับที่ใช้งาน: <strong data-testid="active-kiosk-version">{active?.id || 'ยังไม่มี'}</strong></p>
        <p>ชุดกฎ: {snapshot?.mapping.mapping_version || '—'} · ฉบับ AI: {snapshot?.ai.version || '—'}</p>
        <p>การแก้ AI หรือเผยแพร่ชุดกฎอย่างเดียวไม่เปลี่ยน snapshot นี้ ต้องเผยแพร่การตั้งค่า Kiosk ใหม่</p>
        <button disabled={busy} onClick={()=>action('refresh')}>โหลดข้อมูลล่าสุด</button>
      </section>
      <section className="admin-card">
        <h2>ฉบับร่าง Kiosk</h2>
        <form onSubmit={e=>{e.preventDefault(); action('save');}}>
          <fieldset disabled={busy}>
            <label>ชุดกฎที่เผยแพร่<select required value={mapping} onChange={e=>{setMapping(e.target.value);setValidation(null);}}>
              <option value="">เลือกชุดกฎ</option>{state.rules.filter(v=>v.config_json).map(v=><option key={v.id} value={v.version}>{v.version}</option>)}
            </select></label>
            <label>ฉบับการตั้งค่า AI<input type="number" min="1" required value={aiVersion} onChange={e=>{setAiVersion(e.target.value);setValidation(null);}}/></label>
            <p>ฉบับ AI ล่าสุด: {state.ai.version} · {state.ai.provider} / {state.ai.model} — เซิร์ฟเวอร์จะตรวจสิทธิ์โมเดลของฉบับที่เลือกอีกครั้ง</p>
            <button className="primary" type="submit" disabled={!mapping}>บันทึกฉบับร่าง Kiosk</button>
          </fieldset>
        </form>
        <p>ฉบับร่างที่บันทึก: {state.settings.draft ? `${state.settings.draft.mapping_version} · AI ${state.settings.draft.ai_configuration_version} · revision ${state.settings.draft.revision}` : 'ยังไม่มี'}</p>
        {unsaved && <p>กรุณาบันทึกค่าที่เลือกก่อนตรวจสอบและเผยแพร่</p>}
        <button disabled={busy || unsaved} onClick={()=>action('validate')}>ตรวจสอบฉบับร่าง Kiosk</button>
        <button className="primary" disabled={busy || unsaved || !validation} onClick={()=>action('prepare-publish')}>เผยแพร่และเปิดใช้ Kiosk</button>
        {validation && <p>ตรวจสอบผ่าน · hash: <code>{validation.content_hash}</code></p>}
      </section>
      <section className="admin-card"><h2>ประวัติ Kiosk Configuration</h2>
        {state.versions.length ? <div className="table-scroll"><table><thead><tr><th>ฉบับ</th><th>ชุดกฎ / AI</th><th>สถานะ</th><th>การทำงาน</th></tr></thead><tbody>{state.versions.map(v=>{
          const s=JSON.parse(v.snapshot_json);
          return <tr key={v.id}><td>{v.id}</td><td>{s.mapping.mapping_version} / {v.ai_configuration_version}</td><td>{v.id===active?.id?'กำลังใช้งาน':v.provenance}</td><td>{v.provenance==='admin_self_published' && v.id!==active?.id && <button disabled={busy} onClick={()=>action('prepare-rollback',v)}>นำ Kiosk ฉบับนี้กลับมาใช้</button>}</td></tr>;
        })}</tbody></table></div> : <Empty title="ยังไม่มีประวัติฉบับ"/>}
      </section>
    </>}
    {confirmation && <Modal title={confirmation.type==='publish'?'ยืนยันเผยแพร่และเปิดใช้ Kiosk':'ยืนยันนำ Kiosk ฉบับเดิมกลับมาใช้'} onClose={()=>{if(!busy)setConfirmation(null);}}>
      <p>สถานที่ {locationId} — คำขอคัดแยกถัดไปจะใช้ snapshot ที่ยืนยันนี้ คำขอที่กำลังทำงานและประวัติเดิมจะไม่ถูกเปลี่ยน</p>
      <p>ฉบับ / hash: {confirmation.version?.id || confirmation.result?.content_hash}</p>
      {confirmation.result && <p>ชุดกฎ: {confirmation.result.snapshot.mapping.mapping_version} · ฉบับ AI: {confirmation.result.snapshot.ai.version}</p>}
      {confirmation.version && <p>ชุดกฎ: {JSON.parse(confirmation.version.snapshot_json).mapping.mapping_version} · ฉบับ AI: {confirmation.version.ai_configuration_version}</p>}
      <button disabled={busy} onClick={()=>setConfirmation(null)}>ยกเลิก</button>
      <button className="primary" disabled={busy} onClick={()=>action('confirm')}>ยืนยัน</button>
    </Modal>}
  </>;
}
