import { existsSync, readFileSync } from 'node:fs';
import { parseEnv } from 'node:util';

// Local CLI runs share the repository .env, but never import backend secrets
// into process.env or Next's public `env` configuration. Containers use the
// explicit Compose allowlist and do not contain this file.
const rootEnvironment = new URL('../.env', import.meta.url);
if (existsSync(rootEnvironment)) {
  const values = parseEnv(readFileSync(rootEnvironment, 'utf8'));
  for (const key of [
    'MODEL_BASE_URL', 'ECOAICLE_ENVIRONMENT', 'ECOAICLE_LOCAL_AUTH_ENABLED',
    'ECOAICLE_SCAN_HISTORY_ENABLED', 'ECOCAICLE_LOCATION_ID',
    'NEXT_PUBLIC_LOW_CONFIDENCE_THRESHOLD',
    'NEXT_PUBLIC_LIQUID_DISPOSAL_GUIDANCE',
  ]) {
    if (process.env[key] === undefined && values[key] !== undefined) {
      process.env[key] = values[key];
    }
  }
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Keep development bundles separate from production builds. Reusing the
  // same directory can leave webpack-runtime pointing at stale/missing chunks
  // when dev and build are run at different times.
  distDir: process.env.NODE_ENV === 'development' ? '.next-dev' : '.next',
  experimental: {
    forceSwcTransforms: true
  }
};
export default nextConfig;
