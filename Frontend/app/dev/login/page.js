'use client';
import { useState } from 'react';
import { useRouter } from 'next/navigation';
import styles from '../../login/login.module.css';

export default function DevelopmentLoginPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('');
    const form = new FormData(event.currentTarget);
    try {
      const response = await fetch('/api/auth/dev-login', {
        method: 'POST', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: form.get('username'), password: form.get('password') }),
      });
      if (!response.ok) throw new Error('Development login unavailable or credentials invalid.');
      router.replace('/back-office'); router.refresh();
    } catch (err) { setError(err.message); setBusy(false); }
  }
  return <main className={styles.portal}><section className={styles.card}>
    <h1>Development Login</h1><p>Isolated development environment only.</p>
    <form onSubmit={submit} style={{ display: 'grid', gap: 16, textAlign: 'left' }}>
      <label>Username<input name="username" autoComplete="username" required maxLength={64} /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={512} /></label>
      <button disabled={busy}>{busy ? 'Signing in…' : 'Development login'}</button>
      {error && <p role="alert" className={styles.error}>{error}</p>}
    </form>
  </section></main>;
}
