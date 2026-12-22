import React, { useCallback, useEffect, useMemo, useState } from 'react';

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

function money(value) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 3 }).format(value || 0);
}

export default function App() {
  const [session, setSession] = useState(null);
  const [selected, setSelected] = useState(null);
  const [seconds, setSeconds] = useState(60);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const loadSelection = useCallback(async () => {
    setBusy(true); setError(''); setSelected(null);
    try {
      const response = await fetch(`${API}/api/gpu/selections`, { method: 'POST' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not load GPU offers.');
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
      const url = offerId
        ? `${API}/api/gpu/selections/${session.selection_id}/choose?offer_id=${offerId}`
        : `${API}/api/gpu/selections/${session.selection_id}`;
      const response = await fetch(url, { method: offerId ? 'POST' : 'GET' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Could not resolve GPU selection.');
      setSelected(data);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }, [session, selected, busy]);

  useEffect(() => { loadSelection(); }, [loadSelection]);

  useEffect(() => {
    if (!session || selected) return;
    const timer = window.setInterval(() => {
      const remaining = Math.max(0, Math.ceil((Date.parse(session.expires_at) - Date.now()) / 1000));
      setSeconds(remaining);
      if (remaining === 0) resolve(null);
    }, 250);
    return () => window.clearInterval(timer);
  }, [session, selected, resolve]);

  const recommended = useMemo(() => session?.offers?.find(x => x.offer_id === session.recommended_offer_id), [session]);
  const chosen = selected?.offers?.find(x => x.offer_id === selected.selected_offer_id);
  const fmtTime = `00:${String(seconds).padStart(2, '0')}`;

  return <main className="shell">
    <header className="topbar"><div className="brand"><span className="brand-mark">V</span><div><strong>VidStudio</strong><small>GPU CONTROL CENTER</small></div></div><span className="live"><i /> LIVE OFFERS</span></header>
    <section className="intro"><p className="eyebrow">COMPUTE RESOURCES</p><h1>Choose your GPU.</h1><p className="sub">Pick an available Vast.ai instance. If the timer expires, VidStudio selects its recommended offer automatically.</p></section>
    {error && <div className="error">{error}</div>}
    {selected && chosen ? <section className="selected-panel"><span className="success-pill">GPU SELECTED</span><h2>{chosen.gpu_name}</h2><p>Offer #{chosen.offer_id} · {selected.status === 'auto_selected' ? 'Automatically selected after timeout' : 'Selected manually'}</p><div className="stats"><b>{chosen.gpu_vram_gb} GB<small>VRAM</small></b><b>{money(chosen.dph_total)}<small>PER HOUR</small></b></div><button onClick={loadSelection}>Choose another GPU</button></section> : <>
      <section className="selection-bar"><div><span className="eyebrow">TIME LEFT TO SELECT</span><strong className={seconds <= 10 ? 'urgent' : ''}>{fmtTime}</strong></div><div className="recommendation"><span className="star">✦</span><div><b>System recommendation</b><small>{recommended ? `${recommended.gpu_name} · ${money(recommended.dph_total)}/hr` : 'Finding best eligible offer…'}</small></div></div></section>
      <div className="section-heading"><div><h2>Available instances</h2><p>{session?.offers?.length || 0} eligible offers · Sorted by system suitability and price</p></div><button className="refresh" onClick={loadSelection} disabled={busy}>↻ Refresh</button></div>
      <section className="gpu-grid">{(session?.offers || []).map(offer => <article className={offer.offer_id === session.recommended_offer_id ? 'gpu-card recommended' : 'gpu-card'} key={offer.offer_id}>
        {offer.offer_id === session.recommended_offer_id && <span className="recommend-tag">✦ RECOMMENDED</span>}
        <div className="gpu-title"><div className="gpu-icon">▥</div><div><h3>{offer.gpu_name}</h3><small>Vast.ai offer #{offer.offer_id}</small></div></div>
        <div className="metrics"><div><b>{offer.gpu_vram_gb} GB</b><small>GPU VRAM</small></div><div><b>{offer.system_ram_gb} GB</b><small>SYSTEM RAM</small></div><div><b>{offer.disk_gb} GB</b><small>DISK</small></div></div>
        <div className="card-bottom"><div><strong>{money(offer.dph_total)}<small>/hr</small></strong><small>Estimated rental rate</small></div><button disabled={busy || seconds <= 0} onClick={() => resolve(offer.offer_id)}>Select GPU</button></div>
      </article>)}</section>
      {!session && !busy && <button onClick={loadSelection}>Load GPU offers</button>}
      {busy && <p className="hint">Loading or confirming your selection…</p>}
    </>}
    <footer>VidStudio · Daily warm session · 5-minute idle shutdown · Monthly budget controlled by backend</footer>
  </main>;
}
