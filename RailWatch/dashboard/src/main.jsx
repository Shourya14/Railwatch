import React, {useCallback, useEffect, useRef, useState} from 'react';
import {createRoot} from 'react-dom/client';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './style.css';

const time = new Intl.DateTimeFormat('en-IN', {
  timeZone:'Asia/Kolkata', day:'2-digit', month:'short', hour:'2-digit', minute:'2-digit', hourCycle:'h23'
});
const stamp = value => value == null ? '—' : time.format(value * 1000);
const active = row => ['SCHEDULED','ESCALATED'].includes(row.status);
const segmentNames = ['North Line','East Spur','West Loop'];
const pages = ['Command','Schedule','Fleet health','Photo check','Export'];
const range = (start,end) => start == null ? '—' : `${stamp(start)} – ${stamp(end)}`;

function Badge({children}) {
  return <span className={`badge ${String(children).toLowerCase()}`}>{children}</span>;
}

function Queue({rows, select}) {
  if (!rows.length) return <p className="empty">No reports to display.</p>;
  return <div className="table"><table><thead><tr>
    <th>Report</th><th>Track location</th><th>Priority</th><th>Status</th><th>Defect check</th><th>Repair window · IST</th>
  </tr></thead><tbody>{rows.map(row => <tr key={row.id}>
    <td><button className="link" onClick={() => select(row.id)}>RW-{row.id.slice(0,6).toUpperCase()}</button></td>
    <td>{row.segment}<small>KM {row.km} · {row.sensor}</small></td>
    <td><Badge>{row.priority}</Badge></td><td><Badge>{row.status}</Badge>{row.late_s > 0 && <small>Late: +{Math.ceil(row.late_s/60)} min</small>}</td>
    <td>{row.verification?.state === 'CONFIRMED' ? <Badge>Confirmed</Badge> : <Badge>Sensor only</Badge>}</td>
    <td>{range(row.start,row.end)}<small>{row.crew}</small></td>
  </tr>)}</tbody></table></div>;
}

function MapView({location}) {
  const element = useRef(null);
  const lat = location?.lat;
  const lon = location?.lon;
  useEffect(() => {
    if (lat == null || lon == null) return;
    const map = L.map(element.current).setView([lat,lon],15);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(map);
    L.circleMarker([lat,lon], {radius:9, color:'#176b60'}).addTo(map);
    return () => map.remove();
  }, [lat,lon]);
  if (lat == null || lon == null) return <p>GPS unavailable for this report.</p>;
  return <><div ref={element} className="map" aria-label="GPS evidence map"/><p>
    {lat.toFixed(5)}, {lon.toFixed(5)} {location.accuracy != null && `· ±${location.accuracy} m`}
  </p></>;
}

function Photo({photo, api}) {
  const [url,setUrl] = useState('');
  const [failed,setFailed] = useState(false);
  useEffect(() => {
    let objectUrl, cancelled = false;
    api('/images/'+photo.id, {}, true).then(async resp => {
      const blob = await resp.blob();
      if (!cancelled) {
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      }
    }).catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  },[photo.id,api]);
  return <figure>
    {url ? <img src={url} alt="Inspection evidence"/> : <p>{failed ? 'Photo unavailable' : 'Loading photo…'}</p>}
    <figcaption>{photo.description}{photo.confidence != null && ` · ${Math.round(photo.confidence*100)}% model score`}</figcaption>
  </figure>;
}

function Detail({row, api, inspector, refresh, back}) {
  const [name,setName] = useState('');
  const [note,setNote] = useState('');
  const [action,setAction] = useState('close');
  const [message,setMessage] = useState('');
  const [busy,setBusy] = useState(false);
  if (!row) return <p>Loading defect…</p>;
  async function review(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      await api('/reports/'+row.id,{method:'PATCH', json:{action, inspector:name, note}, key:inspector});
      setNote('');
      refresh();
    } catch (error) { setMessage(error.message); }
    finally { setBusy(false); }
  }
  return <>
    <button className="link" onClick={back}>← Command</button>
    <h1>{row.segment} · KM {row.km}</h1>
    <div className="headline"><Badge>{row.priority}</Badge><Badge>{row.status}</Badge>{row.late_s > 0 && <Badge>Late +{Math.ceil(row.late_s/60)} min</Badge>}<span>{row.sensor}</span></div>
    <div className="columns">
      <section className="panel"><h2>Evidence</h2>
        <p><strong>{row.verdict?.description || 'Unconfirmed, inspect'}</strong> · {row.sightings.length} sightings</p>
        {row.verification?.state === 'CONFIRMED'
          ? <p className="notice" role="status"><strong>Confirmed defect:</strong> the {row.verification.sensor} sensor and the photo check agree ({row.verification.label.replace('_',' ')}).</p>
          : <p className="notice" role="status"><strong>Sensor only, not confirmed:</strong> {row.verification?.reason}. The report stays active and scheduled; only a named inspector can dismiss it.</p>}
        {!row.images.some(photo => photo.source === 'mobilenet_v3') && <p className="notice" role="status">No trained-model verification for this report{row.images.some(photo => photo.source === 'model_error') ? ': the model failed on this image' : row.images.some(photo => photo.source === 'opencv_heuristic') ? ': only the OpenCV heuristic checked it (unvalidated, never reports no defect)' : ': no trained model is loaded'}. The sensor event is still treated as a real hazard. Inspect the photo yourself.</p>}
        {row.images.length ? row.images.map(photo => <Photo key={photo.id} photo={photo} api={api}/>) : <p>No photo was received.</p>}
      </section>
      <section className="panel"><h2>Location and disposition</h2>
        <MapView location={row.sightings.find(item => item.lat != null)}/>
        <p>Simulated repair window · {range(row.start,row.end)}</p>
        {active(row) && <form onSubmit={review}>
          <label>Inspector name<input required maxLength="100" value={name} onChange={e=>setName(e.target.value)}/></label>
          <label>Inspection note<textarea required maxLength="2000" value={note} onChange={e=>setNote(e.target.value)}/></label>
          <label>Disposition<select value={action} onChange={e=>setAction(e.target.value)}><option value="close">Close repair</option><option value="dismiss">Dismiss after inspection</option></select></label>
          <button className="primary" disabled={busy || !inspector}>Record disposition</button>
          {!inspector && <small>Enter the inspector key in Connection to review reports.</small>}
          {message && <p role="alert">{message}</p>}
        </form>}
      </section>
    </div>
    <section className="panel"><h2>Audit trail</h2>
      <ol className="audit">{row.audit.map(item => <li key={item.id}><strong>{item.action}</strong> · {item.actor} · {stamp(item.timestamp)} <small>{item.detail.note || JSON.stringify(item.detail)}</small></li>)}</ol>
    </section>
  </>;
}

function Timeline({schedule, select}) {
  const first = schedule.now;
  const span = 86400;
  const tracks = [...new Set([...segmentNames, ...schedule.jobs.map(r=>r.segment)])];
  function bars(entries, type) {
    return entries.filter(r=>r.start != null && r.end > first && r.start < first+span).map(r=>
      <div key={r.id} className={`bar ${type} ${r.held ? 'held' : ''}`}
        title={`${r.id}: ${range(r.start,r.end)}`}
        style={{left: (Math.max(first,r.start)-first)*100/span+'%',
          width:(Math.min(first+span,r.end)-Math.max(first,r.start))*100/span+'%'}}/>);
  }
  return <>
    <section className="panel"><h2>Train movements and repairs · IST</h2>
      <div className="timeline-labels">{[0,6,12,18,24].map(h=><span key={h}>{stamp(first+h*3600)}</span>)}</div>
      {tracks.map(segment=><div className="segment" key={segment}><strong>{segment}</strong>
        <div className="track" aria-label={segment+' train movements'}>{bars(schedule.trains.filter(r=>r.segment===segment),'train')}</div>
        <div className="track" aria-label={segment+' repair windows'}>{bars(schedule.jobs.filter(r=>r.segment===segment),'repair')}</div>
      </div>)}
      <div className="legend"><span>● Train</span><span>● Held</span><span>● Repair</span></div>
      <ul className="train-list">{schedule.trains.map(train=><li key={train.id}>{train.id} · {range(train.start,train.end)} {train.held && <Badge>Held</Badge>}</li>)}</ul>
    </section>
    <section className="panel"><h2>Repair assignments</h2><Queue rows={schedule.jobs} select={select}/></section>
  </>;
}

function csv(rows) {
  const columns = ['id','segment','km','priority','sensor','status','created','start','end','crew'];
  const escape = raw => {
    let value = String(raw ?? '');
    if (/^[\s]*[=+@-]|^[\t\r\n]/.test(value)) value = "'"+value;
    return '"'+value.replaceAll('"','""')+'"';
  };
  const output = [columns.join(','), ...rows.map(row=>columns.map(key=>escape(row[key])).join(','))].join('\r\n');
  const url = URL.createObjectURL(new Blob([output], {type:'text/csv;charset=utf-8'}));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'railwatch-reports.csv';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function PhotoCheck({api}) {
  const [file,setFile] = useState(null);
  const [sensor,setSensor] = useState('IR_GAP');
  const [result,setResult] = useState(null);
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  async function run(event) {
    event.preventDefault();
    if (!file) return;
    setBusy(true); setError(''); setResult(null);
    try { setResult(await api(`/analyze?sensor=${sensor}&annotate=1`,{method:'POST',body:file})); }
    catch (problem) { setError(problem.message); }
    setBusy(false);
  }
  const shown = result?.opencv ?? result;
  return <><h1>Photo check</h1><section className="panel">
    <p>Upload a photo of the rail to see what the OpenCV check makes of it. This only analyses the photo: it does not create a report, block a line or schedule anything. Blue box: the region inspected. Red: a dark band (possible gap). Orange: a compact blob (possible obstruction).</p>
    <form onSubmit={run}>
      <label>Rail photo (JPEG, PNG or WebP, up to 5 MiB)<input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>setFile(e.target.files[0] ?? null)}/></label>
      <label>Sensor that fired<select value={sensor} onChange={e=>setSensor(e.target.value)}>
        <option value="IR_GAP">IR gap</option><option value="IR_OBSTRUCTION">IR obstruction</option><option value="UV_OBJECT">UV object</option></select></label>
      <button className="primary" disabled={!file || busy}>{busy ? 'Checking…' : 'Check photo'}</button>
    </form>
    {error && <div className="banner" role="alert">{error}</div>}
    {result && <>
      <p><strong>{result.description}</strong>{result.confidence != null && ` · confidence ${Math.round(result.confidence*100)}%`}</p>
      {result.source === 'opencv_heuristic' && <p className="notice" role="status">This is an OpenCV heuristic, not a trained model, and it has not been validated. It never reports "no defect". Gap score {result.details.gap_score}, obstruction score {result.details.obstruction_score}.</p>}
      {result.source !== 'opencv_heuristic' && result.opencv && <p className="notice" role="status">Production verdict above comes from the trained model. The OpenCV check for comparison: {result.opencv.description} (gap {result.details.gap_score}, obstruction {result.details.obstruction_score}).</p>}
      <img className="evidence" alt="Photo with the inspected region and any detections outlined" src={`data:image/jpeg;base64,${result.annotated}`}/>
    </>}
  </section></>;
}

function App() {
  const [page,setPage] = useState('Command');
  const [theme,setTheme] = useState(localStorage.getItem('rw-theme') || 'dark');
  const [keys,setKeys] = useState(()=>({api:sessionStorage.getItem('rw-api') || '', inspector:sessionStorage.getItem('rw-review') || ''}));
  const [connection,setConnection] = useState(!keys.api && !keys.inspector);
  const [rows,setRows] = useState([]);
  const [schedule,setSchedule] = useState(null);
  const [fleet,setFleet] = useState([]);
  const [selected,setSelected] = useState(null);
  const [detail,setDetail] = useState(null);
  const [error,setError] = useState('');
  const [critical,setCritical] = useState('');
  const [clock,setClock] = useState('');
  const [clockError,setClockError] = useState('');
  const [filter,setFilter] = useState('Active');
  const seen = useRef(null);
  const refreshSequence = useRef(0);
  const api = useCallback(async (path, options={}, raw=false) => {
    const {method='GET',json,body,key=keys.api || keys.inspector} = options;
    const resp = await fetch(path,{method,cache:'no-store',headers:{'X-API-Key':key,
      ...(json ? {'Content-Type':'application/json'} : {})},body:json ? JSON.stringify(json) : body});
    if (!resp.ok) {
      const message = (await resp.json().catch(()=>({}))).detail;
      throw new Error(typeof message === 'string' ? message : `Request failed (${resp.status})`);
    }
    return raw ? resp : resp.json();
  },[keys]);

  const refresh = useCallback(async () => {
    if (!keys.api && !keys.inspector) return;
    const sequence = ++refreshSequence.current;
    try {
      const [reports, nextSchedule, devices, report] = await Promise.all([
        api('/reports'),api('/schedule'),api('/fleet'),selected ? api('/reports/'+selected) : null
      ]);
      if (sequence !== refreshSequence.current) return;
      const criticals = new Set(reports.filter(r=>r.priority==='Critical' && active(r)).map(r=>r.id));
      if (seen.current) {
        const newCount = [...criticals].filter(id=>!seen.current.has(id)).length;
        if (newCount) setCritical(`${newCount} new critical ${newCount===1?'report':'reports'} received`);
      }
      seen.current=criticals;
      setRows(reports); setSchedule(nextSchedule); setFleet(devices); setDetail(report); setError('');
    } catch (err) { if (sequence === refreshSequence.current) setError(err.message); }
  },[api,keys,selected]);

  useEffect(()=>{
    refresh();
    const interval=setInterval(refresh,5000);
    return ()=>{clearInterval(interval); ++refreshSequence.current;};
  },[refresh]);
  useEffect(()=>{
    document.documentElement.dataset.theme=theme;
    localStorage.setItem('rw-theme',theme);
  },[theme]);

  function navigate(tab) { setPage(tab); setSelected(null); setDetail(null); }
  function select(id) { setDetail(null); setSelected(id); setPage('Detail'); }
  async function changeClock(timestamp) {
    try {
      await api('/clock',{method:'PATCH',key:keys.inspector,json:{timestamp}});
      setClockError('');
      refresh();
    } catch (err) { setClockError(err.message); }
  }
  function configure(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next = {api:form.get('api').trim(), inspector:form.get('inspector').trim()};
    sessionStorage.setItem('rw-api',next.api);
    sessionStorage.setItem('rw-review',next.inspector);
    setKeys(next); setRows([]); setSchedule(null); setFleet([]); setDetail(null); setError('');
    setConnection(false);
  }
  const blocks = schedule?.blocks ?? [];
  const trainsHeld = schedule?.trains.filter(t=>t.held).length ?? 0;
  const visible = rows.filter(r=>filter==='All' || (filter==='Active' ? active(r) : r.status===filter));
  const counts = [
    ['Open reports',rows.filter(active).length],['Critical reports',rows.filter(r=>r.priority==='Critical'&&active(r)).length],
    ['Escalated',rows.filter(r=>r.status==='ESCALATED').length],['Online cars',fleet.filter(d=>d.online).length]
  ];
  return <div className="shell">
    <header><div className="brand"><span className="logo" aria-hidden="true">╫</span><div>RailWatch<small>Inspection operations</small></div></div>
      <nav aria-label="Main navigation">{pages.map(tab=><button key={tab} aria-current={page===tab?'page':undefined}
        onClick={()=>navigate(tab)}>{tab}</button>)}</nav>
      <div className="tools"><button onClick={()=>setConnection(!connection)}>Connection</button><button
        onClick={()=>setTheme(theme==='dark'?'light':'dark')}>{theme==='dark'?'Light':'Dark'} mode</button></div>
    </header>
    <main>
      <div className="eyebrow"><span>SIMULATION</span><span>{schedule ? `${stamp(schedule.now)} IST` : 'Awaiting connection'}</span></div>
      {connection && <section className="panel connection"><h2>Connect to RailWatch</h2><form onSubmit={configure}>
        <label>API key<input type="password" name="api" defaultValue={keys.api}/></label>
        <label>Inspector key<input type="password" name="inspector" defaultValue={keys.inspector}/></label>
        <button className="primary">Connect</button>
      </form></section>}
      {error && <div className="banner" role="alert">Connection error · {error}</div>}
      {critical && <div className="banner" role="alert">{critical} <button onClick={()=>setCritical('')}>Clear alert</button></div>}
      {fleet.filter(d => !d.online).map(d => <div key={d.id+'-lost'} className="banner" role="alert"><strong>Heartbeat lost</strong> · {d.id} · last pulse {d.age}s ago. Sensor coverage for this car is unknown, so hazards may be going unreported. Open line blocks stay in place.</div>)}
      {fleet.filter(d => d.online && !d.controller).map(d => <div key={d.id+'-ctrl'} className="banner" role="alert"><strong>Sensor controller heartbeat missing</strong> · {d.id} · the phone is online but the Arduino is not reporting, so IR events will not arrive.</div>)}
      {blocks.length > 0 && <div className="banner"><strong>Simulated line block</strong> · {blocks.join(', ')} · {trainsHeld} trains held in the next 24 hours</div>}
      {page==='Command' && <>
        <h1>Command overview</h1>
        <div className="stats">{counts.map(([label,value])=><section className="panel stat" key={label}><span>{label}</span><strong>{schedule ? value : '—'}</strong></section>)}</div>
        <section className="panel"><div className="section-head"><h2>Defect queue</h2>
          <select aria-label="Filter defect queue" value={filter} onChange={e=>setFilter(e.target.value)}>
            {['Active','All','SCHEDULED','ESCALATED','CLOSED','DISMISSED'].map(value=><option key={value}>{value}</option>)}
          </select></div><Queue rows={visible} select={select}/></section>
        {keys.inspector && <section className="panel"><h2>Simulation clock</h2>
          <form className="inline" onSubmit={e=>{e.preventDefault(); changeClock(Date.parse(clock+':00+05:30')/1000);}}>
            <label>Demo date and time (IST)<input type="datetime-local" required value={clock} onChange={e=>setClock(e.target.value)}/></label>
            <button className="primary">Set clock</button><button type="button" onClick={()=>changeClock(null)}>Use real time</button>
          </form>{clockError && <p role="alert">{clockError}</p>}</section>}
      </>}
      {page==='Detail' && <Detail key={selected} row={detail} api={api} inspector={keys.inspector} refresh={refresh} back={()=>navigate('Command')}/>}
      {page==='Schedule' && <><h1>Repair schedule</h1>{schedule ? <Timeline schedule={schedule} select={select}/> : <p>Connect to load the simulation timetable.</p>}</>}
      {page==='Fleet health' && <><h1>Fleet health</h1><section className="panel">{fleet.length ? <div className="table"><table>
        <thead><tr>{['Car','Heartbeat','Controller','Camera','Queue','Oldest upload'].map(title=><th key={title}>{title}</th>)}</tr></thead>
        <tbody>{fleet.map(d=><tr key={d.id}><td>{d.id}</td><td><Badge>{d.online?'Online':'Heartbeat missing'}</Badge><small>{d.age}s since last pulse</small></td>
          <td>{d.online ? (d.controller?'Online':'Heartbeat missing') : 'Unknown'}</td>
          <td>{!d.online || d.camera==null?'Unknown':d.camera?'Ready':'Unavailable'}</td>
          <td>{d.queue_count}</td><td>{d.queue_age}s</td></tr>)}</tbody>
      </table></div> : <p className="empty">No registered car heartbeats.</p>}</section></>}
      {page==='Photo check' && <PhotoCheck api={api}/>}
      {page==='Export' && <><h1>Export reports</h1><section className="panel">
        <p>{rows.length} reports available. Export includes report IDs, locations, priorities, dispositions and repair timestamps (Unix seconds).</p>
        <button className="primary" disabled={!rows.length} onClick={()=>csv(rows)}>Download CSV</button></section></>}
    </main>
  </div>;
}
createRoot(document.getElementById('root')).render(<App/>);
