import React from 'react';
import ResultCountdown from '@/components/ResultCountdown';
import PreparationFlow from '@/components/PreparationFlow';
import BinSticker from '@/components/BinSticker';
import { getSafeThaiItemName } from '@/lib/wasteClassification';
import { getAuthoritativeBin } from '@/lib/resultPresentation';

const FALLBACK_GUIDANCE_BY_REASON = Object.freeze({
  unclassified_visible_item_fallback: 'จำแนกประเภทไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  incomplete_material_classification: 'วัสดุไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  low_confidence_fallback: 'ผลจำแนกยังไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  unknown_cleanliness_fallback: 'สภาพความสะอาดไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  condition_assessment_unsupported: 'สภาพความสะอาดไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  category_subtype_mismatch: 'ชนิดวัสดุไม่ชัดเจน จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  contaminated_without_preparation_fallback: 'วัสดุปนเปื้อนและไม่มีขั้นตอนเตรียม จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
  unsupported_material_fallback: 'วัสดุนี้ไม่มีถังเฉพาะที่รองรับ จึงแนะนำให้ทิ้งลงถังขยะทั่วไป',
});
const DEFAULT_FALLBACK_GUIDANCE = 'ใช้ถังทั่วไปเป็นคำแนะนำสำรอง';

/** Shared result presentation for the in-page kiosk flow and /result route. */
export default function WasteResult({
  result = null,
  wasteType,
  objectNameTh = '',
  itemNameTh = '',
  confidence,
  countdown,
}) {
  // Mapping is already resolved by the backend normalizer. This component
  // deliberately has no category-to-bin fallback logic of its own.
  const bin = getAuthoritativeBin(result);
  const isApiError = result?.status === 'api_error';
  const isMissingMapping = result?.status === 'missing_mapping' ||
    result?.classification_status === 'unavailable';
  const isUnresolved = result?.status === 'unknown' ||
    ['unknown', 'low_confidence', 'conflict', 'condition_unknown'].includes(result?.classification_status);
  const rawDisplayName = objectNameTh || itemNameTh;
  const displayObjectName = rawDisplayName
    ? getSafeThaiItemName(rawDisplayName, wasteType)
    : result?.mappedBin?.nameTh || '';
  const hasPreparation = Boolean(result?.preparation?.required && bin);
  const fallbackGuidance = bin?.fallback
    ? FALLBACK_GUIDANCE_BY_REASON[bin.mappingReason] || DEFAULT_FALLBACK_GUIDANCE
    : null;
  const unresolvedMessage = result?.disposal?.authoritative_contract
    ? result?.disposal?.message_th || 'ยังไม่สามารถระบุถังได้'
    : result?.mapping_message || 'ยังระบุประเภท/ถังไม่ได้';
  const missingMappingMessage = result?.disposal?.authoritative_contract
    ? result?.disposal?.message_th || 'ยังไม่สามารถระบุถังได้'
    : 'ยังไม่มีคำแนะนำการทิ้งสำหรับจุดนี้';

  return (
    <main className={`analysis-screen${hasPreparation ? ' analysis-screen--preparation' : ''}`}>
      <section className="analysis-screen__content" aria-live="polite">
        <header className="analysis-screen__heading">
          <p>ผลการวิเคราะห์</p>
          {!isApiError && displayObjectName && (
            <h1>{displayObjectName}</h1>
          )}
        </header>

        {hasPreparation ? (
          <PreparationFlow
            preparation={result?.preparation}
            destinationBin={bin}
          />
        ) : (
          <section
            className={`analysis-screen__result-card${bin?.fallback ? ' analysis-screen__result-card--fallback' : ''}`}
            aria-label="คำแนะนำการทิ้ง"
          >
            {isApiError ? (
              <div className="analysis-screen__unknown" role="alert">
                <p>ไม่สามารถเชื่อมต่อระบบวิเคราะห์ได้</p>
                <small>กรุณาลองใหม่อีกครั้ง</small>
              </div>
            ) : bin ? (
              <>
                <span className="analysis-screen__destination-label">ทิ้งลงถัง</span>
                <BinSticker
                  binNumber={bin.number}
                  binName={bin.category}
                  stickerImageUrl={bin.stickerImageUrl}
                />
                <h2 className="analysis-screen__result-title">
                  <strong>{bin.category}</strong>
                </h2>
                {fallbackGuidance && (
                  <small className="analysis-screen__fallback-note" role="status">
                    {fallbackGuidance}
                  </small>
                )}
              </>
            ) : isUnresolved ? (
              <div className="analysis-screen__unknown" role="status">
                <p>{unresolvedMessage}</p>
                <small>กรุณาถ่ายภาพใหม่หรือสอบถามเจ้าหน้าที่</small>
              </div>
            ) : isMissingMapping ? (
              <div className="analysis-screen__unknown" role="status">
                <p>{missingMappingMessage}</p>
                <small>โปรดสอบถามเจ้าหน้าที่</small>
              </div>
            ) : (
              <div className="analysis-screen__unknown" role="status">
                <p>ไม่สามารถระบุประเภทขยะได้</p>
              </div>
            )}
          </section>
        )}
      </section>

      <ResultCountdown seconds={countdown} />
    </main>
  );
}
