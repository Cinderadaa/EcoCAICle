'use client';
import Link from 'next/link';
import { useState } from 'react';
import { useWorkspace } from '@/components/admin/AdminWorkspace';
import { adminRequest } from '../../../src/lib/adminClient';
import { PageHeading, Badge, Modal, Notice, Empty } from '@/components/admin/UI';

export default function Locations() {
  const { locations, refreshLocations } = useWorkspace();
  const [q, setQuery] = useState('');
  const [status, setStatus] = useState('all');
  const [editing, setEditing] = useState(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const rows = locations.filter((location) =>
    (location.id + location.name).toLowerCase().includes(q.toLowerCase())
    && (status === 'all' || String(location.enabled) === status));

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      const body = {
        id: editing.id,
        name: editing.name,
        description: editing.description,
        active: editing.enabled,
        timezone: editing.timezone || 'UTC',
      };
      await adminRequest(`/api/admin/locations${editing.original ? `/${encodeURIComponent(editing.original)}` : ''}`, {
        method: editing.original ? 'PUT' : 'POST',
        body: JSON.stringify(body),
      });
      await refreshLocations();
      setEditing(null);
      setMessage('บันทึกสถานที่แล้ว เพิ่มถังและเผยแพร่ชุดกฎก่อนเริ่มใช้งาน');
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  function editLocation(location = null) {
    setEditing(location ? {
      id: location.id,
      original: location.id,
      name: location.name,
      description: location.description,
      enabled: location.enabled,
      timezone: location.timezone,
    } : { id: '', name: '', description: '', enabled: false, timezone: 'Asia/Bangkok' });
  }

  return <>
    <PageHeading title="จัดการสถานที่" description="เพิ่ม แก้ไข และเปิดหรือปิดใช้งานสถานที่คัดแยก">
      <button className="primary" onClick={() => editLocation()}>+ เพิ่มสถานที่</button>
    </PageHeading>

    <div className="stat-grid">
      <div className="stat-card"><span>สถานที่ทั้งหมด</span><strong>{locations.length}</strong><small>บันทึกในฐานข้อมูลแล้ว</small></div>
      <div className="stat-card"><span>เปิดใช้งาน</span><strong>{locations.filter((location) => location.enabled).length}</strong><small>พร้อมตั้งค่าการคัดแยก</small></div>
      <div className="stat-card"><span>การตั้งค่า</span><strong>แยกตามสถานที่</strong><small>แต่ละแห่งมีถังและกฎของตนเอง</small></div>
    </div>
    <Notice>{message}</Notice>

    <section className="location-list-tools" aria-label="ค้นหาและกรองสถานที่">
      <label>ค้นหาสถานที่<input type="search" aria-label="ค้นหาสถานที่" placeholder="พิมพ์ชื่อหรือรหัสสถานที่" value={q} onChange={(event) => setQuery(event.target.value)} /></label>
      <label>สถานะ<select aria-label="กรองสถานะสถานที่" value={status} onChange={(event) => setStatus(event.target.value)}><option value="all">ทุกสถานะ</option><option value="true">เปิดใช้งาน</option><option value="false">ปิดใช้งาน</option></select></label>
      <span>{rows.length} จาก {locations.length} สถานที่</span>
    </section>

    {rows.length ? <div className="location-card-grid">
      {rows.map((location) => <article className="location-card" key={location.id}>
        <header className="location-card-header">
          <div className="location-card-title"><span className="location-card-mark" aria-hidden="true">⌖</span><div>
            <h2>{location.name}</h2><small>{location.id}</small>
          </div></div>
          <Badge tone={location.enabled ? 'success' : ''}>{location.enabled ? 'เปิดใช้งาน' : 'ปิดใช้งาน'}</Badge>
        </header>
        <p className="location-card-description">{location.description || 'ไม่มีรายละเอียดเพิ่มเติม'}</p>
        <div className="location-card-facts">
          <div><strong>{location.bins.length}</strong><span>ถัง</span></div>
          <div><strong>{location.published_version || '—'}</strong><span>ฉบับเผยแพร่</span></div>
          <div><strong>{location.draft ? 'มี' : '—'}</strong><span>ฉบับร่าง</span></div>
        </div>
        <footer className="location-card-actions">
          <Link className="button primary" href={`/back-office/locations/${encodeURIComponent(location.id)}`}>ดูรายละเอียด</Link>
          <button type="button" onClick={() => editLocation(location)}>แก้ไขสถานที่</button>
        </footer>
      </article>)}
    </div> : <div className="admin-card"><Empty title={locations.length ? 'ไม่พบสถานที่' : 'ยังไม่มีสถานที่'}>{locations.length ? 'ลองเปลี่ยนคำค้นหาหรือตัวกรอง' : 'เพิ่มสถานที่เพื่อเริ่มตั้งค่าการคัดแยก'}</Empty></div>}

    {editing && <Modal title={editing.original ? 'แก้ไขสถานที่' : 'เพิ่มสถานที่'} onClose={() => setEditing(null)}>
      <form onSubmit={save}>
        <Notice>ข้อมูลสถานที่จะบันทึกไว้ในฐานข้อมูลกลาง การปิดใช้งานจะไม่ลบประวัติการคัดแยก</Notice>
        <div className="admin-grid">
          <label>รหัสสถานที่<input required pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,62}" disabled={!!editing.original} value={editing.id} onChange={(event) => setEditing({ ...editing, id: event.target.value })} /></label>
          <label>ชื่อสถานที่<input required value={editing.name} onChange={(event) => setEditing({ ...editing, name: event.target.value })} /></label>
          <label>เขตเวลา<input required value={editing.timezone} onChange={(event) => setEditing({ ...editing, timezone: event.target.value })} /></label>
          <label>สถานะ<select value={String(editing.enabled)} onChange={(event) => setEditing({ ...editing, enabled: event.target.value === 'true' })}><option value="true">เปิดใช้งาน</option><option value="false">ปิดใช้งาน</option></select></label>
        </div>
        <label>รายละเอียด<textarea value={editing.description} onChange={(event) => setEditing({ ...editing, description: event.target.value })} /></label>
        <div className="dialog-actions"><button type="button" onClick={() => setEditing(null)}>ยกเลิก</button><button type="submit" className="primary" disabled={busy}>{busy ? 'กำลังบันทึก…' : 'บันทึกสถานที่'}</button></div>
      </form>
    </Modal>}
  </>;
}
