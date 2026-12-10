import { notFound } from 'next/navigation';
import ScanHistory from '../../scan-history/scan-history';

export const dynamic = 'force-dynamic';

export default function BackOfficeScanHistoryPage() {
  if (process.env.ECOAICLE_SCAN_HISTORY_ENABLED !== '1') {
    notFound();
  }
  return <ScanHistory />;
}
