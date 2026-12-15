'use client';
import { useState } from 'react';
import { useWorkspace } from '@/components/admin/AdminWorkspace';
import { adminRequest } from '../../../src/lib/adminClient';
import { PageHeading, Badge, Modal, Notice, Empty } from '@/components/admin/UI';

export default function Bins() {
  const { locations, refreshLocations, locationId, setLocationId } = useWorkspace();
  const location = locations.find((item) => item.id === locationId);
  const [editing, setEditing] = useState(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  if (!location) return <><PageHeading title="จัดการถัง" /><Empty title="ยังไม่ได้เลือกสถานที่">สร้างสถานที่ก่อนเพิ่มถัง</Empty></>;
  const bins = location.bins || [];

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      const body = {
        id: editing.id,
        bin_number: String(editing.bin_number),
        name: editing.name,
        waste_stream: String(editing.waste_stream || '').split(',').map((item) => item.trim()).filter(Boolean),
        active: editing.active,
        display_order: Number(editing.display_order),
        color: editing.color || '#64748b',
        instructions: editing.instructions || '',
      };
      await adminRequest(`/api/admin/locations/${encodeURIComponent(location.id)}/bins${editing.original ? `/${encodeURIComponent(editing.original)}` : ''}`, {
        method: editing.original ? 'PUT' : 'POST',
        body: JSON.stringify(body),
      });
      await refreshLocations();
      setEditing(null);
      setMessage('บันทึกข้อมูลถังแล้ว กฎที่เผยแพร่จะเปลี่ยนเมื่อเผยแพร่ฉบับกฎใหม่เท่านั้น');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  function editBin(bin = null) {
    setEditing(bin ? {
      id: bin.id,
      original: bin.id,
      bin_number: bin.bin_number,
      name: bin.name,
      waste_stream: Array.isArray(bin.waste_stream) ? bin.waste_stream.join(', ') : bin.waste_stream,
      active: !!bin.active,
      display_order: bin.display_order,
      color: bin.color,
      instructions: bin.instructions,
    } : {
      id: `${location.id}-B${String(bins.length + 1).padStart(2, '0')}`,
      bin_number: String(bins.length + 1),
      name: '',
      waste_stream: '',
      active: true,
      display_order: bins.length + 1,
      color: '#64748b',
      instructions: '',
    });
  }

  return <>
    <PageHeading title="จัดการถัง" description="กำหนดถังและข้อมูลแสดงผลแยกตามสถานที่">
      <button className="primary" onClick={() => editBin()}>+ เพิ่มถัง</button>
    </PageHeading>
    <div className="scope-bar">
      <label>สถานที่<select value={location.id} onChange={(event) => setLocationId(event.target.value)}>{locations.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></label>
      <div><Badge>{location.published_version ? `ใช้งานฉบับ ${location.published_version}` : 'ยังไม่มีชุดกฎที่เผยแพร่'}</Badge><p>{bins.length} ถัง · ใช้งาน {bins.filter((bin) => bin.active).length} ถัง</p></div>
    </div>
    <Notice>{message}</Notice>
    {bins.length ? <section className="bin-card-grid" aria-label={`ถังของ ${location.name}`}>
      {bins.map((bin, index) => <article className={`bin-card${bin.active ? '' : ' inactive'}`} key={bin.id}>
        <div className="bin-card-visual"><span className="bin-visual" style={{ '--bin-color': bin.color || '#64748b' }} aria-hidden="true"><span /></span><Badge tone={bin.active ? 'success' : ''}>{bin.active ? 'ใช้งาน' : 'ปิดใช้งาน'}</Badge></div>
        <div className="bin-card-body">
          <small className="bin-card-number">ถัง {bin.bin_number || index + 1} · ลำดับ {bin.display_order || index + 1}</small>
          <h2>{bin.name}</h2><small className="bin-card-id">{bin.id}</small>
          <div className="bin-card-materials"><span>ประเภทวัสดุที่รองรับ</span><p>{Array.isArray(bin.waste_stream) ? bin.waste_stream.join(' · ') : bin.waste_stream || 'ยังไม่ได้ระบุ'}</p></div>
          {bin.instructions && <p className="bin-card-instructions">{bin.instructions}</p>}
          <button type="button" onClick={() => editBin(bin)}>แก้ไขข้อมูลถัง</button>
        </div>
      </article>)}
    </section> : <div className="admin-card"><Empty title="ยังไม่มีถัง">เพิ่มถัง แล้วกำหนดถังปลายทางในชุดกฎ</Empty></div>}

    {editing && <Modal title={editing.original ? 'แก้ไขข้อมูลถัง' : 'เพิ่มถังใหม่'} onClose={() => setEditing(null)}>
      <form onSubmit={save}>
        <div className="admin-grid">
          <label>รหัสถัง<input required pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,62}" disabled={!!editing.original} value={editing.id} onChange={(event) => setEditing({ ...editing, id: event.target.value })} /></label>
          <label>หมายเลขถัง<input required value={editing.bin_number} onChange={(event) => setEditing({ ...editing, bin_number: event.target.value })} /></label>
          <label>ชื่อถัง<input required value={editing.name} onChange={(event) => setEditing({ ...editing, name: event.target.value })} /></label>
          <label>ลำดับแสดงผล<input type="number" min="0" value={editing.display_order} onChange={(event) => setEditing({ ...editing, display_order: event.target.value })} /></label>
          <label>สีประจำถัง<input type="color" value={editing.color || '#64748b'} onChange={(event) => setEditing({ ...editing, color: event.target.value })} /></label>
          <label>สถานะ<select value={String(editing.active)} onChange={(event) => setEditing({ ...editing, active: event.target.value === 'true' })}><option value="true">ใช้งาน</option><option value="false">ปิดใช้งาน</option></select></label>
        </div>
        <label>ประเภทวัสดุที่รองรับ (คั่นด้วยจุลภาค)<input value={editing.waste_stream} onChange={(event) => setEditing({ ...editing, waste_stream: event.target.value })} /></label>
        <label>คำแนะนำ<textarea value={editing.instructions} onChange={(event) => setEditing({ ...editing, instructions: event.target.value })} /></label>
        <div className="dialog-actions"><button type="button" onClick={() => setEditing(null)}>ยกเลิก</button><button className="primary" disabled={busy}>{busy ? 'กำลังบันทึก…' : 'บันทึกถัง'}</button></div>
      </form>
    </Modal>}
  </>;
}
