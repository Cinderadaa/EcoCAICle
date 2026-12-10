'use client';
import {useEffect,useState} from 'react';
import {adminRequest} from '../../../src/lib/adminClient';
import {PageHeading,Notice,Empty,AuditTable} from '@/components/admin/UI';

export default function AuditLogs(){
  const [items,setItems]=useState([]);const [error,setError]=useState('');const [loading,setLoading]=useState(true);
  useEffect(()=>{let alive=true;adminRequest('/api/admin/audit-logs?limit=100&offset=0').then(data=>{if(alive)setItems(data.items||[]);}).catch(()=>{if(alive)setError('ไม่สามารถโหลดบันทึกการเปลี่ยนแปลงได้ กรุณาลองอีกครั้ง');}).finally(()=>{if(alive)setLoading(false);});return()=>{alive=false;};},[]);
  return <><PageHeading title="บันทึกการเปลี่ยนแปลง" description="ตรวจสอบประวัติการแก้ไขสถานที่ ถัง ชุดกฎ และการตั้งค่า AI"/><Notice>{error}</Notice>{loading?<div className="admin-card">กำลังโหลดบันทึก…</div>:items.length?<div className="admin-card no-pad"><AuditTable items={items}/></div>:!error&&<Empty title="ยังไม่มีรายการเปลี่ยนแปลง">เมื่อมีการเปลี่ยนแปลง ระบบจะแสดงรายการไว้ที่นี่</Empty>}</>;
}
