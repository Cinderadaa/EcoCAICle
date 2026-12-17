'use client';
import {useEffect,useState} from 'react';
import {adminRequest} from '../../lib/adminClient';

export default function RulebookCreation({location,schema,categoryLabel,onSaved}) {
  const [mode,setMode]=useState('form');
  const [targets,setTargets]=useState({});
  const [threshold,setThreshold]=useState('');
  const [fallback,setFallback]=useState('');
  const [file,setFile]=useState(null);
  const [preview,setPreview]=useState(null);
  const [message,setMessage]=useState('');
  const [busy,setBusy]=useState(false);
  const [ack,setAck]=useState(false);
  useEffect(()=>{setTargets({});setThreshold('');setFallback('');setFile(null);setPreview(null);setMessage('');setAck(false);},[location.id]);
  const categories=(schema?.waste_categories||[]).filter(c=>c!=='unknown');
  const bins=location.bins.filter(b=>b.active);
  const rows=()=>[...categories.map(key=>({kind:'category',key,bin_id:targets[key]||'',value:''})),
    {kind:'setting',key:'fallback_bin_id',bin_id:fallback,value:''},
    {kind:'setting',key:'confidence_threshold',bin_id:'',value:threshold}];
  async function validate(e) {
    e.preventDefault();setBusy(true);setMessage('');setPreview(null);
    try {
      let payload;
      if(mode==='form') payload={rows:rows()};
      else {
        if(!file || !/\.(xlsx|csv|json)$/i.test(file.name) || file.size>700000 || !file.size)throw new Error('เลือกไฟล์ .xlsx, .csv หรือ .json ขนาดไม่เกิน 700000 bytes');
        const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
        for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
        payload={filename:file.name,content_base64:btoa(binary)};
      }
      const data=await adminRequest(`/api/admin/locations/${encodeURIComponent(location.id)}/rulebook/preview`,{method:'POST',body:JSON.stringify(payload)});
      setPreview(data);setMessage('ตรวจสอบผ่าน — ตรวจตัวอย่างก่อนบันทึกฉบับร่าง ยังไม่เผยแพร่');
    }catch(e){setMessage(e.message);}finally{setBusy(false);}
  }
  async function save() {
    setBusy(true);setMessage('');
    try {
      await adminRequest(`/api/admin/locations/${encodeURIComponent(location.id)}/draft`,{method:'PUT',body:JSON.stringify({config:preview.config})});
      await onSaved();setPreview(null);setMessage('บันทึกฉบับร่างแล้ว — ใช้ส่วนจัดการกฎด้านล่างเพื่อตรวจสอบ จำลอง และเผยแพร่');
    }catch(e){setMessage(e.message);}finally{setBusy(false);}
  }
  const options=<><option value="">เลือกถังปลายทาง</option>{bins.map(b=><option key={b.id} value={b.id}>{b.bin_number} · {b.name} ({b.id})</option>)}</>;
  const csvTemplate='kind,key,bin_id,value\n'+rows().map(r=>[r.kind,r.key,r.bin_id,r.value].join(',')).join('\n');
  return <details className="admin-card" key={location.id}>
    <summary>สร้างชุดกฎ / นำเข้าไฟล์</summary>
    <p>กรอกถังปลายทางเองทุกประเภท ไม่เดาจากชื่อถังหรือคัดลอกนโยบายของสถานที่อื่น</p>
    <form onSubmit={validate}><fieldset disabled={busy}>
      <label>วิธีสร้างชุดกฎ<select value={mode} onChange={e=>{setMode(e.target.value);setPreview(null);setMessage('');}}><option value="form">กรอกแบบฟอร์ม</option><option value="file">นำเข้า Excel / CSV / JSON</option></select></label>
      {mode==='form'?<>
        <p>การกำหนดประเภททั่วไปใช้กับวัสดุสะอาดและแห้งเท่านั้น วัสดุเปื้อน/ไม่ทราบประเภท/ความมั่นใจต่ำใช้ถังสำรองที่เลือก ไม่มีการสร้างชื่อวัตถุ วัสดุ หรือเส้นทางเตรียมก่อนทิ้งให้เอง</p>
        <p>คงกฎความปลอดภัยเดิม: แผงยามียาหรือไม่ทราบ → ถังอันตรายหมายเลข 9; แผงยาว่าง → ถังทั่วไปหมายเลข 1 ต้องมีถังและกำหนดปลายทางให้ตรงก่อนสร้าง</p>
        <div className="admin-grid">{categories.map(c=><label key={c}>{categoryLabel(c)} ({c})<select required aria-label={`ปลายทาง ${c}`} value={targets[c]||''} onChange={e=>{setTargets({...targets,[c]:e.target.value});setPreview(null);}}>{options}</select></label>)}</div>
        <label>ถังสำรอง<select required value={fallback} onChange={e=>{setFallback(e.target.value);setPreview(null);}}>{options}</select></label>
        <label>เกณฑ์ความมั่นใจ<input required type="number" min="0" max="1" step="any" value={threshold} onChange={e=>{setThreshold(e.target.value);setPreview(null);}}/></label>
        <label><input type="checkbox" required checked={ack} onChange={e=>{setAck(e.target.checked);setPreview(null);}}/> ยืนยันปลายทางและขอบเขตกฎที่ระบุข้างต้น</label>
      </>:<>
        <label>ไฟล์ชุดกฎ<input type="file" accept=".xlsx,.csv,.json" onChange={e=>{setFile(e.target.files?.[0]||null);setPreview(null);}} required/></label>
        <p>Excel ใช้ 1 sheet, CSV เป็น UTF-8 มีคอลัมน์ kind,key,bin_id,value ตามลำดับ ไม่รองรับสูตร; JSON เป็น configuration เต็มของสถานที่นี้ หรือ array ของแถวรูปแบบเดียวกับ CSV</p>
        <p>category: key=ประเภทขยะ, bin_id=ถังปลายทาง, value ว่าง; setting: fallback_bin_id ใส่ bin_id, confidence_threshold ใส่ value ต้องระบุทุกประเภท ห้ามข้ามค่าที่ไม่มีข้อมูล</p>
        <a download="rulebook-template.csv" href={`data:text/csv;charset=utf-8,${encodeURIComponent(csvTemplate)}`}>ดาวน์โหลด CSV แบบฟอร์ม (เปิดและบันทึกเป็น .xlsx ได้)</a>
        <p>การนำเข้าตารางใช้กฎสะอาด/แห้งและกฎความปลอดภัยเดียวกับแบบฟอร์มข้างต้น ไม่เดา disposal rule ที่ขาด</p>
      </>}
      <button type="submit" disabled={!categories.length || !bins.length}>ตรวจสอบและดูตัวอย่าง</button>
    </fieldset></form>
    {message&&<p role="status">{message}</p>}
    {preview&&<section aria-label="ตัวอย่างชุดกฎ"><h3>ตัวอย่างชุดกฎ — {preview.config.location_name}</h3>
      {preview.warnings?.map((w,i)=><p key={i}>{w.code}: {w.message}</p>)}
      <pre style={{maxHeight:320,overflow:'auto'}}>{JSON.stringify(preview.config,null,2)}</pre>
      <button disabled={busy} onClick={save}>ยืนยันบันทึกเป็น Draft</button>
    </section>}
  </details>;
}
