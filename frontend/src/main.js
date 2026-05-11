import React, { useEffect, useMemo, useState } from "https://esm.sh/react@18.3.1";
import { createRoot } from "https://esm.sh/react-dom@18.3.1/client";
import htm from "https://esm.sh/htm@3.1.1";

const html = htm.bind(React.createElement);
const API_ROOT = "/api";

const ICONS = {
  camera: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3l1.5-2h7L17 7h3a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Zm8 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z" fill="currentColor"></path></svg>`,
  play: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor"></path></svg>`,
  stop: html`<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor"></rect></svg>`,
  trash: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3h6l1 2h4v2H4V5h4l1-2Zm1 7h2v8h-2v-8Zm4 0h2v8h-2v-8ZM6 7h12l-1 13a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2L6 7Z" fill="currentColor"></path></svg>`,
  signal: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 18h2v2H4v-2Zm4-4h2v6H8v-6Zm4-4h2v10h-2V10Zm4-4h2v14h-2V6Z" fill="currentColor"></path></svg>`,
  person: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 1 1 14 0H5Z" fill="currentColor"></path></svg>`,
  chip: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 2h6v3h2.5V2H19v3.5H22v3h-3v2.5h3v2.5h-3V16h3v3h-3V22h-1.5v-3H15v3H9v-3H6.5v3H5v-3H2v-3h3V13.5H2V11h3V8.5H2v-3h3V2h1.5v3H9V2Zm-2 6v8h10V8H7Z" fill="currentColor"></path></svg>`,
  box: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2 8 4v12l-8 4-8-4V6l8-4Zm0 2.2L6.5 7 12 9.8 17.5 7 12 4.2Zm-6 4.5v8l5 2.5v-8L6 8.7Zm7 10.5 5-2.5v-8l-5 2.5v8Z" fill="currentColor"></path></svg>`,
  bolt: html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2 4 14h6l-1 8 9-12h-6l1-8Z" fill="currentColor"></path></svg>`,
};

function wsUrl(path) {
  const protocol = window.location.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${window.location.host}${path}`;
}

function streamUrl(sourceId) {
  return `${API_ROOT}/sources/${encodeURIComponent(sourceId)}/stream.mjpg`;
}

function previewUrl(sourceId, revision) {
  const suffix = revision ? `?rev=${encodeURIComponent(revision)}` : "";
  return `${API_ROOT}/sources/${encodeURIComponent(sourceId)}/preview.jpg${suffix}`;
}

async function api(path, options = {}) {
  const response = await fetch(`${API_ROOT}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || "Request failed");
  }
  return payload.payload;
}

function formatTimestamp(timestamp) {
  if (!timestamp) return "No signal";
  return new Date(timestamp * 1000).toLocaleString();
}

function timeAgo(timestamp) {
  if (!timestamp) return "Never";
  const delta = Math.max(0, Math.round(Date.now() / 1000 - timestamp));
  if (delta < 5) return "Just now";
  if (delta < 60) return `${delta}s ago`;
  if (delta < 3600) return `${Math.floor(delta / 60)}m ago`;
  return `${Math.floor(delta / 3600)}h ago`;
}

function formatMode(mode) {
  return mode === "delayed_intelligence" ? "Delayed intelligence" : "Live low latency";
}

function formatPrediction(prediction) {
  if (!prediction || !prediction.enabled) return "disabled";
  return prediction.expected_activity_level || "unknown";
}

function toneForPrediction(prediction) {
  if (!prediction || !prediction.enabled) return "neutral";
  if (prediction.unusual_activity_flag) return "danger";
  if ((prediction.expected_activity_level || "").toLowerCase() === "high") return "warning";
  return "good";
}

function aggregateClassCounts(sources) {
  const counts = {};
  for (const source of sources) {
    for (const [className, value] of Object.entries(source.counts_by_class || {})) {
      counts[className] = (counts[className] || 0) + value;
    }
  }
  return Object.entries(counts).sort((left, right) => right[1] - left[1]);
}

function MetricChip({ icon, label, value, tone = "neutral" }) {
  return html`
    <div className=${`metric-chip metric-chip--${tone}`}>
      <span className="metric-chip__icon">${icon}</span>
      <span className="metric-chip__meta">
        <span className="metric-chip__label">${label}</span>
        <strong className="metric-chip__value">${value}</strong>
      </span>
    </div>
  `;
}

function IconButton({ icon, label, tone = "neutral", disabled = false, onClick }) {
  return html`
    <button className=${`icon-button icon-button--${tone}`} disabled=${disabled} onClick=${onClick}>
      <span className="icon-button__icon">${icon}</span>
      <span>${label}</span>
    </button>
  `;
}

function StatRow({ label, value }) {
  return html`
    <div className="stat-row">
      <span>${label}</span>
      <strong>${value}</strong>
    </div>
  `;
}

function SourcePreview({ source }) {
  const base64Preview = source.preview_jpeg_base64 ? `data:image/jpeg;base64,${source.preview_jpeg_base64}` : null;
  const [frameSrc, setFrameSrc] = useState(base64Preview);
  const activeUrlRef = React.useRef(null);
  const sourceStateRef = React.useRef(source);

  useEffect(() => {
    sourceStateRef.current = source;
  }, [source]);

  useEffect(() => {
    if (!activeUrlRef.current && base64Preview) {
      setFrameSrc(base64Preview);
    }
  }, [base64Preview]);

  useEffect(() => {
    const active = ["running", "buffering", "reconnecting"].includes(source.status);
    if (!active) {
      setFrameSrc(base64Preview);
      if (activeUrlRef.current) {
        URL.revokeObjectURL(activeUrlRef.current);
        activeUrlRef.current = null;
      }
      return undefined;
    }

    const fps = Math.max(Number(source.pipeline_stats?.output_fps || source.pipeline?.target_output_fps || 4), 1);
    const intervalMs = Math.max(150, Math.min(1000, Math.round(1000 / fps)));
    let cancelled = false;
    let inFlight = false;

    const update = async () => {
      if (inFlight || cancelled) return;
      inFlight = true;
      try {
        const current = sourceStateRef.current;
        const revision = current.preview_revision || current.last_frame_at || "frame";
        const response = await fetch(previewUrl(current.source_id, `${revision}-${Date.now()}`), {
          cache: "no-store",
        });
        if (cancelled || response.status === 204 || !response.ok) {
          return;
        }
        const blob = await response.blob();
        if (cancelled || blob.size === 0) {
          return;
        }
        const nextUrl = URL.createObjectURL(blob);
        const previousUrl = activeUrlRef.current;
        activeUrlRef.current = nextUrl;
        setFrameSrc(nextUrl);
        if (previousUrl) {
          URL.revokeObjectURL(previousUrl);
        }
      } catch (_error) {
        return;
      } finally {
        inFlight = false;
      }
    };

    void update();
    const timer = window.setInterval(update, intervalMs);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      if (activeUrlRef.current) {
        URL.revokeObjectURL(activeUrlRef.current);
        activeUrlRef.current = null;
      }
    };
  }, [source.source_id, source.status, source.pipeline?.target_output_fps]);

  if (frameSrc) {
    return html`<img src=${frameSrc} alt=${`${source.name} preview`} />`;
  }

  return html`
    <div className="source-card__placeholder">
      <span>${ICONS.camera}</span>
      <strong>No frame</strong>
    </div>
  `;
}

function SourceCard({ source, onStart, onStop, onDelete, onSelectIdentity, selectedIdentityId }) {
  const prediction = source.prediction || {};
  const pipeline = source.pipeline || {};
  const stats = source.pipeline_stats || {};
  const statusTone =
    source.status === "running"
      ? "good"
      : source.status === "error"
      ? "danger"
      : source.status === "buffering" || source.status === "reconnecting"
      ? "warning"
      : "neutral";

  return html`
    <article className="source-card">
      <header className="source-card__header">
        <div>
          <h3>${source.name}</h3>
          <p>${source.source_type}${source.camera_index !== null ? `:${source.camera_index}` : ""}</p>
        </div>
        <div className="source-card__badges">
          <span className=${`pill pill--${statusTone}`}>${source.status}</span>
          <span className="pill">${formatMode(pipeline.processing_mode)}</span>
          <span className="pill">${`${Number(stats.buffer_delay_seconds || 0).toFixed(1)}s age`}</span>
        </div>
      </header>

      <div className="source-card__preview">
        <${SourcePreview} source=${source} />
      </div>

      <div className="source-card__toolbar">
        <${IconButton} icon=${ICONS.play} label="Start" tone="good" disabled=${source.status === "running"} onClick=${() => onStart(source.source_id)} />
        <${IconButton} icon=${ICONS.stop} label="Stop" tone="warning" disabled=${source.status !== "running" && source.status !== "buffering" && source.status !== "reconnecting"} onClick=${() => onStop(source.source_id)} />
        <${IconButton} icon=${ICONS.trash} label="Delete" tone="danger" onClick=${() => onDelete(source.source_id)} />
      </div>

      <div className="source-card__stats source-card__stats--rich">
        <${StatRow} label="Input FPS" value=${stats.input_fps || 0} />
        <${StatRow} label="Proc FPS" value=${stats.processing_fps || 0} />
        <${StatRow} label="Output FPS" value=${stats.output_fps || 0} />
        <${StatRow} label="Latency" value=${`${Math.round(stats.total_pipeline_latency_ms || 0)} ms`} />
        <${StatRow} label="Delay" value=${`${Number(stats.buffer_delay_seconds || 0).toFixed(1)}s / ${Number(stats.configured_delay_seconds || 0).toFixed(1)}s`} />
        <${StatRow} label="Detector cadence" value=${pipeline.processing_mode === "delayed_intelligence" ? `1/${pipeline.detect_every_n_frames_delayed || 1}` : `1/${pipeline.detect_every_n_frames_live || 1}`} />
      </div>

      <div className="source-card__summary-grid">
        <div>
          <span>Buffer</span>
          <strong>${source.buffered_frame_count || 0} frames</strong>
        </div>
        <div>
          <span>Objects</span>
          <strong>${(source.objects || []).length}</strong>
        </div>
        <div>
          <span>Prediction</span>
          <strong>${formatPrediction(prediction)}</strong>
        </div>
        <div>
          <span>Last frame</span>
          <strong>${timeAgo(source.last_frame_at)}</strong>
        </div>
      </div>

      ${
        source.last_error
          ? html`<p className="source-card__error">${source.last_error}</p>`
          : null
      }

      <div className="source-card__section">
        <div className="source-card__section-head">
          <span>Prediction</span>
          <span className=${`pill pill--${toneForPrediction(prediction)}`}>${prediction.unusual_activity_flag ? "unusual" : prediction.confidence ? `${Math.round(prediction.confidence * 100)}%` : "n/a"}</span>
        </div>
        <div className="source-card__compact-grid">
          <div><span>Expected</span><strong>${prediction.expected_activity_level || "unknown"}</strong></div>
          <div><span>Arrival</span><strong>${prediction.likely_arrival_window || "-"}</strong></div>
          <div><span>Departure</span><strong>${prediction.likely_departure_window || "-"}</strong></div>
          <div><span>Mode status</span><strong>${source.mode_status || "idle"}</strong></div>
        </div>
      </div>

      <div className="source-card__list">
        <div className="source-card__list-head">
          <span>Tracked identities</span>
          <span>${(source.objects || []).length}</span>
        </div>
        ${
          (source.objects || []).length
            ? source.objects.map(
                (item) => html`
                  <button
                    className=${`object-row object-row--interactive ${selectedIdentityId === item.identity_id ? "object-row--selected" : ""}`}
                    key=${`${source.source_id}-${item.identity_id}-${item.tracker_id}`}
                    onClick=${() => onSelectIdentity({ ...item, source_id: source.source_id, source_name: source.name })}
                  >
                    <div>
                      <strong>${item.label}</strong>
                      <p>${item.semantic_label || item.class_name}</p>
                    </div>
                    <div className="object-row__meta">
                      <span>${Math.round((item.match_confidence || item.confidence || 0) * 100)}%</span>
                      ${item.reacquired ? html`<span className="pill pill--good">re-id</span>` : null}
                    </div>
                  </button>
                `
              )
            : html`<div className="empty-state">No confirmed tracks</div>`
        }
      </div>
    </article>
  `;
}

function SourceForm({ value, busy, onChange, onSubmit }) {
  return html`
    <form className="source-form" onSubmit=${onSubmit}>
      <div className="form-row">
        <label>
          <span>Name</span>
          <input name="name" value=${value.name} onInput=${onChange} placeholder="Front dock camera" required />
        </label>
        <label>
          <span>Type</span>
          <select name="source_type" value=${value.source_type} onChange=${onChange}>
            <option value="camera">camera</option>
            <option value="rtsp">rtsp</option>
            <option value="http">http</option>
            <option value="file">file</option>
          </select>
        </label>
      </div>

      <div className="form-row">
        ${
          value.source_type === "camera"
            ? html`
                <label>
                  <span>Camera index</span>
                  <input name="camera_index" type="number" min="0" value=${value.camera_index} onInput=${onChange} />
                </label>
              `
            : html`
                <label className="grow">
                  <span>URI or path</span>
                  <input name="uri" value=${value.uri} onInput=${onChange} placeholder="rtsp://user:pass@host/stream" required />
                </label>
              `
        }
        <label>
          <span>Capture FPS</span>
          <input name="target_fps" type="number" min="1" max="60" value=${value.target_fps} onInput=${onChange} />
        </label>
      </div>

      <div className="form-row">
        <label>
          <span>Processing mode</span>
          <select name="processing_mode" value=${value.processing_mode} onChange=${onChange}>
            <option value="live_low_latency">live_low_latency</option>
            <option value="delayed_intelligence">delayed_intelligence</option>
          </select>
        </label>
        <label>
          <span>Output FPS</span>
          <input name="target_output_fps" type="number" min="1" max="60" value=${value.target_output_fps} onInput=${onChange} />
        </label>
      </div>

      <div className="form-row">
        <label>
          <span>Delay seconds</span>
          <input name="delay_seconds" type="number" min="0" max="20" step="0.5" value=${value.delay_seconds} onInput=${onChange} />
        </label>
        <label>
          <span>Max buffer seconds</span>
          <input name="max_buffer_seconds" type="number" min="1" max="60" step="1" value=${value.max_buffer_seconds} onInput=${onChange} />
        </label>
      </div>

      <details className="form-details">
        <summary>Advanced pipeline</summary>

        <div className="form-row">
          <label>
            <span>Detect interval live</span>
            <input name="detect_every_n_frames_live" type="number" min="1" max="120" value=${value.detect_every_n_frames_live} onInput=${onChange} />
          </label>
          <label>
            <span>Detect interval delayed</span>
            <input name="detect_every_n_frames_delayed" type="number" min="1" max="240" value=${value.detect_every_n_frames_delayed} onInput=${onChange} />
          </label>
        </div>

        <div className="form-row">
          <label>
            <span>Inference width</span>
            <input name="inference_width" type="number" min="64" max="4096" value=${value.inference_width} onInput=${onChange} />
          </label>
          <label>
            <span>Inference height</span>
            <input name="inference_height" type="number" min="64" max="4096" value=${value.inference_height} onInput=${onChange} />
          </label>
        </div>

        <div className="form-row">
          <label className="grow">
            <span>Class filter</span>
            <input name="enabled_classes" value=${value.enabled_classes} onInput=${onChange} placeholder="person, car, truck" />
          </label>
        </div>

        <div className="form-row form-row--toggles">
          <label className="toggle">
            <span>Auto-start</span>
            <input name="auto_start" type="checkbox" checked=${value.auto_start} onChange=${onChange} />
          </label>
          <label className="toggle">
            <span>Preprocess</span>
            <input name="preprocess_enabled" type="checkbox" checked=${value.preprocess_enabled} onChange=${onChange} />
          </label>
          <label className="toggle">
            <span>Debug overlays</span>
            <input name="enable_debug_overlays" type="checkbox" checked=${value.enable_debug_overlays} onChange=${onChange} />
          </label>
        </div>
      </details>

      <div className="form-actions">
        <button className="primary-button" type="submit" disabled=${busy}>
          <span>${ICONS.camera}</span>
          <span>${busy ? "Attaching..." : "Attach source"}</span>
        </button>
      </div>
    </form>
  `;
}

function RuntimePanel({ runtime, modelConfig }) {
  const dependencies = runtime?.dependencies || [];
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Runtime</h2>
      </div>
      <div className="runtime-grid">
        ${dependencies.map(
          (dependency) => html`
            <div className="runtime-row" key=${dependency.module}>
              <div>
                <strong>${dependency.package}</strong>
                <p>${dependency.feature}</p>
              </div>
              <span className=${`pill pill--${dependency.available ? "good" : "danger"}`}>
                ${dependency.available ? dependency.version || "ready" : "missing"}
              </span>
            </div>
          `
        )}
      </div>
      <div className="runtime-models">
        <div><span>Detector</span><strong>${modelConfig?.detector_model || "-"}</strong></div>
        <div><span>Embeddings</span><strong>${modelConfig?.clip_model || "-"}</strong></div>
        <div><span>Labeler</span><strong>${modelConfig?.vlm_enabled ? modelConfig?.vlm_model : "disabled"}</strong></div>
      </div>
    </section>
  `;
}

function IdentityPanel({ identities }) {
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Identity ledger</h2>
      </div>
      <div className="identity-table">
        <div className="identity-table__head">
          <span>Label</span>
          <span>Class</span>
          <span>Seen</span>
          <span>Confidence</span>
        </div>
        ${
          identities.length
            ? identities.map(
                (identity) => html`
                  <div className="identity-table__row" key=${identity.global_id}>
                    <strong>${identity.label}</strong>
                    <span>${identity.semantic_label || identity.class_name}</span>
                    <span>${timeAgo(identity.last_seen_at)}</span>
                    <span>${Math.round((identity.last_match_confidence || 0) * 100)}%</span>
                  </div>
                `
              )
            : html`<div className="empty-state">No identities registered</div>`
        }
      </div>
    </section>
  `;
}

function EventPanel({ events }) {
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Recent events</h2>
      </div>
      <div className="event-list">
        ${
          events.length
            ? events.map(
                (event, index) => html`
                  <div className="event-row" key=${`${event.identity_id || "event"}-${index}`}>
                    <div>
                      <strong>${event.label || event.identity_id || "event"}</strong>
                      <p>${event.type} on ${event.source_id}</p>
                    </div>
                    <span>${timeAgo(event.ts)}</span>
                  </div>
                `
              )
            : html`<div className="empty-state">No events captured</div>`
        }
      </div>
    </section>
  `;
}

function PredictionPanel({ predictions }) {
  const rows = Object.values(predictions || {});
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Prediction status</h2>
      </div>
      <div className="event-list">
        ${
          rows.length
            ? rows.map(
                (prediction) => html`
                  <div className="event-row" key=${prediction.source_id}>
                    <div>
                      <strong>${prediction.source_id}</strong>
                      <p>${prediction.expected_activity_level || "unknown"} activity</p>
                    </div>
                    <span className=${`pill pill--${toneForPrediction(prediction)}`}>
                      ${prediction.unusual_activity_flag ? "unusual" : `${Math.round((prediction.confidence || 0) * 100)}%`}
                    </span>
                  </div>
                `
              )
            : html`<div className="empty-state">No prediction history yet</div>`
        }
      </div>
    </section>
  `;
}

function DebugPanel({ selectedObject }) {
  const breakdown = selectedObject?.score_breakdown || null;
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Match debug</h2>
      </div>
      <div className="debug-panel">
        ${
          selectedObject && breakdown
            ? html`
                <div className="debug-panel__head">
                  <strong>${selectedObject.label}</strong>
                  <span>${selectedObject.source_name || selectedObject.source_id}</span>
                </div>
                ${Object.entries(breakdown).map(
                  ([key, value]) => html`
                    <div className="debug-row" key=${key}>
                      <span>${key}</span>
                      <strong>${typeof value === "number" ? value.toFixed(3) : value}</strong>
                    </div>
                  `
                )}
              `
            : html`<div className="empty-state">Select a tracked identity to inspect score breakdown</div>`
        }
      </div>
    </section>
  `;
}

function ClassBreakdown({ classCounts }) {
  const maxValue = classCounts.length ? classCounts[0][1] : 1;
  return html`
    <section className="panel">
      <div className="panel__header">
        <h2>Class pressure</h2>
      </div>
      <div className="class-breakdown">
        ${
          classCounts.length
            ? classCounts.map(
                ([label, value]) => html`
                  <div className="class-breakdown__row" key=${label}>
                    <div className="class-breakdown__meta">
                      <strong>${label}</strong>
                      <span>${value}</span>
                    </div>
                    <div className="class-breakdown__bar">
                      <span style=${{ width: `${Math.max((value / maxValue) * 100, 8)}%` }}></span>
                    </div>
                  </div>
                `
              )
            : html`<div className="empty-state">No class counts yet</div>`
        }
      </div>
    </section>
  `;
}

function buildDefaultForm(defaults = {}) {
  const preprocess = defaults.preprocess || {};
  return {
    name: "",
    source_type: "camera",
    camera_index: 0,
    uri: "",
    target_fps: 12,
    enabled_classes: "",
    auto_start: true,
    processing_mode: defaults.processing_mode || "live_low_latency",
    delay_seconds: defaults.delay_seconds ?? 6,
    target_output_fps: defaults.target_output_fps ?? 30,
    max_buffer_seconds: defaults.max_buffer_seconds ?? 12,
    detect_every_n_frames_live: defaults.detect_every_n_frames_live ?? 1,
    detect_every_n_frames_delayed: defaults.detect_every_n_frames_delayed ?? 4,
    enable_debug_overlays: defaults.enable_debug_overlays ?? false,
    preprocess_enabled: preprocess.enabled ?? true,
    inference_width: preprocess.inference_width ?? 960,
    inference_height: preprocess.inference_height ?? 540,
    denoise: preprocess.denoise ?? false,
    normalize_lighting: preprocess.normalize_lighting ?? true,
  };
}

function App() {
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(buildDefaultForm());
  const [selectedIdentity, setSelectedIdentity] = useState(null);

  useEffect(() => {
    let socket;
    let reconnectTimer;

    const load = async () => {
      try {
        const payload = await api("/dashboard");
        setDashboard(payload);
        setError("");
      } catch (fetchError) {
        setError(fetchError.message);
      }
    };

    const connect = () => {
      socket = new WebSocket(wsUrl("/ws/dashboard"));
      socket.onmessage = (event) => {
        setDashboard(JSON.parse(event.data));
        setError("");
      };
      socket.onerror = () => {
        setError("WebSocket stream unavailable; reconnecting");
      };
      socket.onclose = () => {
        reconnectTimer = window.setTimeout(connect, 3000);
      };
    };

    load();
    connect();
    return () => {
      if (socket) socket.close();
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
    };
  }, []);

  useEffect(() => {
    if (dashboard?.config_defaults) {
      setForm((current) => {
        if (current.name || current.uri) return current;
        return buildDefaultForm(dashboard.config_defaults);
      });
    }
  }, [dashboard]);

  const sources = dashboard?.sources || [];
  const classCounts = useMemo(() => aggregateClassCounts(sources), [sources]);
  const summary = dashboard?.summary || {};
  const identities = dashboard?.identities || [];
  const recentEvents = dashboard?.recent_events || [];
  const predictions = dashboard?.predictions || {};

  const selectedObject = useMemo(() => {
    if (!selectedIdentity) return null;
    for (const source of sources) {
      const found = (source.objects || []).find((item) => item.identity_id === selectedIdentity.identity_id);
      if (found) {
        return { ...selectedIdentity, ...found, source_name: source.name };
      }
    }
    return selectedIdentity;
  }, [selectedIdentity, sources]);

  const refreshDashboard = async () => {
    const payload = await api("/dashboard");
    setDashboard(payload);
  };

  const handleChange = (event) => {
    const { name, type, value, checked } = event.target;
    setForm((current) => ({
      ...current,
      [name]: type === "checkbox" ? checked : value,
    }));
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const payload = {
        name: form.name,
        source_type: form.source_type,
        target_fps: Number(form.target_fps),
        enabled_classes: form.enabled_classes
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
        auto_start: Boolean(form.auto_start),
        pipeline: {
          processing_mode: form.processing_mode,
          delay_seconds: Number(form.delay_seconds),
          target_output_fps: Number(form.target_output_fps),
          max_buffer_seconds: Number(form.max_buffer_seconds),
          detect_every_n_frames_live: Number(form.detect_every_n_frames_live),
          detect_every_n_frames_delayed: Number(form.detect_every_n_frames_delayed),
          enable_debug_overlays: Boolean(form.enable_debug_overlays),
          preprocess: {
            enabled: Boolean(form.preprocess_enabled),
            inference_width: Number(form.inference_width),
            inference_height: Number(form.inference_height),
            denoise: Boolean(form.denoise),
            normalize_lighting: Boolean(form.normalize_lighting),
            compensate_motion_blur: false,
            frame_stride: 1,
            roi: { enabled: false, x: 0, y: 0, width: 1, height: 1 },
          },
        },
      };
      if (form.source_type === "camera") {
        payload.camera_index = Number(form.camera_index || 0);
      } else {
        payload.uri = form.uri;
      }
      await api("/sources", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setForm(buildDefaultForm(dashboard?.config_defaults || {}));
      await refreshDashboard();
    } catch (submitError) {
      setError(submitError.message);
    } finally {
      setBusy(false);
    }
  };

  const invokeSourceAction = async (sourceId, action, method = "POST") => {
    setError("");
    try {
      await api(`/sources/${sourceId}${action ? `/${action}` : ""}`, { method });
      await refreshDashboard();
    } catch (actionError) {
      setError(actionError.message);
    }
  };

  return html`
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar__identity">
          <p>vision control plane</p>
          <h1>${dashboard?.app_name || "Sentinel Vision Console"}</h1>
          <span>Last update: ${formatTimestamp(dashboard?.generated_at)}</span>
        </div>
        <div className="topbar__metrics">
          <${MetricChip} icon=${ICONS.signal} label="Active sources" value=${summary.active_sources || 0} tone="good" />
          <${MetricChip} icon=${ICONS.person} label="Active identities" value=${summary.active_identities || 0} tone="accent" />
          <${MetricChip} icon=${ICONS.bolt} label="Output FPS" value=${summary.output_fps || 0} tone="warning" />
          <${MetricChip} icon=${ICONS.chip} label="Avg latency" value=${`${Math.round(summary.average_latency_ms || 0)} ms`} tone="neutral" />
        </div>
      </header>

      ${error ? html`<div className="banner banner--error">${error}</div>` : null}

      <main className="workspace">
        <section className="workspace__band workspace__band--split">
          <div className="panel panel--form">
            <div className="panel__header">
              <h2>Attach source</h2>
            </div>
            <${SourceForm} value=${form} busy=${busy} onChange=${handleChange} onSubmit=${handleSubmit} />
          </div>
          <${RuntimePanel} runtime=${dashboard?.runtime} modelConfig=${dashboard?.model_config} />
        </section>

        <section className="workspace__band workspace__band--content">
          <div className="feed-region">
            <div className="panel-header-inline">
              <h2>Feeds</h2>
              <span>${sources.length} configured</span>
            </div>
            <div className="feed-grid">
              ${
                sources.length
                  ? sources.map(
                      (source) => html`
                        <${SourceCard}
                          key=${source.source_id}
                          source=${source}
                          onStart=${(sourceId) => invokeSourceAction(sourceId, "start")}
                          onStop=${(sourceId) => invokeSourceAction(sourceId, "stop")}
                          onDelete=${(sourceId) => invokeSourceAction(sourceId, "", "DELETE")}
                          onSelectIdentity=${setSelectedIdentity}
                          selectedIdentityId=${selectedIdentity?.identity_id}
                        />
                      `
                    )
                  : html`
                      <div className="empty-feed-state">
                        <span>${ICONS.camera}</span>
                        <strong>No active feeds</strong>
                      </div>
                    `
              }
            </div>
          </div>

          <aside className="side-rail">
            <${ClassBreakdown} classCounts=${classCounts} />
            <${PredictionPanel} predictions=${predictions} />
            <${DebugPanel} selectedObject=${selectedObject} />
            <${IdentityPanel} identities=${identities} />
            <${EventPanel} events=${recentEvents} />
          </aside>
        </section>
      </main>
    </div>
  `;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
