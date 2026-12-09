'use client';
import { useEffect, useState } from 'react';
import { adminRequest } from '../../src/lib/adminClient';
import { useWorkspace } from '@/components/admin/AdminWorkspace';
import { PageHeading, Badge, Notice, Empty } from '@/components/admin/UI';

// Preview fixtures only. They describe known local Qwen settings and deliberately
// do not invent an Azure deployment name or infer Azure approval.
const MOCK = {
  provider: 'litellm', model: 'qwen3.8:27b', timeout_seconds: 60, version: 0,
  catalog: { providers: [
    { id: 'litellm', label: 'Qwen · internal LiteLLM', models: ['qwen3.8:27b'], enabled: true, selectable: true, status: 'available', reason: 'Known internal Qwen runtime; preview data only.' },
    { id: 'azure_openai', label: 'Azure OpenAI', models: [], enabled: false, selectable: true, status: 'not_configured', reason: 'No Azure deployment catalog or approval status is loaded in UI preview.' },
  ], external_openai: { enabled: false, status: 'not_configured', reason: 'Azure readiness is not queried in UI preview.' } },
};
const statusLabel = { available: 'Available', not_configured: 'Not Configured', restricted: 'Restricted' };

export default function AIConfigurationPage() {
  const { preview } = useWorkspace();
  const [catalog, setCatalog] = useState(null);
  const [config, setConfig] = useState(null);
  const [history, setHistory] = useState([]);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);

  async function load() {
    if (preview) {
      setCatalog(MOCK.catalog);
      setConfig({ provider: MOCK.provider, model: MOCK.model, timeout_seconds: MOCK.timeout_seconds, version: MOCK.version });
      setHistory([]);
      return;
    }
    const [providers, settings, events] = await Promise.all([
      adminRequest('/api/admin/ai/providers'),
      adminRequest('/api/admin/ai/configuration'),
      adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0'),
    ]);
    setCatalog(providers);
    setConfig(settings);
    setHistory(events.items || []);
  }

  useEffect(() => {
    let alive = true;
    fetch('/api/auth/ui-preview', { cache: 'no-store' }).then((response) => {
      if (!response.ok) throw new Error('Preview status unavailable');
      return response.json();
    }).then(({ enabled }) => {
      if (!alive) return;
      if (enabled) {
        setCatalog(MOCK.catalog);
        setConfig({ provider: MOCK.provider, model: MOCK.model, timeout_seconds: MOCK.timeout_seconds, version: MOCK.version });
        setHistory([]);
        setReady(true);
      } else {
        load().then(() => { if (alive) setReady(true); }).catch((error) => {
          if (alive) { setMessage(error.message); setReady(true); }
        });
      }
    }).catch((error) => { if (alive) { setMessage(error.message); setReady(true); } });
    return () => { alive = false; };
  }, []);

  async function action(testConnection) {
    if (preview) {
      setMessage(testConnection ? 'Preview only: no provider was contacted.' : 'Preview only: configuration was not saved.');
      return;
    }
    setBusy(true);
    setMessage('');
    try {
      const payload = { provider: config.provider, model: config.model, timeout_seconds: Number(config.timeout_seconds) };
      if (testConnection) {
        const result = await adminRequest('/api/admin/ai/test-connection', { method: 'POST', body: JSON.stringify(payload) });
        setMessage(result.message);
        const events = await adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0');
        setHistory(events.items || []);
        return; // Keep the unsaved selection in the form after a successful probe.
      }
      await adminRequest('/api/admin/ai/configuration', {
        method: 'PUT', body: JSON.stringify({ ...payload, expected_version: config.version }),
      });
      const [saved, events] = await Promise.all([
        adminRequest('/api/admin/ai/configuration'),
        adminRequest('/api/admin/ai/configuration/history?limit=20&offset=0'),
      ]);
      setConfig(saved);
      setHistory(events.items || []);
      setMessage('Configuration saved to runtime. Subsequent requests read the saved provider/model; no rebuild or automatic fallback.');
    } catch (error) {
      setMessage(`${error.message}${error.status === 409 ? ' Reload the saved configuration before retrying.' : ''}`);
    } finally {
      setBusy(false);
    }
  }

  if (!ready) return <><PageHeading title="AI Configuration" description="Select an approved classification provider and runtime model." /><div className="admin-card">Loading configuration…</div></>;
  const selectedProvider = catalog?.providers?.find((provider) => provider.id === config?.provider);
  const usable = Boolean(selectedProvider?.enabled && selectedProvider?.models?.includes(config?.model));
  const activeLabel = catalog?.providers?.find((provider) => provider.id === config?.provider)?.label || config?.provider || '—';

  return <>
    <PageHeading title="AI Configuration" description="Select an approved provider and model. Provider readiness and inference authorization are controlled by server policy."><Badge tone={preview ? 'warning' : 'success'}>{preview ? 'Preview data' : 'Backend configuration'}</Badge></PageHeading>
    {message && <Notice>{message}</Notice>}
    {config && catalog ? <>
      <div className="admin-grid ai-summary">
        <div className="stat-card"><span>Backend-selected provider</span><strong>{activeLabel}</strong><small>{preview ? 'Mock preview · not a live runtime value' : 'Read from the saved backend runtime configuration'}</small></div>
        <div className="stat-card"><span>Active model / deployment</span><strong className="model-value">{config.model || 'Not configured'}</strong><small>{preview ? 'Preview only' : `Configuration version ${config.version}`}</small></div>
        <div className="stat-card"><span>Inference readiness</span><strong>{statusLabel[selectedProvider?.status] || (usable ? 'Available' : 'Unavailable')}</strong><small>{selectedProvider?.reason || 'Provider status not supplied by backend.'}</small></div>
      </div>

      <div className="ai-layout">
        <section className="admin-card">
          <div className="section-heading"><div><h2>Runtime provider settings</h2><p>Endpoints and credentials remain server-managed.</p></div><Badge tone={selectedProvider?.enabled ? 'success' : 'warning'}>{statusLabel[selectedProvider?.status] || 'Unavailable'}</Badge></div>
          <form onSubmit={(event) => { event.preventDefault(); action(false); }}>
            <label>AI provider
              <select value={config.provider} disabled={busy} onChange={(event) => {
                const next = catalog.providers.find((provider) => provider.id === event.target.value);
                setConfig({ ...config, provider: next.id, model: next.models?.[0] || '' });
                setMessage('');
              }}>
                {catalog.providers.map((provider) => <option key={provider.id} value={provider.id}>
                  {provider.label} · {statusLabel[provider.status] || (provider.enabled ? 'Available' : 'Restricted')}
                </option>)}
              </select>
            </label>
            <label>Approved model / deployment
              <select value={config.model || ''} disabled={busy || !selectedProvider?.models?.length} onChange={(event) => setConfig({ ...config, model: event.target.value })}>
                {!selectedProvider?.models?.length && <option value="">No deployment in server allowlist</option>}
                {selectedProvider?.models?.map((model) => <option key={model} value={model}>{model}</option>)}
              </select>
            </label>
            <label>Request timeout (5–180 seconds)<input type="number" min="5" max="180" required value={config.timeout_seconds} disabled={busy} onChange={(event) => setConfig({ ...config, timeout_seconds: event.target.value })} /></label>
            <div className="field-readonly"><span>Confidence threshold</span><strong>Location-specific · rulebook policy</strong><small>The existing deterministic location mapping configuration owns this threshold.</small></div>
            <div className="field-readonly"><span>Last updated</span><strong>{history[0]?.created_at || (preview ? 'Preview only · not available' : 'Not available')}</strong></div>
            {!selectedProvider?.enabled && <div className="admin-notice warning-notice"><strong>{statusLabel[selectedProvider?.status] || 'Restricted'}:</strong> {selectedProvider?.reason || 'The provider is not authorized by server policy.'} Provider selection does not grant inference approval. Saving and connection tests remain blocked until the backend reports this provider as available.</div>}
            <div className="dialog-actions">
              <button type="button" disabled={busy} onClick={() => load().catch((error) => setMessage(error.message))}>Reload saved configuration</button>
              <button type="button" disabled={busy || preview || !usable} onClick={() => action(true)}>Test connection (no images)</button>
              <button type="submit" className="primary" disabled={busy || preview || !usable || !config.model}>Save configuration</button>
            </div>
            <p className="helper">Changing an approved provider/model is persisted by the existing versioned API. Runtime routing reads saved settings per request; no image is sent by Test Connection. There is no automatic provider fallback.</p>
            {preview && <p className="helper">Preview only. No provider API, protected configuration API, or inference request was made.</p>}
          </form>
        </section>

        <section className="admin-card">
          <h2>Provider registry & approval</h2>
          <p>Provider selection is separate from permission to run inference.</p>
          {catalog.providers.map((provider) => <div key={provider.id} className="provider-row">
            <div><strong>{provider.label}</strong><small>{provider.models?.length ? provider.models.join(', ') : 'No model/deployment in the server catalog'}</small><small>{provider.reason}</small></div>
            <Badge tone={provider.enabled ? 'success' : 'warning'}>{statusLabel[provider.status] || (provider.enabled ? 'Available' : 'Restricted')}</Badge>
          </div>)}
          <div className="admin-notice subtle"><strong>Azure OpenAI requirements:</strong> the server must define an Azure deployment allowlist, explicitly enable inference approval, and provide an HTTPS endpoint plus a server-side API key (or secret file). Deployment IDs and credentials are never inferred or exposed here.</div>
        </section>
      </div>

      {!preview && <section className="admin-card no-pad"><div className="section-heading padded"><div><h2>Configuration activity</h2><p>Server-reported changes and connection checks</p></div><Badge>Audit-backed</Badge></div>{history.length ? <div className="table-scroll"><table><thead><tr><th>Time (UTC)</th><th>Actor</th><th>Version</th><th>Action</th></tr></thead><tbody>{history.map((row) => <tr key={row.id}><td>{row.created_at}</td><td>{row.actor}</td><td>{row.version}</td><td>{row.action}</td></tr>)}</tbody></table></div> : <Empty title="No configuration activity">No records were returned.</Empty>}</section>}
    </> : <Empty title="Configuration unavailable">{message || 'The server configuration could not be loaded.'}</Empty>}
  </>;
}
