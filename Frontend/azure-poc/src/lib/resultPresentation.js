/**
 * Read a destination already resolved by the backend normalizer. This helper
 * intentionally has no category-to-bin fallback or legacy lookup.
 */
export function getAuthoritativeBin(result) {
  const mappedBin = result?.disposal?.bin || result?.mappedBin;
  const hasValidStatus = result?.status === 'success';
  const hasValidNumber = Number.isInteger(mappedBin?.number) && mappedBin.number > 0;
  const hasValidName = typeof mappedBin?.nameTh === 'string' && mappedBin.nameTh.trim().length > 0;

  if (!hasValidStatus || !hasValidNumber || !hasValidName) return null;

  const destination = {
    number: mappedBin.number,
    category: mappedBin.nameTh,
    fallback: mappedBin.fallback === true,
  };
  const stickerImageUrl = mappedBin.stickerImageUrl ?? mappedBin.sticker_image_url;
  const imageUrl = mappedBin.imageUrl ?? mappedBin.image_url;
  const mappingReason = mappedBin.mappingReason ?? result?.disposal?.mapping_reason;
  if (typeof stickerImageUrl === 'string' && stickerImageUrl.trim()) {
    destination.stickerImageUrl = stickerImageUrl.trim();
  }
  if (typeof imageUrl === 'string' && imageUrl.trim()) {
    destination.imageUrl = imageUrl.trim();
  }
  if (typeof mappingReason === 'string' && mappingReason.trim()) {
    destination.mappingReason = mappingReason.trim();
  }
  return destination;
}
