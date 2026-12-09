/** Preview is never available in a production Next.js process. */
export function isUiPreview() {
  return process.env.NODE_ENV === 'development' && process.env.ECOAICLE_ENVIRONMENT === 'development' && process.env.ECOAICLE_UI_PREVIEW === '1';
}
