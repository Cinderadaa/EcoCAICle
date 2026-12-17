'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { createContext, useContext, useEffect, useState } from 'react';
import { adminRequest } from '../../lib/adminClient';
import AdminLogout from '../AdminLogout';

const Workspace = createContext(null);
export const useWorkspace = () => useContext(Workspace);
export const sections = [
  ['การตั้งค่า', [['ตั้งค่า AI','/back-office','sliders'],['สถานที่','/back-office/locations','pin'],['จัดการถัง','/back-office/bins','bin'],['กฎการคัดแยก','/back-office/rulebooks','book'],['การตั้งค่า Kiosk','/back-office/kiosk','sliders']]],
  ['งานประจำวัน', [['ประวัติการคัดแยก','/back-office/scan-history','history'],['ตรวจผล','/review','check'],['รายการที่ต้องแก้ไข','/review/errors','alert']]],
  ['ผู้ดูแลระบบ', [['บันทึกการเปลี่ยนแปลง','/back-office/audit-logs','list']]],
];
export function Icon({name}) {
  const paths = {sliders:'M4 7h16M4 17h16M8 4v6M16 14v6',pin:'M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0ZM12 7v5',bin:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',book:'M4 3h6a3 3 0 0 1 3 3v15a4 4 0 0 0-4-2H4ZM20 3h-4a3 3 0 0 0-3 3v15a4 4 0 0 1 4-2h3Z',history:'M3 11a9 9 0 1 1 3 8M3 4v7h7M12 7v6l4 2',check:'M9 3h6M8 5H5v16h14V5h-3M8 13l3 3 5-6',alert:'m12 3 10 18H2ZM12 9v5M12 17v1',list:'M8 5h13M8 12h13M8 19h13M3 5h1M3 12h1M3 19h1'};
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name] || paths.list}/></svg>;
}
function fromApi(row){const bins=(row.bins||[]).map(b=>({...b,waste_stream:(()=>{try{return JSON.parse(b.waste_stream||'[]');}catch{return [];}})()}));const config=row.draft||row.published||{location_id:row.id,location_name:row.name,mapping_version:'unpublished',bins:bins.map(b=>({bin_id:b.id,bin_number:Number(b.bin_number),bin_name:b.name,enabled:!!b.active,color:b.color,display_order:b.display_order,instructions:b.instructions,categories:b.waste_stream.join(', ')})),category_mapping:{},mapping_rulebook:{version:'unpublished',ordered_rules:[],confidence_overrides:[]}};return {...row,bins,id:row.id,name:row.name,description:row.description||'',enabled:!!row.active,config};}
export default function AdminWorkspace({children,identity}) {
 const path=usePathname(); const [locations,setLocations]=useState([]); const [locationId,setLocationId]=useState('ICT-001');
 useEffect(()=>{let alive=true;adminRequest('/api/admin/locations').then(data=>{if(!alive)return;const rows=(data.items||[]).map(fromApi);setLocations(rows);if(!rows.some(x=>x.id===locationId))setLocationId(rows.find(x=>x.id==='ICT-001')?.id||rows[0]?.id||'');}).catch(()=>{});return()=>{alive=false;};},[]);
 const refreshLocations=async()=>{const data=await adminRequest('/api/admin/locations');const rows=(data.items||[]).map(fromApi);setLocations(rows);return rows;};
 const current=sections.flatMap(s=>s[1]).filter(([,url])=>path===url || (url==='/back-office/locations' && path.startsWith(url+'/')))[0];
 const title=current?.[0] || 'Workspace';
 return <Workspace.Provider value={{locations,setLocations,locationId,setLocationId,refreshLocations}}><div className="admin-shell admin-interactive">
 <aside className="admin-side"><Link className="admin-brand" href="/back-office"><span className="brand-mark">E</span><span>EcoAICle<small>BACK OFFICE</small></span></Link>
 {sections.map(([heading,links])=><section key={heading}><div className="admin-group">{heading}</div><nav className="admin-nav" aria-label={heading}>{links.map(([label,href,icon])=>{const active=title===label;return <Link key={href} href={href} aria-current={active?'page':undefined}><Icon name={icon}/>{label}</Link>;})}</nav></section>)}
 <div className="sidebar-foot"><span className="status-dot"/> ผู้ดูแลระบบ<small>สำหรับผู้ดูแลระบบ</small></div></aside>
 <div className="admin-main"><header className="admin-top"><span>ศูนย์ผู้ดูแล <span className="breadcrumb-separator">/</span> <strong>{title}</strong></span><div className="admin-profile"><span className="avatar">AD</span><span>{identity.username}<small>ผู้ดูแลระบบ</small></span><Link className="admin-kiosk-link" href="/">ไปหน้าคัดแยก</Link><AdminLogout/></div></header>
 <main className="admin-content">{children}</main></div></div></Workspace.Provider>;
}
