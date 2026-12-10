import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const repositoryRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const referenceConfig = (path) => JSON.parse(readFileSync(resolve(repositoryRoot, path), 'utf8'));

test('Back Office preview location stays synchronized with the active backend rulebook', () => {
  assert.deepEqual(
    referenceConfig('examples/locations/ICT-001.json'),
    referenceConfig('Backend/internal_api/config/locations/ICT-001.json'),
  );
});
