'use client';
import { useEffect, useState } from 'react';
import Image from 'next/image';
import styles from './login.module.css';

export default function LoginPage() {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const reason = new URLSearchParams(window.location.search).get('error');
    const messages = {
      unauthorized: 'ไม่สามารถยืนยันข้อมูลบัญชีบริษัทได้ กรุณาติดต่อผู้ดูแลระบบ',
      invalid_state: 'เซสชันเข้าสู่ระบบไม่ถูกต้องหรือหมดอายุ กรุณาเริ่มเข้าสู่ระบบจากหน้านี้อีกครั้ง',
      signin_failed: 'เข้าสู่ระบบไม่สำเร็จ กรุณาเริ่มจากหน้านี้ ไม่ใช่เปิด URL callback โดยตรง',
      signin_unavailable: 'ระบบเข้าสู่ระบบบริษัทยังไม่พร้อม กรุณาติดต่อผู้ดูแล',
    };
    if (messages[reason]) setError(messages[reason]);
  }, []);
  async function signIn() {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/auth/sso-start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: '{}', credentials: 'same-origin', cache: 'no-store',
        signal: AbortSignal.timeout(15000),
      });
      const body = await response.json();
      if (!response.ok) throw new Error('ระบบเข้าสู่ระบบบัญชีบริษัทยังไม่พร้อม กรุณาติดต่อผู้ดูแลระบบ');
      // Only the reviewed backend adapter may supply this server-owned URL.
      const target = new URL(body.authorization_url);
      if (target.protocol !== 'https:' || target.username || target.password || target.hash) throw new Error('ได้รับข้อมูลยืนยันตัวตนไม่ถูกต้อง กรุณาลองอีกครั้ง');
      window.location.assign(target.href);
    } catch {
      setError('ระบบเข้าสู่ระบบบัญชีบริษัทยังไม่พร้อม กรุณาติดต่อผู้ดูแลระบบ');
      setBusy(false);
    }
  }
  return <main className={`${styles.portal} admin-interactive`}>
    <section className={styles.card} aria-labelledby="portal-title">
      <Image src="/Logo.png" alt="EcoAICle" width={220} height={100} className={styles.logo} priority />
      <h1 id="portal-title">เข้าสู่ระบบผู้ดูแล</h1>
      <p>เข้าสู่ Back Office ด้วยบัญชีบริษัท เพื่อจัดการระบบและดูประวัติการสแกน</p>
      <button type="button" onClick={signIn} disabled={busy} aria-busy={busy}>
        {busy ? 'กำลังเชื่อมต่อระบบบัญชีบริษัท…' : 'เข้าสู่ระบบด้วยบัญชีบริษัท'}
      </button>
      {error && <p role="alert" className={styles.error}>{error}</p>}
    </section>
  </main>;
}
