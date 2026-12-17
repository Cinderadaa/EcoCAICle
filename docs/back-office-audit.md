# Back Office: ผลตรวจสถานะก่อน implementation

> รายงานนี้เป็น audit ก่อนแก้ฟีเจอร์ ไม่ใช่สถานะล่าสุด ดูผล implementation และ verification ที่ `docs/back-office-mvp-implementation.md`

## ขอบเขตหลักฐาน

ตรวจ UI → Next.js proxy → FastAPI → SQLite และรันเบราว์เซอร์ Chromium desktop/mobile กับเซิร์ฟเวอร์และฐานข้อมูลชั่วคราว ไม่แตะ production ไม่ส่งภาพหรือเรียกผู้ให้บริการ AI จริง ไม่ได้แก้โค้ดฟีเจอร์เพื่อให้ผลตรวจผ่าน

ผลนี้อ้างอิง working tree รวมไฟล์ backend/schema v5 ที่ยังไม่ commit ไม่ใช่การรับรองว่า production deploy โค้ดชุดเดียวกันแล้ว

## สรุปสถานะ

| ฟีเจอร์ | สถานะที่ยืนยันได้ | ข้อจำกัดของหลักฐาน |
|---|---|---|
| Login/logout, session, CSRF | เส้นทาง auth ทำงานในระบบทดสอบ; หน้า/API ปฏิเสธผู้ไม่มี session | Corporate OAuth ใช้ผู้ให้บริการจำลอง ไม่ได้ทดสอบบัญชีบริษัทจริง |
| AI Configuration | **เชื่อมครบสำหรับอ่าน/บันทึก/version/history**; UI บันทึก timeout แล้ว reload ยังได้ค่าเดิม; runner ยืนยันค่ากับ session คงอยู่หลัง restart backend | ยังไม่ใช่การยืนยัน inference จาก provider จริง |
| Provider/model selection และ connection test | มี UI/API และการตรวจ policy ฝั่ง backend | Browser tests ของ connection/Azure ใช้ mock; ยังรับรองการเชื่อมต่อบริการจริงไม่ได้ |
| สถานที่ | **ยืนยันเพิ่มผ่าน UI → proxy → backend → DB และ reload ได้**; มีฟอร์มแก้ไข/เปิดปิดและ API รองรับ | ยังไม่ได้ทดสอบทุกกรณี edit/ปิดใช้งานผ่าน browser ใน audit นี้ |
| ถัง | **ยืนยันเพิ่มถังแยกสถานที่ผ่าน UI และ reload ได้**; มีฟอร์มแก้ไขสถานะ/metadata | การบันทึกถังไม่ใช่การเผยแพร่กฎใหม่; ยังไม่ทดสอบทุกกรณีแก้ไขผ่าน browser |
| Rulebook draft | **บันทึกผ่าน UI และ reload พบฉบับร่างได้** | สถานที่ใหม่ยังต้องนำเข้าการตั้งค่า JSON เต็มเพื่อเริ่มชุดกฎ ไม่มี wizard สร้างครบตั้งแต่ศูนย์ |
| Rulebook validation | **ปุ่ม UI เรียก backend แล้วได้รับผลตรวจได้** | ไม่เท่ากับพร้อม publish: validation ไม่ตรวจ publication contract/ฐานข้อมูลครบเท่า publish |
| Rulebook simulation | **ยังใช้ผ่าน UI กับชุดกฎ ICT-001 ปัจจุบันไม่ได้: HTTP 413** | Backend มี simulation implementation แต่ proxy ปฏิเสธ payload ก่อนถึง backend |
| Rulebook Publish | **UI ยังเชื่อมไม่ครบ** | UI ไม่ส่ง confirmation/hash/previous version ตาม backend contract; ส่ง payload เดียวกันตรง backend ได้ 422 |
| Rulebook rollback | **UI ยังเชื่อมไม่ครบจากการตรวจ contract** | UI ส่ง `{}` แต่ backend บังคับ PublicationConfirmation; ยังไม่ได้คลิก rollback E2E |
| Kiosk Configuration / activation / rollback / deactivate | **Backend มีจริงและ integration tests ผ่าน แต่ยังไม่มี UI เชื่อม** | Next.js proxy ไม่ allow `/locations/{id}/kiosk...`; browser เรียก GET ได้ 404 |
| ประวัติการคัดแยก | มี UI, proxy, backend และ tests แต่ยังไม่รับรอง live end-to-end | Browser history tests ใช้ mock; หน้า `/back-office/scan-history` ต้องเปิด `ECOAICLE_SCAN_HISTORY_ENABLED=1` ฝั่ง frontend ด้วย |
| Review / รายการที่ต้องแก้ไข | มี UI/API/backend tests | Browser queue/annotation tests ใช้ mock ไม่ใช่การแก้ annotation จริงผ่าน UI ถึง DB |
| Audit logs | มีหน้าเรียก `/api/admin/audit-logs` จริง และ backend audit tests | Browser ยืนยัน AI history แล้ว แต่ยังไม่มี browser assertion เฉพาะหน้า audit logs ใน audit นี้; UI โหลด 100 รายการแรก |

## จุดเชื่อมที่ขาดและหลักฐานโค้ด

### 1. Publish/rollback ใช้ API contract คนละฉบับ

- `Frontend/app/back-office/rulebooks/page.js`: `confirm-publish` ส่ง `{config: cfg}`; `confirm-rollback` ส่ง `{}`
- `Backend/internal_api/back_office.py`: `PublicationConfirmation` ต้องมี `confirmed`, `content_hash` (64 ตัวอักษร), `expected_previous_version`; `MappingPublicationPayload` เพิ่ม `config`
- `Backend/internal_api/back_office_config.py`: `publish()` ตรวจ confirmation ที่ผูกกับเนื้อหา, previous version และความสอดคล้องกับฐานข้อมูล ก่อนเขียนแบบ transaction
- Browser audit กดเผยแพร่และยืนยันจริง พบ request ไม่สำเร็จและ `published_version` ไม่เปลี่ยน; ส่ง payload เดียวกันตรง backend ได้ `422 invalid_request`
- ไม่ควรแก้ด้วยการลดข้อบังคับ backend: UI ต้องเตรียม confirmation/hash/version ให้ตรง contract

### 2. Proxy จำกัด body 8 KiB

- `Frontend/src/lib/adminProxy.js`: `boundedText(request, maxBytes = 8192)`; เกินขนาดตอบ `413 request_too_large`
- Backend `parse_body()` อนุญาตถึง 1 MiB จึงมีเพดานต่างกัน
- Browser audit ของ ICT-001: draft และ validate ผ่าน แต่ simulation ที่เพิ่ม `attributes` ได้ 413
- Publish เพิ่ม version ใหม่ใน payload และอาจชนเพดานเดียวกันก่อนถึง validation ของ backend
- จึงต้องจัดการทั้งขนาด payload และ publication contract ไม่ใช่แก้อย่างใดอย่างหนึ่ง

### 3. Kiosk Configuration ยังเป็น backend-only

- `Backend/internal_api/kiosk_configuration.py` มี draft/validate/publish/snapshot/activation และ version history
- `Backend/internal_api/back_office.py` register เส้นทาง `/admin/locations/{id}/kiosk...`
- `Frontend/app/api/admin/[...path]/route.js` ไม่ allow kiosk paths และไม่มีหน้าจอจัดการ lifecycle นี้
- Browser audit ยืนยัน `/api/admin/locations/ICT-001/kiosk` ตอบ 404
- Backend integration tests ครอบคลุม publication confirmation, immutable snapshot, concurrency, rollback/deactivate, provenance และ HTTP auth/CSRF
- เมื่อมี active kiosk snapshot แล้ว การแก้ global AI หรือ publish rulebook อย่างเดียวไม่เปลี่ยน snapshot ที่ใช้งาน ต้องเผยแพร่/activate kiosk configuration ใหม่ด้วย (`app.py` และ `test_drafts_and_global_ai_edits_do_not_change_active_inference`)
- ข้อความ UI ที่บอกว่าแก้ AI/เผยแพร่กฎแล้วคำขอถัดไปเปลี่ยนทันทีจึงไม่ถูกต้องเสมอใน lifecycle ใหม่

## ผลทดสอบที่รันใหม่

- `npm --prefix Frontend run build`: ผ่าน
- `.venv/bin/python tests/backend/run_tests.py --suite all --report-dir /tmp/back-office-audit/backend`: **236/237 ผ่าน**, 1 failure
- Failure: `ReleaseContract.test_deployment_uses_the_single_two_service_compose_contract` — ไม่พบ `PRODUCTION_SCHEMA_V4_VERIFIED` ใน `Deploy-Jenkinsfile`; เป็น deployment-contract gap ไม่ใช่ Publish UI ผ่านแล้ว
- `node tests/frontend/run-tests.mjs`: **57/57 ผ่าน**
- `.venv/bin/python tests/frontend/run_e2e.py`: **84/84 ผ่าน** (desktop/mobile)
- ใน 84 รายการมี audit tests เพิ่ม 6 executions ที่ยืนยันทั้งการบันทึกจริงและ known gaps; ผลผ่านไม่ได้แปลว่า Publish/simulation ใช้งานสำเร็จ

หลักฐาน:
- `tests/frontend/e2e/back-office-audit.spec.js` — audit ที่เพิ่มครั้งนี้
- `tests/frontend/e2e/back-office.spec.js` — AI save/history/auth และ mocked connection test
- `tests/backend/integration/test_kiosk_configuration.py` — backend lifecycle/HTTP/security
- `tests/backend/integration/test_request_local_mapping.py` — request-local snapshot ระหว่าง publish
- `test-artifacts/e2e/summary.json`, `test-artifacts/e2e/junit.xml` — ผล browser run ล่าสุด
- `/tmp/back-office-audit/` — log build/backend/frontend/browser ของการตรวจครั้งนี้ (ชั่วคราว)

## ข้อสรุปเพื่อวางงานต่อ

**AI Configuration ไม่ใช่แค่โค้ดบางส่วน: บันทึกและอ่านกลับผ่าน UI/Backend ได้จริงในระบบทดสอบ แต่ Publish และ Kiosk Configuration ยังห้ามนับว่าพร้อมใช้งานจาก Back Office UI**

ลำดับแก้ที่แนะนำ: (1) ปรับ proxy body limit อย่างมีขอบเขต (2) ต่อ publication/rollback contract ให้ครบ (3) ทำ UI/proxy ของ kiosk lifecycle และแก้ข้อความผลต่อ runtime (4) เพิ่ม happy-path browser test ที่ publish/activate แล้วตรวจคำขอถัดไปจริง (5) ตรวจ deployment/migration contract ก่อน UAT/production
