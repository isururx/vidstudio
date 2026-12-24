import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';

const API = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const TERMINAL = new Set(['completed', 'failed', 'failed_retryable', 'provision_failed', 'recovery_blocked', 'manually_stopped']);

function money(value) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 3 }).format(Number(value) || 0);
}
async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status}).`);
  return data;
}
function safeId(prefix) {
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

export default function App() {
  const [session, setSession] = useState(null);
  const [selected, setSelected] = useState(null);
  const [seconds, setSeconds] = useState(60);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pageId, setPageId] = useState('vidstudio');
  const [workflowText, setWorkflowText] = useState('');
  const [batch, setBatch] = useState(null);
  const [provisioning, setProvisioning] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [mediaUrls, setMediaUrls] = useState({});
  const polling = useRef(false);

  const loadSelection = useCallback(async () => {
    setBusy(true); setError(''); setSelected(null); setBatch(null); setProvisioning(null);
    try {
      const data = await api('/api/gpu/selections', { method: 'POST' });
      setSession(data);
      setSeconds(Math.max(0, Math.ceil((Date.parse(data.expires_at) - Date.now()) / 1000)));
      if (data.status !== 'pending') setSelected(data);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }, []);

  const resolve = useCallback(async (offerId) => {
    if (!session || selected || busy) return;
    setBusy(true); setError('');
    try {
      const path = offerId
        ? `/api/gpu/selections/${encodeURIComponent(session.selection_id)}/choose?offer_id=${encodeURIComponent(offerId)}`
        : `/api/gpu/selections/${encodeURIComponent(session.selection_id)}`;
      const data = await api(path, { method: offerId ? 'POST' : 'GET' });
      setSelected(data);
      const started = await api(`/api/gpu/instances/provision?selection_id=${encodeURIComponent(data.selection_id)}`, { method: 'POST' });
      setProvisioning(started);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }, [session, selected, busy]);

  useEffect(() => { loadSelection(); }, [loadSelection]);

  useEffect(() => {
    if (!session || selected) return undefined;
    const timer = window.setInterval(() => {
      const remaining = Math.max(0, Math.ceil((Date.parse(session.expires_at) - Date.now()) / 1000));
      setSeconds(remaining);
      if (remaining === 0) resolve(null);
    }, 250);
    return () => window.clearInterval(timer);
  }, [session, selected, resolve]);


  useEffect(() => {
    if (!provisioning?.session_id || ['ready', 'failed'].includes(provisioning.status)) return undefined;
    let active = true;
    const poll = async () => {
      try {
        const data = await api(`/api/gpu/instances/provision/${encodeURIComponent(provisioning.session_id)}`);
        if (active) setProvisioning(data);
      } catch (err) { if (active) setError(`Provisioning status check failed: ${err.message}`); }
    };
    poll();
    const timer = window.setInterval(poll, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [provisioning?.session_id, provisioning?.status]);

  const recommended = useMemo(
    () => session?.offers?.find(x => x.offer_id === session.recommended_offer_id),
    [session],
  );
  const chosen = selected?.offers?.find(x => x.offer_id === selected.selected_offer_id);

  const submitVideo = async (event) => {
    event.preventDefault();
    if (!chosen || submitting || batch) return;
    setError('');
    let workflow;
    try {
      workflow = JSON.parse(workflowText);
      if (!workflow || Array.isArray(workflow) || typeof workflow !== 'object' || !Object.keys(workflow).length) {
        throw new Error('Workflow must be a non-empty ComfyUI API-format JSON object.');
      }
    } catch (err) {
      setError(err instanceof SyntaxError ? 'Workflow JSON is invalid. Check commas, quotes and braces.' : err.message);
      return;
    }
    if (!/^[A-Za-z0-9_-]{1,100}$/.test(pageId.trim())) {
      setError('Page / project ID may contain only letters, numbers, underscores and hyphens.');
      return;
    }
    setSubmitting(true);
    const batchId = safeId('batch');
    const jobId = safeId('video');
    try {
      const result = await api('/api/jobs/batches', {
        method: 'POST',
        body: JSON.stringify({
          batch_id: batchId,
          offer_id: chosen.offer_id,
          jobs: [{ job_id: jobId, page_id: pageId.trim(), payload: { workflow } }],
        }),
      });
      setBatch({ batch_id: result.batch_id, task_id: result.task_id, status: result.status, jobs: [] });
    } catch (err) { setError(err.message); }
    finally { setSubmitting(false); }
  };

  useEffect(() => {
    if (!batch?.batch_id || TERMINAL.has(batch.status)) return undefined;
    let active = true;
    const poll = async () => {
      if (polling.current) return;
      polling.current = true;
      try {
        const data = await api(`/api/jobs/batches/${encodeURIComponent(batch.batch_id)}`);
        if (active) setBatch(data);
      } catch (err) {
        if (active) setError(`Status check failed: ${err.message}`);
      } finally { polling.current = false; }
    };
    poll();
    const timer = window.setInterval(poll, 3000);
    return () => { active = false; window.clearInterval(timer); };
  }, [batch?.batch_id, batch?.status]);

  const allOutputs = (batch?.jobs || []).flatMap(job =>
    (job.outputs || []).map(output => ({ ...output, job_id: job.job_id })),
  );

  useEffect(() => {
    let active = true;
    const outputs = allOutputs.filter(output => output.key && !Object.prototype.hasOwnProperty.call(mediaUrls, output.key));
    if (!outputs.length) return undefined;
    (async () => {
      const entries = await Promise.all(outputs.map(async output => {
        try {
          const result = await api(`/api/media/presign?key=${encodeURIComponent(output.key)}`);
          return [output.key, result.url];
        } catch { return [output.key, null]; }
      }));
      if (active) setMediaUrls(current => ({ ...current, ...Object.fromEntries(entries) }));
    })();
    return () => { active = false; };
  }, [allOutputs, mediaUrls]);

  return <main className="shell">
    <header className="topbar">
      <div className="brand"><span className="brand-mark">V</span><div><strong>VidStudio</strong><small>AI VIDEO STUDIO</small></div></div>
      <span className="live"><i /> GPU CONTROL · NO APP-SIDE RENTAL CAPS</span>
    </header>

    <section className="intro">
      <p className="eyebrow">YOUR PRODUCTION WORKSPACE</p>
      <h1>Make something<br />worth watching.</h1>
      <p className="sub">Choose a GPU, submit an LTX workflow, and follow generation through verified Cloudflare R2 storage.</p>
    </section>

    {error && <div className="error" role="alert">{error}<button className="error-close" onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}

    {!chosen ? <>
      <section className="selection-bar">
        <div><span className="eyebrow">TIME LEFT TO SELECT</span><strong className={seconds <= 10 ? 'urgent' : ''}>00:{String(seconds).padStart(2, '0')}</strong></div>
        <div className="recommendation"><span className="star">✦</span><div><b>System recommendation</b><small>{recommended ? `${recommended.gpu_name} · ${money(recommended.dph_total)}/hr` : 'Finding eligible offers…'}</small></div></div>
      </section>
      <div className="section-heading"><div><h2>Choose compute</h2><p>All available GPU offers · Select any machine to rent</p></div><button className="refresh" onClick={loadSelection} disabled={busy}>↻ Refresh</button></div>
      {Object.entries(session?.offer_categories || {}).map(([category, offers]) => <section key={category}>
        <div className="section-heading"><div><h2>{category}</h2><p>{offers.length} available offers · No VidStudio hardware, price or network caps</p></div></div>
        <div className="gpu-grid">
          {offers.map(offer => <article className={offer.offer_id === session.recommended_offer_id ? 'gpu-card recommended' : 'gpu-card'} key={offer.offer_id}>
            {offer.offer_id === session.recommended_offer_id && <span className="recommend-tag">✦ RECOMMENDED</span>}
            <div className="gpu-title"><div className="gpu-icon">▥</div><div><h3>{offer.gpu_name}</h3><small>Vast.ai offer #{offer.offer_id}</small></div></div>
            <div className="metrics"><div><b>{offer.gpu_vram_gb} GB</b><small>GPU VRAM</small></div><div><b>{offer.system_ram_gb} GB</b><small>SYSTEM RAM</small></div><div><b>{offer.disk_gb} GB</b><small>DISK</small></div></div><div className="network-metrics"><span>↓ {offer.inet_down_mbps ?? '—'} Mbps</span><span>↑ {offer.inet_up_mbps ?? '—'} Mbps</span><small>Advertised network speed</small></div>
            <div className="card-bottom"><div><strong>{money(offer.dph_total)}<small>/hr</small></strong><small>Estimated rental rate</small></div><button disabled={busy || seconds <= 0} onClick={() => resolve(offer.offer_id)}>Use this GPU</button></div>
          </article>)}
        </div>
      </section>)}
      {busy && <p className="hint">Loading offers or confirming your selection…</p>}
    </> : <>
      {provisioning?.status !== 'ready' ? <section className="job-panel provisioning-panel">
        <div className="job-head"><div><p className="eyebrow">GPU INSTANCE CREATION</p><h2>{provisioning?.status === 'failed' ? 'Provisioning failed' : 'Preparing your GPU'}</h2><p className="job-id">Session {provisioning?.session_id || 'starting…'}</p></div><span className="status-pill">{provisioning?.status || 'starting'}</span></div>
        <div className="progress-track"><span className={provisioning?.status === 'failed' ? 'progress-failed' : 'progress-active'} style={{width: `${provisioning?.progress || 4}%`}} /></div>
        <h3>{String(provisioning?.stage || 'queueing').replaceAll('_',' ')}</h3>
        <p className="field-help">Vast.ai provisions the selected machine. VidStudio does not apply a monthly rental budget, hourly price cap, VRAM/RAM/disk minimum or network-speed requirement.</p>
        <div className="job-line"><span>Vast.ai instance</span><b>{provisioning?.instance_id || 'Waiting for allocation'}</b></div>
        <div className="job-line"><span>Offer download</span><b>{provisioning?.details?.offer_download_mbps ?? 'Checking'} Mbps</b></div>
        <div className="job-line"><span>Offer upload</span><b>{provisioning?.details?.offer_upload_mbps ?? 'Checking'} Mbps</b></div>
        <div className="job-line"><span>ComfyUI / LTX-2.5</span><b>{provisioning?.details?.comfyui || (provisioning?.stage === 'checking_ltx_models' ? 'Checking model files' : 'Not verified')}</b></div>
        {provisioning?.error && <p className="field-help" role="alert">{provisioning.error}</p>}
        {provisioning?.status === 'failed' && <button className="new-job" onClick={loadSelection}>Choose another GPU</button>}
      </section> : <>
      <section className="chosen-strip">
        <div><span className="success-pill">GPU READY FOR SELECTION</span><h2>{chosen.gpu_name}</h2><p>{chosen.gpu_vram_gb} GB VRAM · {chosen.system_ram_gb} GB RAM · {money(chosen.dph_total)}/hour</p></div>
        <button className="refresh" disabled={!!batch || submitting} onClick={loadSelection}>Change GPU</button>
      </section>

      {!batch ? <form className="generator" onSubmit={submitVideo}>
        <div className="section-heading"><div><p className="eyebrow">CREATE</p><h2>Generate a video</h2><p>Submit one ComfyUI / LTX workflow as a production job.</p></div><span className="step-pill">STEP 2 / 2</span></div>
        <label className="field-label" htmlFor="page-id">Project / page ID</label>
        <input id="page-id" value={pageId} onChange={e => setPageId(e.target.value)} maxLength={100} required pattern="[A-Za-z0-9_-]+" />
        <label className="field-label" htmlFor="workflow">ComfyUI API workflow JSON</label>
        <textarea id="workflow" value={workflowText} onChange={e => setWorkflowText(e.target.value)} placeholder={'Paste the API-format workflow exported from ComfyUI…\n\n{\n  "1": { "class_type": "…" , "inputs": { … } }\n}'} rows={14} spellCheck="false" required />
        <p className="field-help">Use ComfyUI's API-format workflow export (not the regular UI workflow). The workflow must already contain the LTX-2.5 nodes and model settings. VidStudio submits it unchanged.</p>
        <div className="submit-row"><div><b>GPU instance is already running.</b><small>One job · Verified upload to Cloudflare R2 · Daily warm GPU reuse</small></div><button type="submit" disabled={submitting || !workflowText.trim()}>{submitting ? 'Submitting…' : 'Generate video →'}</button></div>
      </form> : <section className="job-panel">
        <div className="job-head"><div><p className="eyebrow">PRODUCTION JOB</p><h2>Generation progress</h2><p className="job-id">{batch.batch_id}</p></div><span className={`status-pill status-${String(batch.status).toLowerCase()}`}>{String(batch.status).replaceAll('_', ' ')}</span></div>
        <div className="progress-track"><span className={TERMINAL.has(batch.status) ? (batch.status === 'completed' ? 'progress-done' : 'progress-failed') : 'progress-active'} /></div>
        <p className="field-help">VidStudio keeps checking the worker. The GPU is retained until generated files are verified in R2; idle shutdown happens after the configured grace period.</p>
        {(batch.jobs || []).map(job => <div className="job-line" key={job.job_id}><span>{job.job_id}</span><b>{String(job.status).replaceAll('_', ' ')}</b>{job.error && <small>{job.error}</small>}</div>)}
        {allOutputs.length > 0 && <div className="outputs"><h3>Your generated videos</h3>{allOutputs.map((output, i) => <div className="output-item" key={output.key || i}><div><b>{output.key || 'Stored output'}</b><small>{output.size_bytes ? `${(output.size_bytes / 1024 / 1024).toFixed(1)} MB` : ''} · SHA-256 verified</small>{mediaUrls[output.key] && <div className="video-preview"><video controls preload="metadata" src={mediaUrls[output.key]} /><a className="download-link" href={mediaUrls[output.key]} download>↓ Download video</a></div>}{output.key && !mediaUrls[output.key] && <small>Preparing secure video link…</small>}</div><button type="button" className="refresh" onClick={() => navigator.clipboard?.writeText(output.key || '')}>Copy key</button></div>)}</div>}
        {TERMINAL.has(batch.status) && <button className="new-job" onClick={() => { setBatch(null); setWorkflowText(''); }}>Create another video</button>}
      </section>}
      </>}
    </>}

    <footer>VidStudio · LTX-2.5 via ComfyUI · Vast.ai compute · Cloudflare R2 output storage</footer>
  </main>;
}
