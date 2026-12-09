'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { createContext, useContext, useState } from 'react';
import reference from '../../../../Backend/internal_api/config/locations/ICT-001.json';
import AdminLogout from '../AdminLogout';

const Workspace = createContext(null);
export const useWorkspace = () => useContext(Workspace);
export const sections = [
  ['Configuration', [['AI Configuration','/back-office','sliders'],['Locations','/back-office/locations','pin'],['Bin Management','/back-office/bins','bin'],['Rulebook Management','/back-office/rulebooks','book']]],
  ['Operations', [['Scan History','/scan-history','history'],['Classification Review','/review','check'],['Review Errors','/review/errors','alert']]],
  ['Administration', [['Audit Logs','/back-office/audit-logs','list']]],
];
export function Icon({name}) {
  const paths = {sliders:'M4 7h16M4 17h16M8 4v6M16 14v6',pin:'M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0ZM12 7v5',bin:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',book:'M4 3h6a3 3 0 0 1 3 3v15a4 4 0 0 0-4-2H4ZM20 3h-4a3 3 0 0 0-3 3v15a4 4 0 0 1 4-2h3Z',history:'M3 11a9 9 0 1 1 3 8M3 4v7h7M12 7v6l4 2',check:'M9 3h6M8 5H5v16h14V5h-3M8 13l3 3 5-6',alert:'m12 3 10 18H2ZM12 9v5M12 17v1',list:'M8 5h13M8 12h13M8 19h13M3 5h1M3 12h1M3 19h1'};
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name] || paths.list}/></svg>;
}
function initialLocations(){return [{id:reference.location_id,name:reference.location_name,description:'ICT reference waste sorting location',enabled:reference.enabled,config:structuredClone(reference),reference:true}, {id:'DEMO-002',name:'North office · sample',description:'Illustrative four-bin location. Not a deployed site.',enabled:false,reference:false,config:{...structuredClone(reference),location_id:'DEMO-002',location_name:'North office · sample',mapping_version:'sample-draft',bins:reference.bins.slice(0,4).map((b,i)=>({...b,bin_id:`DEMO-002-B0${i+1}`})),category_mapping:{general:'DEMO-002-B01'},classification_policy:{confidence_threshold:0.7,unknown_fallback:{enabled:true,applies_to:['unknown','low_confidence'],bin_id:'DEMO-002-B01',reason:'sample_fallback'}},preparation:{enabled:false},food_contamination_flow:{enabled:false},object_name_overrides:[],mapping_rulebook:{version:'sample-draft',ordered_rules:[{id:'fallback',bin_id:'DEMO-002-B01',mapping_reason:'sample_fallback'}],confidence_overrides:[]}}}];}
export default function AdminWorkspace({children,preview,identity}) {
 const path=usePathname(); const [locations,setLocations]=useState(initialLocations); const [locationId,setLocationId]=useState('ICT-001');
 const current=sections.flatMap(s=>s[1]).filter(([,url])=>path===url || (url==='/back-office/locations' && path.startsWith(url+'/')))[0];
 const title=current?.[0] || 'Workspace';
 return <Workspace.Provider value={{preview,locations,setLocations,locationId,setLocationId}}><div className="admin-shell" data-ui-preview={String(preview)}>
 <aside className="admin-side"><Link className="admin-brand" href="/back-office"><span className="brand-mark">E</span><span>EcoAICle<small>BACK OFFICE</small></span></Link>
 {sections.map(([heading,links])=><section key={heading}><div className="admin-group">{heading}</div><nav className="admin-nav" aria-label={heading}>{links.map(([label,href,icon])=>{const active=title===label;return <Link key={href} href={href} aria-current={active?'page':undefined}><Icon name={icon}/>{label}</Link>;})}</nav></section>)}
 <div className="sidebar-foot"><span className="status-dot"/> {preview?'Development workspace':'Administration'}<small>{preview?'Local preview · no persistence':'Protected administrator access'}</small></div></aside>
 <div className="admin-main"><header className="admin-top"><span>Workspace <span className="breadcrumb-separator">/</span> <strong>{title}</strong></span><div className="admin-profile"><span className="avatar">AD</span><span>{identity.username}<small>Administrator</small></span>{!preview&&<AdminLogout/>}</div></header>
 <main className="admin-content">{preview&&<div className="preview-banner"><Icon name="alert"/><span><strong>Development preview</strong> Reference and sample configurations only. Changes stay in this tab; no production records or AI requests.</span><span className="badge">NOT LIVE</span></div>}{children}</main></div></div></Workspace.Provider>;
}
