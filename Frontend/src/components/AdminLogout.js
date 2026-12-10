'use client';
import { useState } from 'react';
import { adminRequest } from '../lib/adminClient';

export default function AdminLogout() {
  const [error, setError] = useState('');
  return <><button type="button" onClick={async () => {
    try {
      await adminRequest('/api/auth/logout', { method: 'POST' });
      window.location.assign('/login');
    } catch (err) { setError(err.message); }
  }}>ออกจากระบบ</button>{error && <span role="alert">{error}</span>}</>;
}
