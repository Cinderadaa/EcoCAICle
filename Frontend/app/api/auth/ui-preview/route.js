import { NextResponse } from 'next/server';
import { isUiPreview } from '@/lib/uiPreview';
export const dynamic = 'force-dynamic';
export function GET() {
  const enabled = isUiPreview();
  return NextResponse.json({ enabled }, { headers: { 'Cache-Control': 'no-store' } });
}
