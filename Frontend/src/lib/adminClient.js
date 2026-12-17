const thaiErrors = {
  mapping_publication_conflict: 'ฉบับที่เผยแพร่เปลี่ยนแล้ว กรุณาโหลดข้อมูลล่าสุดและยืนยันใหม่',
  configuration_content_changed: 'เนื้อหาการตั้งค่าเปลี่ยนแล้ว กรุณาตรวจสอบและยืนยันใหม่',
  draft_revision_conflict: 'ฉบับร่างเปลี่ยนแล้ว กรุณาโหลดข้อมูลล่าสุด',
  activation_revision_conflict: 'ฉบับที่ใช้งานเปลี่ยนแล้ว กรุณาโหลดข้อมูลล่าสุด',
  explicit_administrator_confirmation_required: 'ต้องยืนยันการเผยแพร่อย่างชัดเจน',
  draft_not_found: 'ไม่พบฉบับร่าง กรุณาบันทึกฉบับร่างก่อน',
  ai_revision_not_found: 'ไม่พบฉบับการตั้งค่า AI ที่เลือก',
  published_rulebook_required: 'ต้องเลือกชุดกฎที่เผยแพร่แล้ว',
  configuration_version_not_found: 'ไม่พบฉบับการตั้งค่าในสถานที่นี้',
  legacy_version_requires_explicit_republication: 'ฉบับเก่าต้องสร้างฉบับร่างและเผยแพร่ใหม่',
  configuration_version_conflict: 'มีผู้แก้ไขการตั้งค่าก่อนหน้าแล้ว กรุณาโหลดข้อมูลล่าสุด',
  invalid_mapping_configuration: 'การตั้งค่ากฎไม่ถูกต้อง ตรวจสอบเงื่อนไขและถังปลายทางอีกครั้ง',
  draft_location_mismatch: 'ข้อมูลฉบับร่างไม่ตรงกับสถานที่ที่เลือก',
  configuration_bins_must_match_database: 'ถังในชุดกฎต้องตรงกับถังที่บันทึกไว้ของสถานที่นี้',
  configuration_bin_status_mismatch: 'สถานะถังในชุดกฎไม่ตรงกับสถานะที่บันทึกไว้',
  configuration_bin_metadata_mismatch: 'ชื่อหรือหมายเลขถังในชุดกฎไม่ตรงกับข้อมูลถัง',
  configuration_location_name_mismatch: 'ชื่อสถานที่ในชุดกฎไม่ตรงกับข้อมูลสถานที่',
  location_inactive_or_missing: 'ไม่พบสถานที่ หรือสถานที่นี้ปิดใช้งานอยู่',
  mapping_version_must_change: 'กรุณาใช้หมายเลขฉบับใหม่ก่อนเผยแพร่',
  invalid_request: 'ข้อมูลที่ส่งมาไม่ถูกต้อง',
  location_conflict: 'รหัสสถานที่นี้ถูกใช้แล้ว',
  bin_conflict: 'รหัสหรือหมายเลขถังนี้ถูกใช้แล้ว',
  administrator_required: 'บัญชีนี้ไม่มีสิทธิ์ผู้ดูแลระบบ',
  csrf_failed: 'เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่',
};
export async function adminRequest(path, options = {}) {
  const headers = new Headers(options.headers);
  if (options.method && options.method !== 'GET') {
    const session = await fetch('/api/auth/me', { cache: 'no-store' });
    if (!session.ok) throw new Error('เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่');
    const identity = await session.json();
    headers.set('X-CSRF-Token', identity.csrf_token);
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(path, { ...options, headers, cache: 'no-store' });
  const body = await response.json();
  if (!response.ok) {
    const code=body?.detail?.error||body?.error;const message=thaiErrors[code]||body?.detail?.message||thaiErrors[code]||body?.message||`ทำรายการไม่สำเร็จ (${response.status})`;const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return body;
}
