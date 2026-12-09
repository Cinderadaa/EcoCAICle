import test from 'node:test';
import assert from 'node:assert/strict';
import { evaluateSingleObjectGate } from './singleObjectGate.js';

const WIDTH = 64;
const HEIGHT = 48;

function frameWithRectangles(rectangles) {
  const reference = new Uint8Array(WIDTH * HEIGHT).fill(80);
  const current = new Uint8Array(reference);
  for (const { left, top, right, bottom, value = 180 } of rectangles) {
    for (let y = top; y < bottom; y += 1) {
      for (let x = left; x < right; x += 1) {
        current[y * WIDTH + x] = value;
      }
    }
  }
  return { current, reference };
}

test('one dominant central foreground component passes the gate', () => {
  const { current, reference } = frameWithRectangles([
    { left: 24, top: 14, right: 40, bottom: 32 },
  ]);

  const result = evaluateSingleObjectGate(current, reference, { width: WIDTH, height: HEIGHT });

  assert.equal(result.passed, true);
  assert.equal(result.componentCount, 1);
  assert.ok(result.changedPixelRatio > 0.05);
});

test('two separated foreground components fail the gate', () => {
  const { current, reference } = frameWithRectangles([
    { left: 12, top: 16, right: 24, bottom: 28 },
    { left: 40, top: 16, right: 52, bottom: 28 },
  ]);

  const result = evaluateSingleObjectGate(current, reference, { width: WIDTH, height: HEIGHT });

  assert.equal(result.passed, false);
  assert.equal(result.componentCount, 2);
});

test('near-full-frame foreground fails closed', () => {
  const { current, reference } = frameWithRectangles([
    { left: 0, top: 0, right: WIDTH, bottom: HEIGHT },
  ]);

  const result = evaluateSingleObjectGate(current, reference, { width: WIDTH, height: HEIGHT });

  assert.equal(result.passed, false);
  assert.equal(result.reason, 'foreground_too_large');
});
