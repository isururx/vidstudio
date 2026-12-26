import { useState } from "react";
import { Activity, Clapperboard, Film, FolderOpen, Gauge, Layers3, Link2, Plus, Settings2, Sparkles, Wifi, X } from "lucide-react";

type Section = "generate" | "queue" | "library" | "settings";

export default function App() {
  const [section, setSection] = useState<Section>("generate");
  const [instanceId, setInstanceId] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [outputFolder, setOutputFolder] = useState("");
  const [prompt, setPrompt] = useState("");
  const [notice, setNotice] = useState("Connect a running Vast.ai instance to get started.");

  const nav = [
    { id: "generate" as const, label: "Create video", icon: Sparkles },
    { id: "queue" as const, label: "Generation queue", icon: Layers3 },
    { id: "library" as const, label: "Video library", icon: Film },
    { id: "settings" as const, label: "Settings", icon: Settings2 }
  ];

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><Clapperboard size={19}/></div><span>VidStudio</span><small>DESKTOP</small></div>
      <div className="nav-label">WORKSPACE</div>
      <nav>{nav.map(item => <button key={item.id} className={section === item.id ? "nav-item active" : "nav-item"} onClick={() => setSection(item.id)}><item.icon size={17}/>{item.label}</button>)}</nav>
      <div className="sidebar-bottom">
        <div className="gpu-card"><div className="gpu-card-head"><span className="status-dot muted"/><span>GPU CONNECTION</span></div><strong>Not connected</strong><p>Connect your Vast.ai instance to begin.</p></div>
        <div className="version">VIDSTUDIO · V0.1.0</div>
      </div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div><span className="eyebrow">PERSONAL VIDEO WORKSPACE</span><h1>{section === "generate" ? "Create a video" : section === "queue" ? "Generation queue" : section === "library" ? "Video library" : "Settings"}</h1></div><div className="topbar-right"><span className="connection-pill"><span className="status-dot muted"/> GPU offline</span><div className="avatar">V</div></div></header>
      <div className="content">
        {section === "generate" && <div className="workspace-grid">
          <section className="panel generator-panel">
            <div className="panel-heading"><div><span className="eyebrow">LTX-2.5 WORKFLOW</span><h2>Generation request</h2></div><span className="soft-tag">ComfyUI</span></div>
            <label className="field-label" htmlFor="prompt">Describe your video</label>
            <textarea id="prompt" value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="A cinematic wide shot of a misty mountain landscape at sunrise, soft golden light breaking through the clouds..." rows={7}/>
            <div className="field-row"><div><label className="field-label">Resolution</label><div className="select-like">1280 × 720 <span>720p</span></div></div><div><label className="field-label">Duration</label><div className="select-like">10 seconds <span>Default</span></div></div><div><label className="field-label">Workflow</label><div className="select-like">LTX-2.5 <span>API JSON</span></div></div></div>
            <div className="panel-footer"><span className="helper-text"><Activity size={14}/> Requests are processed sequentially</span><button className="primary-button" disabled={!prompt.trim()} onClick={() => setNotice("Generation submission will be enabled after the GPU connection and workflow adapter are implemented.")}><Plus size={16}/> Add to queue</button></div>
          </section>
          <section className="panel connection-panel">
            <div className="panel-heading"><div><span className="eyebrow">GPU PROVIDER</span><h2>Connect instance</h2></div><span className="status-chip"><span className="status-dot muted"/> Offline</span></div>
            <p className="panel-description">Enter the ID of your manually provisioned Vast.ai instance. VidStudio will discover its ComfyUI endpoint.</p>
            <label className="field-label" htmlFor="instance">Vast.ai instance ID</label><input id="instance" value={instanceId} onChange={e => setInstanceId(e.target.value)} placeholder="e.g. 12345678"/>
            <label className="field-label" htmlFor="api-key">Vast.ai API key</label><input id="api-key" type="password" value={apiKey} onChange={e => setApiKey(e.target.value)} placeholder="Enter API key"/>
            <button className="secondary-button full" disabled={!instanceId.trim() || !apiKey.trim()} onClick={() => setNotice("Connection testing will be available in milestone M1. Your key is not sent or stored by this prototype.")}><Link2 size={15}/> Test connection</button>
            <div className="info-note"><Wifi size={16}/><span>ComfyUI must be running and container port <b>8188</b> must be exposed on the instance.</span></div>
          </section>
          <section className="panel output-panel">
            <div className="panel-heading"><div><span className="eyebrow">LOCAL FILES</span><h2>Output location</h2></div><FolderOpen size={19} className="muted-icon"/></div>
            <p className="panel-description">Completed videos will be downloaded directly to this folder.</p>
            <div className="folder-field"><span>{outputFolder || "Choose a folder on this PC"}</span><button onClick={() => setNotice("Native folder selection will be connected in the Tauri integration milestone.")}>Browse</button></div>
          </section>
        </div>}
        {section === "queue" && <section className="panel empty-panel"><div className="empty-icon"><Layers3 size={24}/></div><h2>Your queue is clear</h2><p>New generation requests will appear here. Jobs will run one at a time.</p><button className="secondary-button" onClick={() => setSection("generate")}>Create a video</button></section>}
        {section === "library" && <section className="panel empty-panel"><div className="empty-icon"><Film size={24}/></div><h2>No videos yet</h2><p>Completed videos will be downloaded to your selected folder and appear here.</p></section>}
        {section === "settings" && <section className="panel settings-panel"><div className="panel-heading"><div><span className="eyebrow">PREFERENCES</span><h2>Storage settings</h2></div></div><label className="field-label">Default output folder</label><div className="folder-field"><span>{outputFolder || "Not selected"}</span><button onClick={() => setNotice("Native folder selection will be connected in the Tauri integration milestone.")}>Browse</button></div><p className="panel-description">Your output location is local to this Windows computer.</p></section>}
        <div className="notice"><Gauge size={15}/>{notice}<button aria-label="Dismiss notice" onClick={() => setNotice("")}><X size={14}/></button></div>
      </div>
    </main>
  </div>;
}