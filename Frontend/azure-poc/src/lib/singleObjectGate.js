const FOREGROUND_PIXEL_DELTA = 16;
const MIN_FOREGROUND_RATIO = 0.005;
const MAX_FOREGROUND_RATIO = 0.65;
const MIN_COMPONENT_PIXELS = 4;
const MIN_DOMINANT_COVERAGE = 0.55;
const MIN_CENTROID_X = 0.15;
const MAX_CENTROID_X = 0.85;
const MIN_CENTROID_Y = 0.10;
const MAX_CENTROID_Y = 0.90;

function emptyResult(reason, changedPixelRatio = 0) {
  return {
    passed: false,
    reason,
    changedPixelRatio,
    componentCount: 0,
    dominantCoverage: 0,
  };
}

/**
 * Check whether a sampled frame contains one dominant foreground component.
 * This is deliberately conservative: ambiguous foreground fails closed.
 */
export function evaluateSingleObjectGate(current, reference, { width = 64, height = 48 } = {}) {
  const pixelCount = width * height;
  if (!current || !reference || current.length !== pixelCount || reference.length !== pixelCount) {
    return emptyResult('invalid_frame');
  }

  const changed = new Uint8Array(pixelCount);
  let changedPixels = 0;
  for (let index = 0; index < pixelCount; index += 1) {
    if (Math.abs(current[index] - reference[index]) >= FOREGROUND_PIXEL_DELTA) {
      changed[index] = 1;
      changedPixels += 1;
    }
  }

  const changedPixelRatio = changedPixels / pixelCount;
  if (changedPixelRatio < MIN_FOREGROUND_RATIO) {
    return emptyResult('foreground_too_small', changedPixelRatio);
  }
  if (changedPixelRatio > MAX_FOREGROUND_RATIO) {
    return emptyResult('foreground_too_large', changedPixelRatio);
  }

  const visited = new Uint8Array(pixelCount);
  const components = [];
  const neighbors = [
    [-1, -1], [0, -1], [1, -1],
    [-1, 0],            [1, 0],
    [-1, 1],  [0, 1],   [1, 1],
  ];

  for (let start = 0; start < pixelCount; start += 1) {
    if (!changed[start] || visited[start]) continue;
    const queue = [start];
    visited[start] = 1;
    let area = 0;
    let sumX = 0;
    let sumY = 0;

    for (let cursor = 0; cursor < queue.length; cursor += 1) {
      const pixel = queue[cursor];
      const x = pixel % width;
      const y = Math.floor(pixel / width);
      area += 1;
      sumX += x;
      sumY += y;

      for (const [offsetX, offsetY] of neighbors) {
        const nextX = x + offsetX;
        const nextY = y + offsetY;
        if (nextX < 0 || nextX >= width || nextY < 0 || nextY >= height) continue;
        const next = nextY * width + nextX;
        if (changed[next] && !visited[next]) {
          visited[next] = 1;
          queue.push(next);
        }
      }
    }

    if (area >= MIN_COMPONENT_PIXELS) {
      components.push({
        area,
        centroidX: sumX / area / Math.max(1, width - 1),
        centroidY: sumY / area / Math.max(1, height - 1),
      });
    }
  }

  components.sort((left, right) => right.area - left.area);
  const dominant = components[0];
  if (!dominant) return emptyResult('foreground_too_fragmented', changedPixelRatio);
  if (components.length > 1) {
    return {
      passed: false,
      reason: 'multiple_foreground_components',
      changedPixelRatio,
      componentCount: components.length,
      dominantCoverage: dominant.area / changedPixels,
    };
  }

  const dominantCoverage = dominant.area / changedPixels;
  if (dominantCoverage < MIN_DOMINANT_COVERAGE) {
    return {
      passed: false,
      reason: 'foreground_too_fragmented',
      changedPixelRatio,
      componentCount: components.length,
      dominantCoverage,
    };
  }
  if (
    dominant.centroidX < MIN_CENTROID_X || dominant.centroidX > MAX_CENTROID_X ||
    dominant.centroidY < MIN_CENTROID_Y || dominant.centroidY > MAX_CENTROID_Y
  ) {
    return {
      passed: false,
      reason: 'foreground_outside_scan_zone',
      changedPixelRatio,
      componentCount: components.length,
      dominantCoverage,
    };
  }

  return {
    passed: true,
    reason: 'single_dominant_foreground',
    changedPixelRatio,
    componentCount: components.length,
    dominantCoverage,
  };
}
