import {notFound} from 'next/navigation';
import Home from '../../page';
export const dynamic = 'force-dynamic';
export default async function KioskPage({params}) {
  if (!/^[A-Za-z0-9_-]{32}$/.test(params.id)) notFound();
  let metadata;
  try {
    const response = await fetch(`${process.env.MODEL_BASE_URL || 'http://127.0.0.1:8001'}/kiosks/${params.id}`, {cache:'no-store', redirect:'error', signal:AbortSignal.timeout(15000)});
    if (response.status === 404) notFound();
    if (response.ok) metadata = await response.json();
  } catch (error) { if (error?.digest?.startsWith('NEXT_NOT_FOUND')) throw error; }
  if (!metadata) return <main><h1>Kiosk ไม่พร้อมใช้งาน</h1><p>กรุณาติดต่อผู้ดูแลเพื่อตรวจสอบสถานที่และ snapshot ที่เปิดใช้</p></main>;
  return <Home key={params.id} classifyEndpoint={`/api/kiosk/${params.id}/classify`} locationName={metadata.location_name}/>;
}
