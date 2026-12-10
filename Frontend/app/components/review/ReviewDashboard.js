'use client';

import Link from 'next/link';
import { adminRequest } from '@/lib/adminClient';
import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  buildReviewImageUrl,
  formatCategory,
  formatMetric,
  REVIEW_CATEGORIES,
} from '@/lib/reviewDashboard';
import styles from '../../review/review.module.css';

const EMPTY_METRICS = {
  total_scans: 0,
  pending_reviews: 0,
  reviewed_samples: 0,
  unreviewable_samples: 0,
  classification_accuracy: { value: null },
  bin_recommendation_accuracy: { value: null },
  latency_ms: { total: { mean: null, p50: null, p95: null } },
  error_counts: { api_errors: 0 },
  categories: REVIEW_CATEGORIES,
  confusion_matrix: { categories: REVIEW_CATEGORIES, matrix: {} },
  per_category: {},
};

const readJson = adminRequest;

function Field({ label, children }) {
  return <label className={styles.field}><span>{label}</span>{children}</label>;
}

function Metric({ label, value, warning }) {
  return <div className={styles.metric}>
    <span className={styles.metricLabel}>{label}</span>
    <strong className={styles.metricValue}>{value}</strong>
    {warning && <div className={styles.warning}>ตัวอย่างยังมีจำนวนน้อย</div>}
  </div>;
}

function Fact({ label, value }) {
  return <div className={styles.fact}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>;
}

function Status({ value, error }) {
  const labels={pending:'รอตรวจทาน',reviewed:'ตรวจทานแล้ว',unreviewable:'ตรวจทานไม่ได้',success:'สำเร็จ',unknown:'ไม่ทราบผล',missing_mapping:'ไม่พบถังปลายทาง',api_error:'ระบบขัดข้อง',classification_error:'จำแนกไม่สำเร็จ',mapping_error:'จับคู่ถังไม่สำเร็จ',classification_and_mapping_error:'จำแนกและจับคู่ถังไม่สำเร็จ'};
  const className = error ? styles.error : `${styles.status} ${value || ''}`;
  return <span className={className}>{labels[value]||value||'—'}</span>;
}

export default function ReviewDashboard({ mode = 'queue' }) {
  const [metrics, setMetrics] = useState(EMPTY_METRICS);
  const [items, setItems] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [filters, setFilters] = useState({
    review_status: 'pending',
    predicted_category: '',
    location_id: '',
    date_from: '',
    date_to: '',
    error_type: 'all',
  });
  const [reviewerId, setReviewerId] = useState('');
  const [category, setCategory] = useState('paper');
  const [note, setNote] = useState('');
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    adminRequest('/api/auth/me').then((identity) => setReviewerId(identity.username))
      .catch(() => setError('เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่'));
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const query = new URLSearchParams();
      if (mode === 'queue') {
        Object.entries(filters).forEach(([key, value]) => {
          if (key !== 'error_type' && value) query.set(key, value);
        });
        query.set('limit', '100');
      } else if (filters.error_type && filters.error_type !== 'all') {
        query.set('error_type', filters.error_type);
      }
      const [metricBody, listBody] = await Promise.all([
        readJson('/api/review/metrics'),
        readJson(`/api/review/${mode === 'queue' ? 'queue' : 'errors'}?${query.toString()}`),
      ]);
      setMetrics(metricBody || EMPTY_METRICS);
      setItems(listBody?.items || []);
      setSelectedId((current) => (listBody?.items || []).some((item) => item.request_id === current)
        ? current
        : listBody?.items?.[0]?.request_id || null);
    } catch (loadError) {
      setError(loadError.message || 'ไม่สามารถโหลดข้อมูลผู้ตรวจสอบได้');
    } finally {
      setLoading(false);
    }
  }, [filters, mode]);

  useEffect(() => { load(); }, [load]);

  const selected = useMemo(
    () => items.find((item) => item.request_id === selectedId) || null,
    [items, selectedId],
  );

  useEffect(() => {
    if (selected?.review?.ground_truth_waste_category) {
      setCategory(selected.review.ground_truth_waste_category);
    } else if (selected?.waste_category && selected.waste_category !== 'unknown') {
      setCategory(selected.waste_category);
    }
    setNote(selected?.review?.note || '');
  }, [selected]);

  function updateFilter(name, value) {
    setFilters((current) => ({ ...current, [name]: value }));
  }

  async function submit(action) {
    if (!selected) return;
    const cleanReviewerId = reviewerId.trim();
    if (!cleanReviewerId) {
      setError('กรุณาระบุรหัสผู้ตรวจสอบก่อนบันทึก');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await readJson(`/api/review/annotations/${encodeURIComponent(selected.request_id)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reviewer_id: cleanReviewerId,
          review_action: action,
          category: action === 'label' ? category : null,
          note: note.trim() || null,
          expected_revision: selected.review?.revision || 0,
        }),
      });
      setNote('');
      await load();
    } catch (submitError) {
      setError(submitError.message || 'บันทึกการตรวจสอบไม่สำเร็จ กรุณาโหลดข้อมูลใหม่');
    } finally {
      setSubmitting(false);
    }
  }

  const sampleWarning = Boolean(metrics.sample_size_warning);
  const displayCategories = metrics.categories?.length ? metrics.categories : REVIEW_CATEGORIES;
  const matrix = metrics.confusion_matrix?.matrix || {};
  const labelAction = selected && category === selected.waste_category ? 'confirm' : 'correct';

  return <div className={styles.reviewShell}>
    <header className={styles.header}>
      <div>
        <h1>ตรวจทานและประเมินผล</h1>
        <p>การตรวจทานข้อมูลจริงภายในระบบ · สถานที่ {metrics.location_id || '—'} · mapping {metrics.mapping_version || '—'}</p>
      </div>
      <nav className={styles.nav} aria-label="เมนูตรวจทาน">
        <Link href="/review">คิวตรวจทาน</Link>
        <Link href="/review/errors">ตรวจสอบรายการผิดพลาด</Link>
        <Link href="/">หน้าคัดแยก</Link>
      </nav>
    </header>

    <main className={styles.content}>
      <section className={styles.metrics} aria-label="ตัวชี้วัดการประเมิน">
        <Metric label="จำนวนรายการทั้งหมด" value={metrics.total_scans ?? 0} />
        <Metric label="รอตรวจทาน" value={metrics.pending_reviews ?? 0} />
        <Metric label="ตรวจทานแล้ว" value={metrics.reviewed_samples ?? 0} warning={sampleWarning} />
        <Metric label="ความถูกต้องของการจำแนก" value={formatMetric(metrics.classification_accuracy?.value)} warning={sampleWarning} />
        <Metric label="ความถูกต้องของถังปลายทาง" value={formatMetric(metrics.bin_recommendation_accuracy?.value)} warning={sampleWarning} />
        <Metric label="ข้อผิดพลาดจากระบบ" value={metrics.error_counts?.api_errors ?? 0} />
      </section>

      <section className={styles.panel} style={{ marginBottom: 18 }}>
        <div className={styles.toolbar} style={{ margin: 0, padding: 0, border: 0, boxShadow: 'none' }}>
          {mode === 'queue' && <Field label="สถานะตรวจทาน"><select value={filters.review_status} onChange={(event) => updateFilter('review_status', event.target.value)}>
            <option value="all">ทั้งหมด</option><option value="pending">รอตรวจทาน</option><option value="reviewed">ตรวจทานแล้ว</option><option value="unreviewable">ตรวจทานไม่ได้</option>
          </select></Field>}
          {mode === 'errors' && <Field label="ประเภทข้อผิดพลาด"><select value={filters.error_type} onChange={(event) => updateFilter('error_type', event.target.value)}>
            <option value="all">ข้อผิดพลาดทั้งหมด</option><option value="classification_error">การจำแนก</option><option value="mapping_error">การจับคู่ถัง</option><option value="classification_and_mapping_error">การจำแนกและการจับคู่ถัง</option><option value="api_error">ข้อผิดพลาดจากระบบ</option>
          </select></Field>}
          <Field label="ประเภทที่ระบบคาดการณ์"><select value={filters.predicted_category} onChange={(event) => updateFilter('predicted_category', event.target.value)}>
            <option value="">ทุกประเภท</option>{displayCategories.map((item) => <option key={item} value={item}>{formatCategory(item)}</option>)}
          </select></Field>
          <Field label="สถานที่"><input value={filters.location_id} onChange={(event) => updateFilter('location_id', event.target.value)} placeholder="ICT-001" /></Field>
          <Field label="ตั้งแต่วันที่"><input type="date" value={filters.date_from} onChange={(event) => updateFilter('date_from', event.target.value)} /></Field>
          <Field label="ถึงวันที่"><input type="date" value={filters.date_to} onChange={(event) => updateFilter('date_to', event.target.value)} /></Field>
          <Field label="รหัสผู้ตรวจทาน"><input value={reviewerId} readOnly aria-label="ผู้ตรวจทานที่เข้าสู่ระบบ" /></Field>
          <button className={`${styles.button} ${styles.secondary}`} type="button" onClick={load} disabled={loading}>โหลดข้อมูลใหม่</button>
        </div>
      </section>

      {error && <div className={styles.error} role="alert">{error}</div>}

      <div className={styles.grid}>
        <section className={styles.panel}>
          <h2>{mode === 'errors' ? 'รายการที่ต้องตรวจสอบ' : 'คิวตรวจทาน'} <span className={styles.subtle}>({items.length})</span></h2>
          {loading ? <div className={styles.empty}>กำลังโหลดข้อมูลตรวจทาน…</div> : items.length === 0 ? <div className={styles.empty}>ไม่พบรายการตามตัวกรองนี้</div> : <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead><tr><th>เวลา</th><th>ผลที่ระบบคาดการณ์</th><th>สถานะ</th><th>ความมั่นใจ</th><th>ถัง</th></tr></thead>
              <tbody>{items.map((item) => <tr key={item.request_id} className={`${styles.clickable} ${item.request_id === selectedId ? styles.selected : ''}`} onClick={() => setSelectedId(item.request_id)}>
                <td>{String(item.timestamp || '—').replace('T', ' ').slice(0, 16)}</td>
                <td>{formatCategory(item.waste_category)}</td>
                <td><Status value={mode === 'errors' ? item.error?.error_type : item.review?.status} error={mode === 'errors' && item.error?.error_type === 'api_error'} /></td>
                <td>{formatMetric(item.confidence)}</td>
                <td>{item.bin_number ?? '—'} {item.bin_name ? `· ${item.bin_name}` : ''}</td>
              </tr>)}</tbody>
            </table>
          </div>}
        </section>

        <section className={styles.panel}>
          <h2>รายละเอียดรายการ</h2>
          {!selected ? <div className={styles.empty}>เลือกรายการเพื่อดูภาพและตรวจทานข้อมูล</div> : <div className={styles.detail}>
            <div>{selected.image_available && buildReviewImageUrl(selected.image_id) ? <img className={styles.image} src={buildReviewImageUrl(selected.image_id)} alt="ภาพรายการคัดแยก" /> : <div className={styles.imageMissing}>ไม่มีภาพ สามารถระบุว่ารายการนี้ตรวจทานไม่ได้</div>}</div>
            <div>
              <dl className={styles.facts}>
                <Fact label="รหัสคำขอ" value={selected.request_id} />
                <Fact label="เวลา" value={selected.timestamp} />
                <Fact label="สถานที่" value={selected.location_id} />
                <Fact label="วัตถุ" value={selected.object_name_th} />
                <Fact label="ประเภทจากโมเดล" value={formatCategory(selected.waste_category)} />
                <Fact label="ความมั่นใจ" value={formatMetric(selected.confidence)} />
                <Fact label="สถานะการประมวลผล" value={selected.status} />
                <Fact label="สถานะการจำแนก" value={selected.classification_status} />
                <Fact label="ถังที่แนะนำ" value={selected.bin_number ? `${selected.bin_number} · ${selected.bin_name || ''}` : 'ไม่มีข้อมูล'} />
                <Fact label="ถังที่ควรใช้" value={selected.expected_bin ? `${selected.expected_bin.bin_number} · ${selected.expected_bin.bin_name}` : '—'} />
                <Fact label="พบเศษอาหาร" value={selected.has_food_scraps === true ? 'true' : selected.has_food_scraps === false ? 'false' : '—'} />
                <Fact label="เวลาประมวลผล" value={selected.inference_latency_ms != null ? `${selected.inference_latency_ms} ms` : '—'} />
                <Fact label="เวลาประมวลผลรวม" value={selected.total_latency_ms != null ? `${selected.total_latency_ms} ms` : '—'} />
                <Fact label="สถานะตรวจทาน" value={selected.review?.status} />
                <Fact label="การจับคู่ถัง version" value={selected.mapping_version} />
              </dl>
              {mode === 'errors' && <div className={styles.subtle}>ผลที่ผู้ตรวจทานยืนยัน: {formatCategory(selected.error?.actual_category)} · {selected.error?.error_type}</div>}
              <div className={styles.reviewForm}>
                <Field label="ประเภทที่ถูกต้อง"><select value={category} onChange={(event) => setCategory(event.target.value)}>
                  {displayCategories.map((item) => <option key={item} value={item}>{formatCategory(item)}</option>)}
                </select></Field>
                <label className={styles.field} style={{ marginTop: 10 }}><span>บันทึกเพิ่มเติม (ไม่บังคับ)</span><textarea className={styles.note} rows="3" value={note} onChange={(event) => setNote(event.target.value)} maxLength={2000} /></label>
                <div className={styles.actions}>
                  <button className={styles.button} type="button" disabled={submitting || selected.review?.status === 'unreviewable'} onClick={() => submit('label')}>{labelAction === 'confirm' ? 'ยืนยันผลการคัดแยก' : 'บันทึกการแก้ไข'}</button>
                  <button className={`${styles.button} ${styles.danger}`} type="button" disabled={submitting} onClick={() => submit('unreviewable')}>ระบุว่าตรวจทานไม่ได้</button>
                  <button className={`${styles.button} ${styles.secondary}`} type="button" disabled={submitting} onClick={() => submit('skip')}>ข้ามรายการ</button>
                </div>
              </div>
            </div>
          </div>}
        </section>
      </div>

      <section className={styles.panel} style={{ marginTop: 18 }}>
        <h2>ตารางเปรียบเทียบผล</h2>
        {metrics.reviewed_samples === 0 ? <div className={styles.empty}>ยังไม่มีรายการที่ตรวจทานแล้ว</div> : <div className={styles.matrix}><table className={styles.table}><thead><tr><th>ผลจริง \ ผลที่ระบบคาดการณ์</th>{displayCategories.map((categoryName) => <th key={categoryName}>{formatCategory(categoryName)}</th>)}</tr></thead><tbody>{displayCategories.map((actual) => <tr key={actual}><th>{formatCategory(actual)}</th>{displayCategories.map((predicted) => <td key={predicted}>{matrix?.[actual]?.[predicted] || 0}</td>)}</tr>)}</tbody></table></div>}
        <p className={styles.subtle}>เวลารวม: เฉลี่ย {formatMetric(metrics.latency_ms?.total?.mean)} ms · P50 {formatMetric(metrics.latency_ms?.total?.p50)} ms · P95 {formatMetric(metrics.latency_ms?.total?.p95)} ms. ข้อผิดพลาดจากระบบแสดงแยกต่างหาก</p>
      </section>
    </main>
  </div>;
}
