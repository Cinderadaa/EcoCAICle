import { test, expect } from '@playwright/test';
import { result, seedResult } from './helpers.js';

function backendReadyResult({ requestId, prediction, bin, mappingReason }) {
  return {
    request_id: requestId,
    location_id: 'ICT-001',
    mapping_version: 'ICT-10-bin-v6',
    status: 'success',
    classification_status: 'confirmed',
    mapping_fallback: bin.fallback,
    mapping_reason: mappingReason,
    prediction,
    bin_id: bin.id,
    bin_number: bin.number,
    bin_name: bin.nameTh,
    mappedBin: bin,
    disposal: {
      state: 'ready',
      bin,
      mapping_reason: mappingReason,
      mapping_rule_name: null,
      message_th: null,
      preparation: { required: false },
    },
  };
}

const destinations = [
  ['general', 'ขยะทั่วไป'], ['pet_bottle', 'ขวดพลาสติก PET'], ['plastic', 'พลาสติก'],
  ['paper', 'กระดาษ'], ['glass', 'ขวดแก้ว'], ['metal', 'โลหะ'],
  ['ewaste', 'ขยะอิเล็กทรอนิกส์'], ['fuel', 'ขยะเชื้อเพลิง'],
  ['hazardous', 'ขยะอันตราย'], ['infectious', 'ขยะติดเชื้อ'],
];
for (const [index, [category, name]] of destinations.entries()) {
  test(`result renders authoritative destination ${index + 1}: ${category}`, async ({ page }) => {
    await seedResult(page, result(category, index + 1, name));
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(category === 'pet_bottle' ? 'ขวดพลาสติก' : name);
    const sticker = page.getByRole('img', { name: `ป้ายหน้าถัง ${index + 1} ${name}`, exact: true });
    await expect(sticker).toBeVisible();
    await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  });
}

for (const value of [null, '{invalid-json']) {
  test(`missing or malformed result shows recovery dialog: ${value}`, async ({ page }) => {
    if (value) await page.addInitScript((raw) => sessionStorage.setItem('tt:last', raw), value);
    await page.goto('/result');
    await expect(page.getByRole('dialog')).toContainText('สแกนไม่สำเร็จ');
    await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
  });
}

test('Bin 8 renders the backend-provided RFD name and sticker', async ({ page }) => {
  const bin = {
    id: 'ICT-001-B08', number: 8, nameTh: 'ขยะเชื้อเพลิง', wasteType: 'fuel',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/fuel.png', stickerImageUrl: '/New%20UI%20Mapping/8.png',
  };
  await seedResult(page, {
    request_id: 'e2e-rdf-bin-eight', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: false,
    prediction: { waste_category: 'fuel', material_subtype: 'rigid_plastic', object_name_th: 'พลาสติกแข็ง', confidence: 0.9 },
    disposal: { state: 'ready', bin, mapping_reason: 'clean_dry_rigid_plastic_rdf', preparation: { required: false } },
  });

  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 8 ขยะเชื้อเพลิง', exact: true });
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('พลาสติกแข็ง');
  await expect(page.getByRole('heading', { level: 2 })).toContainText('ขยะเชื้อเพลิง');
  await expect(sticker).toBeVisible();
  await expect(sticker).toHaveAttribute('src', '/New%20UI%20Mapping/8.png');
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
});

test('replayed general/rigid_plastic response renders configured Bin 1', async ({ page }) => {
  const bin = {
    id: 'ICT-001-B01', number: 1, nameTh: 'ขยะทั่วไป (ขยะฝังกลบ)', wasteType: 'general',
    mappingVersion: 'ICT-10-bin-v6', fallback: true,
    imageUrl: '/general_waste.png', stickerImageUrl: '/New%20UI%20Mapping/1.png',
    mappingReason: 'unknown_cleanliness_fallback', mappingRuleName: null,
  };
  const response = backendReadyResult({
    requestId: 'replay-general-rigid-plastic-bin-one',
    prediction: {
      waste_category: 'general', material_subtype: 'rigid_plastic',
      object_name_th: 'กระปุกพลาสติก', visible_condition: 'unknown', confidence: 0.83,
      has_food_scraps: false, has_liquid: false,
      top_candidates: [
        { object_name_th: 'กระปุกพลาสติก', waste_category: 'general', material_subtype: 'rigid_plastic', confidence: 0.83 },
        { object_name_th: 'ขวดพลาสติกชนิดแข็ง', waste_category: 'general', material_subtype: 'rigid_plastic', confidence: 0.7 },
        { object_name_th: 'บรรจุภัณฑ์พลาสติกไม่ระบุชนิด', waste_category: 'unknown', material_subtype: 'unknown', confidence: 0.45 },
      ],
    },
    bin,
    mappingReason: 'unknown_cleanliness_fallback',
  });
  await seedResult(page, response);

  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 1 ขยะทั่วไป (ขยะฝังกลบ)', exact: true });
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('กระปุกพลาสติก');
  await expect(page.getByRole('heading', { level: 2 })).toHaveText('ขยะทั่วไป (ขยะฝังกลบ)');
  await expect(sticker).toBeVisible();
  await expect(sticker).toHaveAttribute('src', '/New%20UI%20Mapping/1.png');
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByText('สภาพความสะอาดไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป')).toBeVisible();
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toHaveCount(0);
});

test('backend Bin 2 response renders configured sticker, number, and Thai name', async ({ page }) => {
  const bin = {
    id: 'ICT-001-B02', number: 2, nameTh: 'ขวดพลาสติก PET', wasteType: 'pet_bottle',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/pet_bottle.png', stickerImageUrl: '/New%20UI%20Mapping/2.png',
    mappingReason: 'clean_dry_recyclable_material', mappingRuleName: null,
  };
  await seedResult(page, backendReadyResult({
    requestId: 'e2e-configured-bin-two',
    prediction: { waste_category: 'pet_bottle', material_subtype: 'pet_bottle', object_name_th: 'ขวดน้ำ', visible_condition: 'clean_dry', confidence: 0.91 },
    bin,
    mappingReason: 'clean_dry_recyclable_material',
  }));

  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 2 ขวดพลาสติก PET', exact: true });
  await expect(page.getByRole('heading', { level: 2 })).toHaveText('ขวดพลาสติก PET');
  await expect(sticker).toBeVisible();
  await expect(sticker).toHaveAttribute('src', '/New%20UI%20Mapping/2.png');
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toHaveCount(0);
});

test('confirmed PET with unknown visible condition and no contamination signals renders Bin 2', async ({ page }) => {
  const bin = {
    id: 'ICT-001-B02', number: 2, nameTh: 'ขวดพลาสติก PET', wasteType: 'pet_bottle',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/pet_bottle.png', stickerImageUrl: '/New%20UI%20Mapping/2.png',
    mappingReason: 'pet_bottle_no_liquid_or_food_scraps', mappingRuleName: null,
  };
  await seedResult(page, backendReadyResult({
    requestId: 'e2e-pet-unknown-condition',
    prediction: {
      waste_category: 'pet_bottle', material_subtype: 'pet_bottle', object_name_th: 'ขวดน้ำ',
      visible_condition: 'unknown', confidence: 0.86, has_liquid: false, has_food_scraps: false,
    },
    bin,
    mappingReason: 'pet_bottle_no_liquid_or_food_scraps',
  }));

  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 2 ขวดพลาสติก PET', exact: true });
  await expect(page.getByRole('heading', { level: 2 })).toHaveText('ขวดพลาสติก PET');
  await expect(sticker).toBeVisible();
  await expect(sticker).toHaveAttribute('src', '/New%20UI%20Mapping/2.png');
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByText('ทิ้งลงถัง')).toBeVisible();
  await expect(page.getByText('สภาพความสะอาดไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป')).toHaveCount(0);
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toHaveCount(0);
});

test('backend Bin 5 response renders configured sticker, number, and Thai name', async ({ page }) => {
  const bin = {
    id: 'ICT-001-B05', number: 5, nameTh: 'ขวดแก้ว', wasteType: 'glass',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/glass.png', stickerImageUrl: '/New%20UI%20Mapping/5.png',
    mappingReason: 'clean_dry_recyclable_material', mappingRuleName: null,
  };
  await seedResult(page, backendReadyResult({
    requestId: 'e2e-configured-bin-five',
    prediction: { waste_category: 'glass', material_subtype: 'glass', object_name_th: 'ขวดแก้ว', visible_condition: 'clean_dry', confidence: 0.94 },
    bin,
    mappingReason: 'clean_dry_recyclable_material',
  }));

  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 5 ขวดแก้ว', exact: true });
  await expect(page.getByRole('heading', { level: 2 })).toHaveText('ขวดแก้ว');
  await expect(sticker).toBeVisible();
  await expect(sticker).toHaveAttribute('src', '/New%20UI%20Mapping/5.png');
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toHaveCount(0);
});

test('wet PET preparation layout stays balanced at kiosk and mobile sizes', async ({ page }, testInfo) => {
  const bin = {
    id: 'ICT-001-B02', number: 2, nameTh: 'ขวดพลาสติก PET', wasteType: 'pet_bottle',
    mappingVersion: 'ICT-10-bin-v6', fallback: false,
    imageUrl: '/pet_bottle.png', stickerImageUrl: '/New%20UI%20Mapping/2.png',
  };
  const longObjectName = 'ขวดพลาสติกสำหรับเครื่องดื่มที่มีฉลากและรายละเอียดต่อเนื่อง';
  const longInstruction = 'กรุณาเทของเหลวที่เหลือออกให้หมด ทำความสะอาดภาชนะ และสแกนรายการอีกครั้งก่อนนำไปทิ้งตามถังปลายทาง';

  await page.setViewportSize({ width: 1920, height: 1080 });
  await seedResult(page, {
    request_id: 'e2e-wet-pet-layout', location_id: 'ICT-001', mapping_version: 'ICT-10-bin-v6',
    status: 'success', classification_status: 'confirmed', mapping_fallback: false,
    prediction: { waste_category: 'pet_bottle', material_subtype: 'pet_bottle', object_name_th: longObjectName, confidence: 0.9, has_liquid: true },
    disposal: {
      state: 'preparation_required', bin, mapping_reason: 'recyclable_after_preparation',
      action_required: 'empty_container', instruction_th: longInstruction,
      preparation: {
        required: true, action_required: 'empty_container', instruction_th: longInstruction,
        reason: 'combined_food_liquid_signal', version: 'ICT-preparation-v1',
        shared_disposal_destination: {
          destination_id: 'ICT-001-FOOD-LIQUID-SEPARATION',
          type: 'designated_disposal_point', label_th: 'จุดแยกเศษอาหาร/ของเหลว',
          bin_id: null, bin_number: null,
        },
        container_disposal: {
          type: 'mapped_bin', bin_id: bin.id, bin_number: bin.number,
          bin_name: bin.nameTh, mapping_version: bin.mappingVersion,
        },
        steps: [
          { step: 1, action_th: 'แยก', instruction_th: 'แยกก่อน', icon: null },
          { step: 2, action_th: 'สแกนอีกครั้ง', instruction_th: 'สแกนอีกครั้งก่อนทิ้ง', icon: null },
        ],
      },
    },
  });

  await expect(page.getByRole('heading', { level: 1 })).toHaveText(longObjectName);
  await expect(page.getByText(longInstruction)).toBeVisible();
  const sticker = page.getByRole('img', { name: 'ป้ายหน้าถัง 2 ขวดพลาสติก PET', exact: true });
  await expect(sticker).toBeVisible();
  await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByText('ทิ้งลงถัง')).toHaveCount(0);

  const kioskLayout = await page.locator('.tt-food-flow__card').evaluate((card) => {
    const steps = [...card.querySelectorAll('.tt-food-flow__step')];
    const imageFrame = card.querySelector('.analysis-screen__bin-sticker-frame');
    const image = imageFrame.getBoundingClientRect();
    const binStep = imageFrame.closest('.tt-food-flow__step').getBoundingClientRect();
    const columns = getComputedStyle(card).gridTemplateColumns.trim().split(' ').map(parseFloat);
    return {
      columns,
      stepWidths: steps.map((step) => step.getBoundingClientRect().width),
      cardHeight: card.getBoundingClientRect().height,
      cardOverflow: card.scrollWidth > card.clientWidth,
      stepOverflow: steps.map((step) => step.scrollWidth > step.clientWidth),
      imageFits: image.left >= binStep.left && image.right <= binStep.right,
      imageObjectFit: getComputedStyle(imageFrame.querySelector('img')).objectFit,
      textOverflow: [...card.querySelectorAll('strong, .tt-food-flow__bin-instruction, .tt-food-flow__bin-name')]
        .map((text) => text.scrollWidth > text.clientWidth),
      pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
    };
  });
  expect(kioskLayout.columns).toHaveLength(2);
  expect(Math.abs(kioskLayout.stepWidths[0] - kioskLayout.stepWidths[1])).toBeLessThan(2);
  expect(kioskLayout.cardHeight).toBeLessThan(650);
  expect(kioskLayout.cardOverflow).toBe(false);
  expect(kioskLayout.stepOverflow).toEqual([false, false]);
  expect(kioskLayout.imageFits).toBe(true);
  expect(kioskLayout.imageObjectFit).toBe('contain');
  expect(kioskLayout.textOverflow).toEqual([false, false, false]);
  expect(kioskLayout.pageOverflow).toBe(false);
  await page.screenshot({ path: testInfo.outputPath('preparation-kiosk-1920x1080.png'), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  const mobileLayout = await page.locator('.tt-food-flow__card').evaluate((card) => {
    const imageFrame = card.querySelector('.analysis-screen__bin-sticker-frame');
    const image = imageFrame.getBoundingClientRect();
    const binStep = imageFrame.closest('.tt-food-flow__step').getBoundingClientRect();
    return {
      columns: getComputedStyle(card).gridTemplateColumns.trim().split(' ').length,
      cardOverflow: card.scrollWidth > card.clientWidth,
      pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
      stepOverflow: [...card.querySelectorAll('.tt-food-flow__step')]
        .map((step) => step.scrollWidth > step.clientWidth),
      imageFits: image.left >= binStep.left && image.right <= binStep.right,
      textOverflow: [...card.querySelectorAll('strong, .tt-food-flow__bin-instruction, .tt-food-flow__bin-name')]
        .map((text) => text.scrollWidth > text.clientWidth),
    };
  });
  expect(mobileLayout.columns).toBe(1);
  expect(mobileLayout.cardOverflow).toBe(false);
  expect(mobileLayout.pageOverflow).toBe(false);
  expect(mobileLayout.stepOverflow).toEqual([false, false]);
  expect(mobileLayout.imageFits).toBe(true);
  expect(mobileLayout.textOverflow).toEqual([false, false, false]);
});

test('unknown never renders a fallback destination', async ({ page }) => {
  const payload = result('unknown', 1, 'ขยะทั่วไป');
  payload.status = 'unknown';
  payload.classification_status = 'unknown';
  payload.mappedBin = null;
  payload.bin_id = null;
  payload.bin_number = null;
  payload.bin_name = null;
  payload.disposal = {
    state: 'unavailable', bin: null, mapping_reason: 'incomplete_classification',
    message_th: 'ยังไม่สามารถระบุถังได้', preparation: null,
  };
  await seedResult(page, payload);
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toBeVisible();
  await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
});

test('missing mapping does not invent a destination', async ({ page }) => {
  await seedResult(page, {
    ...result(), status: 'missing_mapping', classification_status: 'unavailable', mappedBin: null,
    disposal: {
      state: 'unavailable', bin: null, mapping_reason: 'no_configured_category_mapping',
      message_th: 'ยังไม่สามารถระบุถังได้', preparation: null,
    },
  });
  await expect(page.getByText('ยังไม่สามารถระบุถังได้')).toBeVisible();
  await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
});

test('API error gives a retry message, not a bin', async ({ page }) => {
  await seedResult(page, { request_id: 'e2e-error', status: 'api_error', classification_status: 'api_error', valid_prediction: false });
  await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toContainText('ไม่สามารถเชื่อมต่อระบบวิเคราะห์ได้');
  await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
});

test('object removal resets result and clears stored payload', async ({ page }) => {
  await seedResult(page, result());
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('กระดาษ');
  await page.evaluate(() => window.dispatchEvent(new Event('tt:object-gone')));
  await expect(page).toHaveURL('/');
  expect(await page.evaluate(() => sessionStorage.getItem('tt:last'))).toBeNull();
  await expect(page.getByRole('button', { name: /วางขยะหน้ากล้อง/ })).toBeVisible();
});
