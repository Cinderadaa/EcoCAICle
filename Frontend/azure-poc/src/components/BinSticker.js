import React from 'react';

/** Render the existing numbered kiosk sticker for a backend-resolved bin. */
export default function BinSticker({ binNumber, binName, stickerImageUrl, className = '' }) {
  if (!Number.isInteger(binNumber) || binNumber < 1 || binNumber > 10) return null;

  const name = typeof binName === 'string' ? binName.trim() : '';
  const imageSource = typeof stickerImageUrl === 'string' &&
    stickerImageUrl.startsWith('/') && !stickerImageUrl.startsWith('//')
    ? stickerImageUrl
    : `/New%20UI%20Mapping/${binNumber}.png`;

  return (
    <div className={`analysis-screen__bin-sticker-frame ${className}`.trim()}>
      <img
        className="analysis-screen__bin-sticker"
        src={imageSource}
        alt={`ป้ายหน้าถัง ${binNumber}${name ? ` ${name}` : ''}`}
        onError={(event) => { event.currentTarget.style.display = 'none'; }}
      />
    </div>
  );
}
