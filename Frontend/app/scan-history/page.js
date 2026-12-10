import { redirect } from 'next/navigation';

export const dynamic = 'force-dynamic';

export default function ScanHistoryPage({ searchParams }) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(searchParams || {})) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== undefined) query.append(key, item);
    }
  }
  const suffix = query.toString();
  redirect(`/back-office/scan-history${suffix ? `?${suffix}` : ''}`);
}
