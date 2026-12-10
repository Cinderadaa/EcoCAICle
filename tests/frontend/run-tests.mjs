#!/usr/bin/env node
// Node's native test runner for frontend unit and API-integration tests.
import { readdirSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const suite = process.argv[2] || 'all';
if (!['unit', 'integration', 'all'].includes(suite)) throw new Error('Use unit, integration or all');
const integration = resolve(root, 'tests/frontend/integration');
const unit = resolve(root, 'tests/frontend/unit');
const dirs = suite === 'all' ? [unit, integration] : [suite === 'unit' ? unit : integration];
const files = dirs.flatMap((dir) => readdirSync(dir).filter((f) => f.endsWith('.test.js')).map((f) => resolve(dir, f))).sort();
const artifacts = resolve(process.env.ECOAICLE_TEST_ARTIFACTS || resolve(root, 'test-artifacts/frontend'), suite);
mkdirSync(artifacts, { recursive: true });
const result = spawnSync(process.execPath, ['--test', '--experimental-test-coverage',
  '--test-reporter=spec', '--test-reporter-destination=stdout',
  '--test-reporter=junit', `--test-reporter-destination=${artifacts}/junit.xml`,
  '--test-reporter=lcov', `--test-reporter-destination=${artifacts}/coverage.lcov`, ...files],
  { cwd: root, stdio: 'inherit' });
if (result.error) throw result.error;
process.exit(result.status ?? 1);
