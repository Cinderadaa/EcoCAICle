'use client';
import { useEffect, useRef } from 'react';
export function PageHeading({eyebrow='Configuration',title,description,children}){return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div><div className="heading-actions">{children}</div></div>;}
export function Badge({children,tone=''}){return <span className={`badge ${tone}`}>{children}</span>;}
export function Notice({children}){return children?<div role="status" className="admin-notice">{children}</div>:null;}
export function Modal({title,children,onClose}){const ref=useRef();useEffect(()=>{const el=ref.current;el.showModal();return ()=>el.close();},[]);return <dialog ref={ref} className="admin-dialog" onCancel={onClose}><div className="dialog-heading"><h2>{title}</h2><button aria-label="Close dialog" onClick={onClose}>×</button></div>{children}</dialog>;}
export function Empty({title,children}){return <div className="empty-state"><span className="empty-symbol">≡</span><h3>{title}</h3><p>{children}</p></div>;}
export function LocationSelect({locations,value,onChange}){return <label>Location<select value={value} onChange={e=>onChange(e.target.value)}>{locations.map(l=><option key={l.id} value={l.id}>{l.name} — {l.id}{!l.reference?' (sample)':''}</option>)}</select></label>;}
