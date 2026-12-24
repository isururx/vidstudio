import React, { useCallback, useEffect, useMemo, useState } from 'react';

const API = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

function money(value) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', maximumFractionDigits: 3,
  }).format(Number(value) || 0);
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

export default function App() {
  const [selection, setSelection] = useState(null);
  const [seconds, setSeconds] = useState(60);
  const [provisioning, setProvisioning] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const loadOffers = useCallback(async () => {
    setBusy(true);
    setError('');
    setSelection(null);
    setProvisioning(null);
    try {
      const result = await api('/api/gpu/selections', { method: 'POST' });
      setSelection(result);
      setSeconds(Math.max(0, Math.ceil((Date.parse(result.expires_at) - Date.now()) / 1000)));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }, []);

  const startProvisioning = useCallback(async (offerId = null) => {
    if (!selection || busy || provisioning) return;
    setBusy(true);
    setError('');
    try {
      const chosen = offerId
        ? await api(`/api/gpu/selections/${encodeURIComponent(selection.selection_id)}/choose?offer_id=${encodeURIComponent(offerId)}`, { method: 'POST' })
        : await api(`/api/gpu/selections/${encodeURIComponent(selection.selection_id)}`);
      if (!chosen.selected_offer_id) throw new Error('No GPU offer was selected.');
      const started = await api(`/api/gpu/instances/provision?selection_id=${encodeURIComponent(chosen.selection_id)}`, { method: 'POST' });
      setProvisioning(started);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }, [selection, busy, provisioning]);

  useEffect(() => { loadOffers(); }, [loadOffers]);

  useEffect(() => {
    if (!selection || provisioning || selection.status !== 'pending') return undefined;
    const timer = window.setInterval(() => {
      const remaining = Math.max(0, Math.ceil((Date.parse(selection.expires_at) - Date.now()) / 1000));
      setSeconds(remaining);
      if (remaining === 0) startProvisioning();
    }, 250);
    return () => window.clearInterval(timer);
  }, [selection, provisioning, startProvisioning]);

  useEffect(() => {
    if (!provisioning?.session_id || ['ready', 'failed'].includes(provisioning.status)) return undefined;
    let active = true;
    const poll = async () => {
      try {
        const result = await api(`/api/gpu/instances/provision/${encodeURIComponent(provisioning.session_id)}`);
        if (active) setProvisioning(result);
      } catch (err) {
        if (active) setError(`Provisioning status check failed: ${err.message}`);
      }
    };
    poll();
    const timer = window.setInterval(poll, 2500);
    return () => { active = false; window.clearInterval(timer); };
  }, [provisioning?.session_id, provisioning?.status]);

  const recommended = useMemo(
    () => selection?.offers?.find(item => item.offer_id === selection.recommended_offer_id),
    [selection],
  );

  const offers = selection?.offer_categories
    ? Object.values(selection.offer_categories).flat()
    : selection?.offers || [];

  return <main className="shell">
    <header className="topbar">
      <div className="brand"><span className="brand-mark">V</span><div><strong>VidStudio</strong><small>GPU SETUP</small></div></div>
      <span className="live"><i /> VAST.AI · LTX-2.5</span>
    </header>

    <section className="intro">
      <p className="eyebrow">COMPUTE SETUP</p>
      <h1>Prepare your<br />AI video engine.</h1>
      <p className="sub">Find a compatible GPU, choose your machine, then VidStudio rents it and installs ComfyUI with the required LTX-2.5 models.</p>
    </section>

    {error && <div className="error" role="alert">{error}<button className="error-close" onClick={() => setError('')} aria-label="Dismiss error">×</button></div>}

    {!provisioning && <>
      <section className="selection-bar">
        <div><span className="eyebrow">SELECTION TIME</span><strong className={seconds <= 10 ? 'urgent' : ''}>00:{String(seconds).padStart(2, '0')}</strong></div>
        <div className="recommendation"><span className="star">✦</span><div><b>Recommended GPU</b><small>{recommended ? `${recommended.gpu_name} · ${money(recommended.dph_total)}/hr` : 'Finding compatible offers…'}</small></div></div>
      </section>
      <div className="section-heading">
        <div><h2>Compatible GPU offers</h2><p>32 GB+ VRAM · 32 GB+ RAM · 150 GB+ disk · CUDA 12+ · 98%+ reliability</p></div>
        <button className="refresh" onClick={loadOffers} disabled={busy}>↻ Search again</button>
      </div>
      {busy && <p className="hint">Searching Vast.ai for compatible GPUs…</p>}
      {!busy && selection && offers.length === 0 && <p className="hint">No compatible offers were returned. Search again later.</p>}
      <div className="gpu-grid">
        {offers.map(offer => <article className={offer.offer_id === selection?.recommended_offer_id ? 'gpu-card recommended' : 'gpu-card'} key={offer.offer_id}>
          {offer.offer_id === selection?.recommended_offer_id && <span className="recommend-tag">✦ RECOMMENDED</span>}
          <div className="gpu-title"><div className="gpu-icon">▥</div><div><h3>{offer.gpu_name}</h3><small>Vast.ai offer #{offer.offer_id}</small></div></div>
          <div className="metrics">
            <div><b>{offer.gpu_vram_gb} GB</b><small>GPU VRAM</small></div>
            <div><b>{offer.system_ram_gb.toFixed(1)} GB</b><small>SYSTEM RAM</small></div>
            <div><b>{offer.disk_gb.toFixed(0)} GB</b><small>DISK</small></div>
          </div>
          <div className="network-metrics">
            <span>CUDA {offer.cuda_max_good ?? '—'}</span>
            <span>Reliability {offer.reliability == null ? '—' : `${(offer.reliability * 100).toFixed(1)}%`}</span>
          </div>
          <div className="card-bottom">
            <div><strong>{money(offer.dph_total)}<small>/hr</small></strong><small>Vast.ai rental price</small></div>
            <button disabled={busy || seconds <= 0} onClick={() => startProvisioning(offer.offer_id)}>Rent this GPU</button>
          </div>
        </article>)}
      </div>
    </>}

    {provisioning && <section className="job-panel provisioning-panel">
      <div className="job-head">
        <div><p className="eyebrow">GPU + MODEL INSTALLATION</p><h2>{provisioning.status === 'ready' ? 'Your AI engine is ready' : provisioning.status === 'failed' ? 'Setup failed' : 'Preparing your GPU'}</h2><p className="job-id">Session {provisioning.session_id}</p></div>
        <span className="status-pill">{provisioning.status}</span>
      </div>
      <div className="progress-track"><span className={provisioning.status === 'failed' ? 'progress-failed' : provisioning.status === 'ready' ? 'progress-done' : 'progress-active'} style={{ width: `${provisioning.progress || 0}%` }} /></div>
      <h3>{String(provisioning.stage || 'queued').replaceAll('_', ' ')}</h3>
      <p className="field-help">VidStudio is provisioning the selected Vast.ai machine, installing ComfyUI and its Python dependencies, downloading the LTX-2.5 models, then checking ComfyUI readiness.</p>
      <div className="job-line"><span>Vast.ai instance</span><b>{provisioning.instance_id || 'Waiting for allocation'}</b></div>
      <div className="job-line"><span>GPU status</span><b>{provisioning.details?.provider_status || 'Provisioning'}</b></div>
      <div className="job-line"><span>ComfyUI</span><b>{provisioning.details?.comfyui || 'Not verified yet'}</b></div>
      <div className="job-line"><span>LTX-2.5 models</span><b>{provisioning.details?.ltx_models || `${provisioning.details?.models_completed || 0}/3 downloaded`}</b></div>
      {provisioning.error && <p className="field-help" role="alert">{provisioning.error}</p>}
      {provisioning.status === 'ready' && <button className="new-job" onClick={loadOffers}>Choose another GPU</button>}
      {provisioning.status === 'failed' && <button className="new-job" onClick={loadOffers}>Search compatible GPUs again</button>}
    </section>}

    <footer>VidStudio · Vast.ai GPU · ComfyUI · LTX-2.5</footer>
  </main>;
}
