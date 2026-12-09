'use client';
import { useState } from 'react';
import Image from 'next/image';
import styles from './login.module.css';

export default function LoginPage() {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function signIn() {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/auth/sso-start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: '{}', credentials: 'same-origin', cache: 'no-store',
        signal: AbortSignal.timeout(15000),
      });
      const body = await response.json();
      if (!response.ok) throw new Error('Corporate sign-in is unavailable. Please contact your administrator.');
      // Only the reviewed backend adapter may supply this server-owned URL.
      const target = new URL(body.authorization_url);
      if (target.protocol !== 'https:' || target.username || target.password || target.hash) throw new Error('Invalid authorization response.');
      window.location.assign(target.href);
    } catch {
      setError('Corporate sign-in is unavailable. Please contact your administrator.');
      setBusy(false);
    }
  }
  return <main className={styles.portal}>
    <section className={styles.card} aria-labelledby="portal-title">
      <Image src="/Logo.png" alt="EcoAICle" width={220} height={100} className={styles.logo} priority />
      <h1 id="portal-title">Administration Portal</h1>
      <p>Sign in with your corporate account to continue.</p>
      <button type="button" onClick={signIn} disabled={busy} aria-busy={busy}>
        {busy ? 'Connecting to Corporate SSO…' : 'Sign in with Corporate SSO'}
      </button>
      {error && <p role="alert" className={styles.error}>{error}</p>}
    </section>
  </main>;
}
