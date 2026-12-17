'use client';
import { useEffect, useState } from 'react';
import { adminRequest } from '../../src/lib/adminClient';
import { PageHeading, Badge, Notice, Empty, AuditTable } from '@/components/admin/UI';

const statusLabel = { available: 'พร้อมใช้งาน', not_configured: 'ยังไม่ตั้งค่า', restricted: 'จำกัดการใช้งาน' };

export default function AIConfigurationPage() {
  const [catalog, setCatalog] = useState(null);
  const [config, setConfig] = useState(null);
  const [history, setHistory] = useState([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);

  async function load() {
    const [providers, settings, events] = await Promise.all([
      adminRequest('/api/admin/ai/providers'),
      adminRequest('/api/admin/ai/configuration'),
      adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0'),
    ]);
    setCatalog(providers);
    setConfig(settings);
    setHistory(events.items || []);
  }

  useEffect(() => {
    let alive = true;
    load().then(() => { if (alive) setReady(true); }).catch((error) => {
      if (alive) { setMessage(error.message); setReady(true); }
    });
    return () => { alive = false; };
  }, []);

  async function action(testConnection) {
    setBusy(true);
    setMessage('');
    try {
      const payload = { provider: config.provider, model: config.model, timeout_seconds: Number(config.timeout_seconds) };
      if (testConnection) {
        const result = await adminRequest('/api/admin/ai/test-connection', { method: 'POST', body: JSON.stringify(payload) });
        setMessage(result.message);
        const events = await adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0');
        setHistory(events.items || []);
        return; // Keep the unsaved selection in the form after a successful probe.
      }
      await adminRequest('/api/admin/ai/configuration', {
        method: 'PUT', body: JSON.stringify({ ...payload, expected_version: config.version }),
      });
      const [saved, events] = await Promise.all([
        adminRequest('/api/admin/ai/configuration'),
        adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0'),
      ]);
      setConfig(saved);
      setHistory(events.items || []);
      setMessage('บันทึกการตั้งค่าแล้ว — Kiosk ที่มี snapshot ใช้งานอยู่จะยังใช้ค่าเดิมจนกว่าจะเผยแพร่การตั้งค่า Kiosk ใหม่');
    } catch (error) {
      setMessage(`${error.message}${error.status === 409 ? ' โหลดการตั้งค่าล่าสุดก่อนลองอีกครั้ง' : ''}`);
    } finally {
      setBusy(false);
    }
  }

  if (!ready) return <><PageHeading title="ตั้งค่า AI" description="เลือกผู้ให้บริการและโมเดลที่ระบบอนุญาต" /><div className="admin-card">กำลังโหลดการตั้งค่า…</div></>;
  const selectedProvider = catalog?.providers?.find((provider) => provider.id === config?.provider);
  const usable = Boolean(selectedProvider?.enabled && selectedProvider?.models?.includes(config?.model));
  const activeLabel = catalog?.providers?.find((provider) => provider.id === config?.provider)?.label || config?.provider || '—';

  return <>
    <PageHeading title="ตั้งค่า AI" description="เลือกผู้ให้บริการและโมเดลที่ได้รับอนุญาต การเปิดใช้ขึ้นอยู่กับนโยบายของระบบ"><Badge tone="success">การตั้งค่าจากระบบ</Badge></PageHeading>
    {message && <Notice>{message}</Notice>}
    {config && catalog ? <>
      <div className="admin-grid ai-summary">
        <div className="stat-card"><span>ผู้ให้บริการที่ระบบเลือก</span><strong>{activeLabel}</strong><small>อ่านจากการตั้งค่าที่บันทึกในระบบ</small></div>
        <div className="stat-card"><span>โมเดลหรือ deployment ที่ใช้งาน</span><strong className="model-value">{config.model || 'ยังไม่ตั้งค่า'}</strong><small>{`ฉบับการตั้งค่า ${config.version}`}</small></div>
        <div className="stat-card"><span>สถานะการประมวลผล</span><strong>{statusLabel[selectedProvider?.status] || (usable ? 'พร้อมใช้งาน' : 'ไม่พร้อมใช้งาน')}</strong><small>{selectedProvider?.reason || 'ระบบยังไม่มีข้อมูลสถานะผู้ให้บริการ'}</small></div>
      </div>

      <div className="ai-layout">
        <section className="admin-card">
          <div className="section-heading"><div><h2>ตั้งค่าผู้ให้บริการ</h2><p>ที่อยู่ระบบและข้อมูลลับจัดการโดยเซิร์ฟเวอร์</p></div><Badge tone={selectedProvider?.enabled ? 'success' : 'warning'}>{statusLabel[selectedProvider?.status] || 'ไม่พร้อมใช้งาน'}</Badge></div>
          <form onSubmit={(event) => { event.preventDefault(); action(false); }}>
            <label>ผู้ให้บริการ AI
              <select value={config.provider} disabled={busy} onChange={(event) => {
                const next = catalog.providers.find((provider) => provider.id === event.target.value);
                setConfig({ ...config, provider: next.id, model: next.models?.[0] || '' });
                setMessage('');
              }}>
                {catalog.providers.map((provider) => <option key={provider.id} value={provider.id}>
                  {provider.label} · {statusLabel[provider.status] || (provider.enabled ? 'พร้อมใช้งาน' : 'จำกัดการใช้งาน')}
                </option>)}
              </select>
            </label>
            <label>โมเดลหรือ deployment ที่อนุญาต
              <select value={config.model || ''} disabled={busy || !selectedProvider?.models?.length} onChange={(event) => setConfig({ ...config, model: event.target.value })}>
                {!selectedProvider?.models?.length && <option value="">ไม่มี deployment นี้ในรายการที่เซิร์ฟเวอร์อนุญาต</option>}
                {selectedProvider?.models?.map((model) => <option key={model} value={model}>{model}</option>)}
              </select>
            </label>
            <label>เวลารอคำตอบ (5–180 วินาที)<input type="number" min="5" max="180" required value={config.timeout_seconds} disabled={busy} onChange={(event) => setConfig({ ...config, timeout_seconds: event.target.value })} /></label>
            <div className="field-readonly"><span>เกณฑ์ความมั่นใจ</span><strong>กำหนดแยกตามชุดกฎของสถานที่</strong><small>เกณฑ์นี้อยู่ในการตั้งค่าการคัดแยกของแต่ละสถานที่</small></div>
            <div className="field-readonly"><span>ปรับปรุงล่าสุด</span><strong>{history[0]?.created_at || 'ไม่มีข้อมูล'}</strong></div>
            {!selectedProvider?.enabled && <div className="admin-notice warning-notice"><strong>{statusLabel[selectedProvider?.status] || 'จำกัดการใช้งาน'}:</strong> {selectedProvider?.reason || 'ผู้ให้บริการนี้ยังไม่ได้รับอนุญาตจากระบบ'} การเลือกผู้ให้บริการไม่ได้เป็นการอนุมัติให้ประมวลผล ระบบจะเปิดให้บันทึกและทดสอบเมื่อเซิร์ฟเวอร์อนุญาตแล้ว</div>}
            <div className="dialog-actions">
              <button type="button" disabled={busy} onClick={() => load().catch((error) => setMessage(error.message))}>โหลดค่าที่บันทึกไว้อีกครั้ง</button>
              <button type="button" disabled={busy || !usable} onClick={() => action(true)}>ทดสอบการเชื่อมต่อ (ไม่ส่งภาพ)</button>
              <button type="submit" className="primary" disabled={busy || !usable || !config.model}>บันทึกการตั้งค่า</button>
            </div>
            <p className="helper">ระบบบันทึกการเปลี่ยนแปลงเป็นฉบับ การทดสอบนี้ไม่ส่งภาพ และระบบจะไม่สลับผู้ให้บริการเอง</p>
          </form>
        </section>

        <section className="admin-card">
          <h2>รายการผู้ให้บริการและสิทธิ์ใช้งาน</h2>
          <p>การเลือกผู้ให้บริการแยกจากสิทธิ์ประมวลผล</p>
          {catalog.providers.map((provider) => <div key={provider.id} className="provider-row">
            <div><strong>{provider.label}</strong><small>{provider.models?.length ? provider.models.join(', ') : 'ไม่มีโมเดลหรือ deployment ในรายการของเซิร์ฟเวอร์'}</small><small>{provider.reason}</small></div>
            <Badge tone={provider.enabled ? 'success' : 'warning'}>{statusLabel[provider.status] || (provider.enabled ? 'พร้อมใช้งาน' : 'จำกัดการใช้งาน')}</Badge>
          </div>)}
          <div className="admin-notice subtle"><strong>เงื่อนไข Azure OpenAI:</strong> เซิร์ฟเวอร์ต้องกำหนด deployment ที่อนุญาต เปิดสิทธิ์ประมวลผล และตั้งค่า HTTPS endpoint กับ API key ฝั่งเซิร์ฟเวอร์ หน้านี้จะไม่เปิดเผย endpoint หรือข้อมูลลับ</div>
        </section>
      </div>

      <section className="admin-card no-pad"><div className="section-heading padded"><div><h2>ประวัติการเปลี่ยนแปลง</h2><p>รายการแก้ไขและทดสอบการเชื่อมต่อ</p></div><Badge>มีบันทึกตรวจสอบ</Badge></div>{history.length ? <AuditTable items={history} /> : <Empty title="ยังไม่มีรายการเปลี่ยนแปลง">ไม่พบรายการ</Empty>}</section>
    </> : <Empty title="ไม่สามารถโหลดการตั้งค่า">{message || 'ไม่สามารถโหลดการตั้งค่าจากเซิร์ฟเวอร์ได้'}</Empty>}
  </>;
}
