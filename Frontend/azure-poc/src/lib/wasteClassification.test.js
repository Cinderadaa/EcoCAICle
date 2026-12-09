import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createProxyApiErrorEnvelope } from './proxyError.js';
import { getAuthoritativeBin } from './resultPresentation.js';
import { getRemainingResultSeconds, shouldResetResult } from './resultFlow.js';
import { getSafeThaiItemName, normalizeClassificationResponse } from './wasteClassification.js';

test('valid Thai title and confirmed canonical mappedBin are preserved', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'canonical-paper', location_id: 'ICT-001',
    prediction: { wasteType: 'paper', itemNameTh: 'กระดาษทิชชู่ใช้แล้ว', confidence: 0.9 },
    mappedBin: { id: 'ICT-001-B04', number: 4, nameTh: 'กระดาษ', wasteType: 'paper', mappingVersion: 'ICT-10-bin-v2', fallback: false },
    classificationStatus: 'confirmed', classification_status: 'confirmed', status: 'success',
  });
  assert.equal(normalized.prediction.itemNameTh, 'กระดาษทิชชู่ใช้แล้ว');
  assert.deepEqual(getAuthoritativeBin(normalized), { number: 4, category: 'กระดาษ', fallback: false });
});

test('authoritative disposal contract preserves Bin 1 fallback and its backend assets', () => {
  const bin = {
    id: 'ICT-001-B01', number: 1, nameTh: 'ขยะทั่วไป (ขยะฝังกลบ)', wasteType: 'general',
    mappingVersion: 'ICT-10-bin-v6', fallback: true,
    imageUrl: '/general_waste.png', stickerImageUrl: '/New%20UI%20Mapping/1.png',
  };
  const normalized = normalizeClassificationResponse({
    request_id: 'fallback-bin-one', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: true,
    prediction: { waste_category: 'general', object_name_th: 'ขยะทั่วไป', confidence: 0.9 },
    disposal: {
      state: 'ready', bin, mapping_reason: 'unsupported_material_fallback',
      mapping_rule_name: 'fallback', preparation: { required: false },
    },
  });

  assert.equal(normalized.status, 'success');
  assert.equal(normalized.mappedBin.number, 1);
  assert.equal(normalized.mappedBin.fallback, true);
  assert.equal(normalized.mappedBin.imageUrl, '/general_waste.png');
  assert.equal(normalized.mappedBin.stickerImageUrl, '/New%20UI%20Mapping/1.png');
  assert.equal(normalized.disposal.state, 'ready');
  assert.equal(normalized.disposal.authoritative_contract, true);
  assert.equal(normalized.disposal.mapping_reason, 'unsupported_material_fallback');
  assert.equal(getAuthoritativeBin(normalized).number, 1);
  assert.equal(getAuthoritativeBin(normalized).stickerImageUrl, '/New%20UI%20Mapping/1.png');
});

test('backend Bin 1 fallback remains renderable for a low-confidence classification', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'low-confidence-bin-one', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'low_confidence', mapping_fallback: true,
    prediction: { waste_category: 'general', object_name_th: 'ถุงผ้าแบบรูดเชือก', confidence: 0.63 },
    disposal: {
      state: 'ready',
      bin: {
        id: 'ICT-001-B01', number: 1, nameTh: 'ขยะทั่วไป (ขยะฝังกลบ)', wasteType: 'general',
        mappingVersion: 'ICT-10-bin-v6', fallback: true,
        imageUrl: '/general_waste.png', stickerImageUrl: '/New%20UI%20Mapping/1.png',
      },
      mapping_reason: 'low_confidence_fallback',
      preparation: { required: false },
    },
  });

  assert.equal(normalized.status, 'success');
  assert.equal(normalized.mappedBin.number, 1);
  assert.equal(normalized.mappedBin.fallback, true);
  assert.equal(getAuthoritativeBin(normalized).number, 1);
});

test('legacy authoritative Bin 1 fallback remains suppressed without disposal contract', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'legacy-fallback-bin-one', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: true,
    prediction: { waste_category: 'general', object_name_th: 'ขยะทั่วไป', confidence: 0.9 },
    mappedBin: {
      id: 'ICT-001-B01', number: 1, nameTh: 'ขยะทั่วไป (ขยะฝังกลบ)',
      wasteType: 'general', mappingVersion: 'ICT-10-bin-v6', fallback: true,
    },
  });

  assert.equal(normalized.status, 'missing_mapping');
  assert.equal(normalized.mappedBin, null);
  assert.equal(getAuthoritativeBin(normalized), null);
});

test('canonical unavailable disposal contract ignores contradictory legacy bin fields', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'unavailable-disposal-contract', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: false,
    prediction: { waste_category: 'glass', object_name_th: 'ขวดแก้ว', confidence: 0.9 },
    bin_id: 'ICT-001-B05', bin_number: 5, bin_name: 'ขวดแก้ว',
    mappedBin: { id: 'ICT-001-B05', number: 5, nameTh: 'ขวดแก้ว', fallback: false },
    disposal: {
      state: 'unavailable', bin: null, mapping_reason: 'mapping_not_resolved',
      message_th: 'ยังไม่สามารถระบุถังได้', preparation: { required: false },
    },
  });

  assert.equal(normalized.status, 'missing_mapping');
  assert.equal(normalized.mappedBin, null);
  assert.equal(getAuthoritativeBin(normalized), null);
});

test('person_detected flag survives normalization for the kiosk face message', () => {
  const base = { status: 'no_waste_detected', classification_status: 'invalid_capture', no_waste_detected: true, valid_prediction: false };
  assert.equal(normalizeClassificationResponse({ ...base, person_detected: true }).person_detected, true);
  assert.equal(normalizeClassificationResponse({ ...base }).person_detected, false);
});

test('malformed disposal mapping fields never render a guessed bin', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'malformed-mapping-fields', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: false,
    prediction: { waste_category: 'plastic', object_name_th: 'ภาชนะพลาสติกแข็ง', confidence: 0.9 },
    mappedBin: { id: 'ICT-001-B08', number: 8, nameTh: 'ขยะเชื้อเพลิง', fallback: false },
    disposal: {
      state: 'ready',
      bin: { id: 'ICT-001-B08', number: 8, nameTh: '', fallback: false },
      mapping_reason: 'clean_dry_rigid_plastic_rdf',
      preparation: { required: false },
    },
  });

  assert.equal(normalized.status, 'missing_mapping');
  assert.equal(normalized.disposal.state, 'unavailable');
  assert.equal(normalized.mappedBin, null);
  assert.equal(getAuthoritativeBin(normalized), null);
});

test('face-only no-waste capture is an invalid retry with no bin fallback', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'd1e35391-399f-4edc-9130-bbe3c3108938',
    location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v3',
    status: 'no_waste_detected', classification_status: 'invalid_capture',
    no_waste_detected: true, valid_prediction: false,
    retry_message: 'ไม่พบวัตถุสำหรับคัดแยกในภาพ',
    classification_reason: 'no_object_visible', visible_object_detected: false,
    prediction: { waste_category: 'unknown', object_name_th: 'ไม่พบวัตถุสำหรับคัดแยกในภาพ', confidence: 0.1 },
    bin_id: null, bin_number: null, bin_name: null, mappedBin: null,
    mapping_fallback: false,
  });

  assert.equal(normalized.status, 'no_waste_detected');
  assert.equal(normalized.classification_status, 'invalid_capture');
  assert.equal(normalized.valid_prediction, false);
  assert.equal(normalized.no_waste_detected, true);
  assert.equal(normalized.retry_message, 'ไม่พบวัตถุสำหรับคัดแยกในภาพ');
  assert.equal(normalized.bin_number, null);
  assert.equal(normalized.mappedBin, null);
  assert.equal(getAuthoritativeBin(normalized), null);
});

test('consecutive current API mappings survive clearing result display state at Welcome', () => {
  const scans = [
    {
      request_id: 'scan-ewaste', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v2',
      prediction: { waste_category: 'ewaste', object_name_th: 'โทรศัพท์มือถือพร้อมเคส', confidence: 0.98 },
      status: 'success', classification_status: 'confirmed',
      binId: 'ICT-001-B07', binNumber: 7, binName: 'ขยะอิเล็กทรอนิกส์', mappingFallback: false,
    },
    {
      request_id: 'scan-paper', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v2',
      prediction: { waste_category: 'paper', object_name_th: 'กล่องกระดาษ', confidence: 0.98 },
      status: 'success', classification_status: 'confirmed',
      binId: 'ICT-001-B04', binNumber: 4, binName: 'กระดาษ', mappingFallback: false,
    },
    {
      request_id: 'scan-glass', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v2',
      prediction: { waste_category: 'glass', object_name_th: 'ขวดแก้ว', confidence: 0.98 },
      status: 'success', classification_status: 'confirmed',
      binId: 'ICT-001-B05', binNumber: 5, binName: 'ขวดแก้ว', mappingFallback: false,
    },
  ];
  const expected = [
    { wasteType: 'ewaste', number: 7, name: 'ขยะอิเล็กทรอนิกส์' },
    { wasteType: 'paper', number: 4, name: 'กระดาษ' },
    { wasteType: 'glass', number: 5, name: 'ขวดแก้ว' },
  ];
  let displayedResult = null;

  scans.forEach((response, index) => {
    displayedResult = normalizeClassificationResponse(response);
    assert.equal(displayedResult.request_id, response.request_id);
    assert.equal(displayedResult.prediction.wasteType, expected[index].wasteType);
    assert.equal(displayedResult.mapping_fallback, false);
    assert.deepEqual(getAuthoritativeBin(displayedResult), {
      number: expected[index].number,
      category: expected[index].name,
      fallback: false,
    });

    // Welcome clears presentation state, then the next API response is
    // normalized independently without reading a previous result.
    displayedResult = null;
    assert.equal(displayedResult, null);
  });
});

test('mixed-language item title falls back to a safe Thai waste label', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'bad-title', location_id: 'ICT-001',
    prediction: { wasteType: 'glass', itemNameTh: 'ขวดแก้ว中文 bottle', confidence: 0.95 },
    mappedBin: { id: 'ICT-001-B05', number: 5, nameTh: 'ขวดแก้ว', wasteType: 'glass', mappingVersion: 'ICT-10-bin-v2', fallback: false },
    classificationStatus: 'confirmed', status: 'success',
  });
  assert.equal(normalized.prediction.itemNameTh, 'ขวดแก้ว');
  assert.equal(getSafeThaiItemName('ABC中文', 'paper'), 'กระดาษ');
});

test('unknown prediction has no destination even when a fallback is supplied', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'unknown-canonical', location_id: 'ICT-001',
    prediction: { wasteType: 'unknown', itemNameTh: '混合', confidence: 0.2 },
    mappedBin: { id: 'ICT-001-B01', number: 1, nameTh: 'ขยะทั่วไป (ขยะฝังกลบ)', wasteType: 'general', mappingVersion: 'ICT-10-bin-v2', fallback: true },
    classificationStatus: 'unknown', status: 'unknown', mapping_fallback: true,
  });
  assert.equal(normalized.mappedBin, null);
  assert.equal(normalized.bin_number, null);
  assert.equal(getAuthoritativeBin(normalized), null);
});

test('glass preparation keeps bin five from the authoritative response', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'prep-glass-1',
    location_id: 'ICT-001',
    prediction: {
      waste_category: 'glass',
      object_name_th: 'ขวดแก้ว',
      has_food_scraps: true,
      confidence: 0.9,
    },
    bin_id: 'ICT-001-B05',
    bin_number: 5,
    bin_name: 'ขวดแก้ว',
    mapping_version: 'ICT-10-bin-v2',
    classification_status: 'confirmed',
    mapping_fallback: false,
    status: 'success',
    preparation: {
      required: true,
      reason: 'combined_food_liquid_signal',
      version: 'ICT-preparation-v1',
      signal: 'has_food_scraps',
      signal_value: true,
      guidance_mode: 'combined_food_liquid_contamination',
      shared_disposal_destination: {
        destination_id: 'ICT-001-FOOD-LIQUID-SEPARATION',
        type: 'designated_disposal_point',
        label_th: 'จุดแยกเศษอาหาร/ของเหลว',
        bin_id: null,
        bin_number: null,
      },
      steps: [
        { step: 1, action_th: 'แยก', instruction_th: 'แยกก่อน', icon: '/เทไอคอน.png' },
        { step: 2, action_th: 'ทิ้งภาชนะ', instruction_th: 'ทิ้ง', icon: '/Tang.png' },
      ],
      limitation_th: 'สัญญาณรวม',
    },
  });

  assert.equal(normalized.preparation.required, true);
  assert.equal(normalized.preparation.steps[1].destination.bin_number, 5);
  assert.equal(normalized.preparation.steps[1].destination.bin_name, 'ขวดแก้ว');
});

test('empty-container action and target are preserved from the disposal contract', () => {
  const bin = {
    id: 'ICT-001-B02', number: 2, nameTh: 'ขวดพลาสติก PET', wasteType: 'pet_bottle',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/pet_bottle.png', stickerImageUrl: '/New%20UI%20Mapping/2.png',
  };
  const normalized = normalizeClassificationResponse({
    request_id: 'prep-pet-water', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: false,
    prediction: { waste_category: 'pet_bottle', object_name_th: 'ขวดพลาสติก', confidence: 0.9, has_liquid: true },
    disposal: {
      state: 'preparation_required', bin, mapping_reason: 'recyclable_after_preparation',
      action_required: 'empty_container',
      instruction_th: 'กรุณาเทของเหลวหรือแยกเศษอาหารออกให้หมด แล้วสแกนอีกครั้งก่อนทิ้ง',
      preparation: {
        required: true, action_required: 'empty_container',
        instruction_th: 'กรุณาเทของเหลวหรือแยกเศษอาหารออกให้หมด แล้วสแกนอีกครั้งก่อนทิ้ง',
        reason: 'combined_food_liquid_signal', version: 'ICT-preparation-v1',
        shared_disposal_destination: {
          destination_id: 'ICT-001-FOOD-LIQUID-SEPARATION',
          type: 'designated_disposal_point', label_th: 'จุดแยกเศษอาหาร/ของเหลว',
          bin_id: null, bin_number: null,
        },
        steps: [
          { step: 1, action_th: 'แยก', instruction_th: 'แยกก่อน', icon: '/เทไอคอน.png' },
          { step: 2, action_th: 'สแกนอีกครั้ง', instruction_th: 'สแกนอีกครั้งก่อนทิ้ง', icon: null },
        ],
      },
    },
  });

  assert.equal(normalized.disposal.state, 'preparation_required');
  assert.equal(normalized.disposal.action_required, 'empty_container');
  assert.equal(normalized.preparation.action_required, 'empty_container');
  assert.match(normalized.preparation.instruction_th, /สแกนอีกครั้ง/);
  assert.equal(getAuthoritativeBin(normalized).number, 2);
  assert.equal(getAuthoritativeBin(normalized).stickerImageUrl, '/New%20UI%20Mapping/2.png');
});

test('unknown, low-confidence, missing mapping, and API error have no preparation flow', () => {
  const unknown = normalizeClassificationResponse({
    status: 'unknown', classification_status: 'unknown',
    prediction: { waste_category: 'unknown', confidence: 0.2 },
  });
  const low = normalizeClassificationResponse({
    status: 'unknown', classification_status: 'low_confidence',
    prediction: { waste_category: 'unknown', confidence: 0.3 },
  });
  const missing = normalizeClassificationResponse({
    request_id: 'prep-missing',
    location_id: 'ALT-001',
    prediction: { waste_category: 'glass', confidence: 0.9, has_food_scraps: true },
    bin_id: null,
    bin_number: null,
    bin_name: null,
    mapping_version: 'ALT-v1',
    classification_status: 'unavailable',
    mapping_fallback: false,
    status: 'missing_mapping',
    preparation: { required: true, steps: [] },
  });
  const apiError = normalizeClassificationResponse({
    request_id: 'prep-error',
    location_id: 'ICT-001',
    classification_status: 'api_error',
    mapping_fallback: false,
    status: 'api_error',
    preparation: { required: true, steps: [] },
  });

  assert.equal(unknown.preparation.required, false);
  assert.equal(low.preparation.required, false);
  assert.equal(missing.preparation.required, false);
  assert.equal(apiError.preparation.required, false);
});

test('invalid preparation destination is suppressed instead of displaying a bin', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'prep-invalid',
    location_id: 'ICT-001',
    prediction: { waste_category: 'plastic', confidence: 0.9, has_food_scraps: true },
    bin_id: 'ICT-001-B03',
    bin_number: 3,
    bin_name: 'พลาสติก',
    mapping_version: 'ICT-10-bin-v2',
    classification_status: 'confirmed',
    mapping_fallback: false,
    status: 'success',
    preparation: {
      required: true,
      shared_disposal_destination: {
        destination_id: 'bad',
        type: 'designated_disposal_point',
        label_th: 'ผิด',
        bin_id: 'FAKE-BIN',
        bin_number: 99,
      },
      steps: [],
    },
  });

  assert.equal(normalized.preparation.required, false);
  assert.equal(normalized.preparation.reason, 'invalid_preparation');
});

test('missing mapping never invents a frontend destination', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'missing-1',
    location_id: 'ALT-001',
    prediction: {
      waste_category: 'organic',
      object_name_th: 'เศษวัสดุ',
      has_food_scraps: false,
      confidence: 0.99,
    },
    bin_id: null,
    bin_number: null,
    bin_name: null,
    mapping_version: 'ALT-v1',
    classification_status: 'unavailable',
    mapping_fallback: false,
    status: 'missing_mapping',
  });

  assert.equal(normalized.status, 'missing_mapping');
  assert.equal(normalized.classification_status, 'unavailable');
  assert.equal(normalized.bin_id, null);
  assert.equal(normalized.bin_number, null);
  assert.equal(normalized.mapping.binNumber, null);
  assert.equal(normalized.mapping.binCategory, null);
});

test('API error remains an API error and has no destination', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'error-1',
    location_id: 'ICT-001',
    mapping_version: 'ICT-10-bin-v2',
    classification_status: 'api_error',
    mapping_fallback: false,
    status: 'api_error',
    detail: { error: 'Model unavailable' },
  });

  assert.equal(normalized.status, 'api_error');
  assert.equal(normalized.valid_prediction, false);
  assert.equal(normalized.bin_number, null);
  assert.equal(normalized.mapping.binNumber, null);
});

test('Next.js proxy errors use the structured api_error contract', () => {
  const envelope = createProxyApiErrorEnvelope({
    requestId: 'proxy-error-1',
    locationId: 'ICT-001',
    detail: {
      error: 'model_unavailable',
      type: 'FetchError',
      message: 'Prediction service is unavailable.',
    },
  });

  assert.deepEqual(envelope, {
    request_id: 'proxy-error-1',
    location_id: 'ICT-001',
    model: { provider: 'azure-openai', identifier: 'azure-openai-vision' },
    prediction: null,
    object_name_th: null,
    waste_category: null,
    material_subtype: null,
    visible_condition: null,
    has_food_scraps: null,
    has_liquid: null,
    top_candidates: [],
    confidence: null,
    bin_id: null,
    bin_number: null,
    bin_name: null,
    mappedBin: null,
    mapping_version: null,
    classification_status: 'api_error',
    classificationStatus: 'api_error',
    mapping_fallback: false,
    mapping_reason: 'mapping_not_resolved',
    status: 'api_error',
    detail: {
      error: 'model_unavailable',
      type: 'FetchError',
      message: 'Prediction service is unavailable.',
    },
  });
});

test('authoritative location-specific mapping overrides no frontend master data', () => {
  const backendResponse = {
    request_id: 'alt-1',
    location_id: 'ALT-001',
    prediction: {
      waste_category: 'general',
      object_name_th: 'ขยะทั่วไป',
      has_food_scraps: false,
      confidence: 0.99,
    },
    bin_id: 'ALT-001-B42',
    bin_number: 42,
    bin_name: 'ถังเฉพาะจุด ALT',
    mapping_version: 'ALT-v2',
    classification_status: 'confirmed',
    mapping_fallback: false,
    status: 'success',
  };

  const normalized = normalizeClassificationResponse(backendResponse);
  assert.equal(normalized.location_id, 'ALT-001');
  assert.equal(normalized.bin_id, 'ALT-001-B42');
  assert.equal(normalized.bin_number, 42);
  assert.equal(normalized.bin_name, 'ถังเฉพาะจุด ALT');
  assert.equal(normalized.mapping.binNumber, 42);
  assert.equal(normalized.mapping.binCategory, 'ถังเฉพาะจุด ALT');

  // Session restore re-normalizes the same contract and must preserve it.
  const restored = normalizeClassificationResponse(normalized);
  assert.equal(restored.location_id, 'ALT-001');
  assert.equal(restored.bin_number, 42);
  assert.equal(restored.mapping.binCategory, 'ถังเฉพาะจุด ALT');
});

test('canonical mappedBin wins over contradictory legacy bin fields', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'mapped-bin-precedence', location_id: 'ICT-001',
    prediction: { waste_category: 'paper', confidence: 0.99 },
    mappedBin: {
      id: 'ICT-001-B04', number: 4, nameTh: 'กระดาษ', wasteType: 'paper',
      mappingVersion: 'ICT-10-bin-v2', fallback: false,
    },
    bin_id: 'ICT-001-B03', bin_number: 3, bin_name: 'พลาสติก',
    mapping_version: 'ICT-10-bin-v2', classification_status: 'confirmed',
    mapping_fallback: false, status: 'success',
  });
  assert.deepEqual(normalized.mappedBin, {
    id: 'ICT-001-B04', number: 4, nameTh: 'กระดาษ', wasteType: 'paper',
    mappingVersion: 'ICT-10-bin-v2', fallback: false,
  });
  assert.deepEqual(getAuthoritativeBin(normalized), { number: 4, category: 'กระดาษ', fallback: false });
});

test('phone classification renders the backend e-waste bin seven unchanged', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'phone-ewaste', location_id: 'ICT-001',
    prediction: {
      wasteType: 'ewaste', itemNameTh: 'โทรศัพท์มือถือพร้อมเคส', confidence: 0.99,
    },
    mappedBin: {
      id: 'ICT-001-B07', number: 7, nameTh: 'ขยะอิเล็กทรอนิกส์', wasteType: 'ewaste',
      mappingVersion: 'ICT-10-bin-v2', fallback: false,
    },
    classificationStatus: 'confirmed', status: 'success',
  });
  assert.equal(normalized.prediction.wasteType, 'ewaste');
  assert.deepEqual(getAuthoritativeBin(normalized), {
    number: 7,
    category: 'ขยะอิเล็กทรอนิกส์',
    fallback: false,
  });
});

test('bin presentation uses backend number and name without category recalculation', () => {
  const normalized = normalizeClassificationResponse({
    request_id: 'render-1',
    location_id: 'ALT-001',
    prediction: { waste_category: 'general', object_name_th: 'ขยะ', confidence: 0.99 },
    bin_id: 'ALT-001-B42',
    bin_number: 42,
    bin_name: 'ถังเฉพาะจุด ALT',
    mapping_version: 'ALT-v1',
    classification_status: 'confirmed',
    mapping_fallback: false,
    status: 'success',
  });

  assert.deepEqual(getAuthoritativeBin(normalized), {
    number: 42,
    category: 'ถังเฉพาะจุด ALT',
    fallback: false,
  });
});

test('result countdown resets exactly at expiry', () => {
  assert.equal(getRemainingResultSeconds(10_000, 9_001), 1);
  assert.equal(getRemainingResultSeconds(10_000, 10_000), 0);
  assert.equal(shouldResetResult(10_000, 9_999), false);
  assert.equal(shouldResetResult(10_000, 10_000), true);
});

test('legacy responses without a backend bin do not infer a destination', () => {
  const normalized = normalizeClassificationResponse({
    prediction: {
      waste_category: 'cardboard',
      object_name_th: 'กล่องกระดาษ',
      has_food_scraps: false,
      confidence: 0.9,
    },
  });

  assert.equal(normalized.status, 'unknown');
  assert.equal(normalized.prediction.wasteType, 'unknown');
  assert.equal(normalized.bin_id, null);
  assert.equal(normalized.bin_number, null);
  assert.equal(normalized.mappedBin, null);
  assert.equal(normalized.location_id, null);
});

test('unsupported legacy categories never choose plastic, paper, glass, or metal bins', () => {
  for (const waste_category of ['other', 'trash', 'cardboard', 'organic', 'compost']) {
    const normalized = normalizeClassificationResponse({
      prediction: { waste_category, confidence: 0.99 },
    });
    assert.equal(normalized.prediction.wasteType, 'unknown', waste_category);
    assert.equal(normalized.mappedBin, null, waste_category);
  }
});
