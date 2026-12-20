"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureTab = "f21" | "f22" | "f23" | "f24" | "f25";

interface FeatureConfig {
  id: FeatureTab;
  code: string;
  title: string;
  primaryPath: string;
  aliasPath: string;
  sampleCreatePayload: Record<string, unknown>;
  actionLabel: string;
  actionSuffix: string;
  actionPayload: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    id: "f21",
    code: "R42-F21",
    title: "Edge Caching, Streaming & Latency Optimization",
    primaryPath: "/api/v2/rj_deeptutor/edge-caching-streaming-latency-optimization",
    aliasPath: "/api/v2/r42/f21/edge-cache",
    sampleCreatePayload: {
      profile_name: "edge-curriculum-cdn",
      max_entries: 512,
      default_ttl_seconds: 300,
      origin_baseline_ms: 48.0,
      coalesce_singleflight: true,
    },
    actionLabel: "Run P95 Benchmark",
    actionSuffix: "/benchmark",
    actionPayload: { sample_count: 40, hot_key_ratio: 0.85 },
  },
  {
    id: "f22",
    code: "R42-F22",
    title: "R11 CRDT Multiplayer Co-Editing & Presence",
    primaryPath: "/api/v2/rj_deeptutor/r11-crdt-multiplayer-co-editing-presence",
    aliasPath: "/api/v2/r42/f22/crdt-collab",
    sampleCreatePayload: {
      room_name: "calculus-study-room",
      document_id: "doc_calc_101",
      max_editors: 50,
      initial_fields: { title: "Calculus Notes" },
    },
    actionLabel: "Sync CRDT Delta",
    actionSuffix: "/sync-delta",
    actionPayload: {
      operations: [
        { client_id: "editor_1", lamport_clock: 2, key: "summary", value: "Chain rule steps" },
      ],
      simulate_ws_degraded: false,
    },
  },
  {
    id: "f23",
    code: "R42-F23",
    title: "R37 Embedded Analytics & Executive Dashboards",
    primaryPath: "/api/v2/rj_deeptutor/r37-embedded-analytics-executive-dashboards",
    aliasPath: "/api/v2/r42/f23/bi-embed",
    sampleCreatePayload: {
      dashboard_name: "Executive Learning KPIs",
      dataset_ref: "warehouse.cohort_outcomes_v2",
      widgets: [{ id: "w1", type: "kpi", metric: "completion_rate" }],
      embed_ttl_seconds: 300,
      rls_filters: { region: "global" },
    },
    actionLabel: "Mint RS256 Embed JWT",
    actionSuffix: "/mint-embed-jwt",
    actionPayload: { viewer_role: "executive", ttl_seconds: 300 },
  },
  {
    id: "f24",
    code: "R42-F24",
    title: "R01 Deterministic PDF & Branded Report Export",
    primaryPath: "/api/v2/rj_deeptutor/r01-deterministic-pdf-branded-report-export",
    aliasPath: "/api/v2/r42/f24/pdf-export",
    sampleCreatePayload: {
      template_name: "quarterly_mastery_report",
      brand_title: "DeepTutor Enterprise Report",
      brand_primary_hex: "#1E3A8A",
      sections: [{ heading: "Executive Summary", body: "Verified deterministic PDF/A output." }],
      pdfa_profile: "PDF/A-1b",
    },
    actionLabel: "Render PDF/A",
    actionSuffix: "/render",
    actionPayload: { include_watermark: false, simulate_renderer_degraded: false },
  },
  {
    id: "f25",
    code: "R42-F25",
    title: "R16 Feature Flags & Controlled Rollout SDK",
    primaryPath: "/api/v2/rj_deeptutor/r16-feature-flags-controlled-rollout-sdk",
    aliasPath: "/api/v2/r42/f25/feature-flags",
    sampleCreatePayload: {
      flag_key: "adaptive_socratic_v2",
      description: "Gradual rollout of adaptive hints",
      rollout_bps: 5000,
      kill_switch: false,
      default_variant: "control",
      variants: [
        { name: "control", weight_bps: 5000 },
        { name: "treatment", weight_bps: 5000 },
      ],
      targeting_rules: { tier: ["pro", "enterprise"] },
      hash_seed: 1337,
    },
    actionLabel: "Evaluate Sticky Bucket",
    actionSuffix: "/evaluate",
    actionPayload: {
      subject_key: "student_42",
      attributes: { tier: "pro" },
      simulate_control_plane_degraded: false,
    },
  },
];

export default function R42Batch5WorkspacePage() {
  const [activeTab, setActiveTab] = useState<FeatureTab>("f21");
  const [authToken, setAuthToken] = useState<string>("");
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [actionResult, setActionResult] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);

  const feature = FEATURES.find((f) => f.id === activeTab) ?? FEATURES[0];

  const authHeaders = useCallback(
    (extra?: Record<string, string>): Record<string, string> => {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...extra,
      };
      if (authToken.trim()) {
        headers.Authorization = authToken.startsWith("Bearer ")
          ? authToken.trim()
          : `Bearer ${authToken.trim()}`;
      }
      return headers;
    },
    [authToken],
  );

  const loadItems = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await fetch(feature.primaryPath, {
        method: "GET",
        headers: authHeaders(),
        credentials: "include",
      });
      if (!res.ok) {
        const body = await res.text();
        setErrorMsg(`List failed (${res.status}): ${body}`);
        setItems([]);
        return;
      }
      const data = (await res.json()) as Array<Record<string, unknown>>;
      setItems(Array.isArray(data) ? data : []);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Network error");
    } finally {
      setLoading(false);
    }
  }, [authHeaders, feature.primaryPath]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const handleCreate = async () => {
    setErrorMsg("");
    setActionResult("");
    const idemKey = `ui-${feature.id}-${Date.now()}`;
    const res = await fetch(feature.primaryPath, {
      method: "POST",
      headers: authHeaders({ "Idempotency-Key": idemKey }),
      credentials: "include",
      body: JSON.stringify(feature.sampleCreatePayload),
    });
    const text = await res.text();
    if (!res.ok) {
      setErrorMsg(`Create failed (${res.status}): ${text}`);
      return;
    }
    setActionResult(`Created (${res.status}): ${text}`);
    await loadItems();
  };

  const handleDomainAction = async (resourceId: string) => {
    setErrorMsg("");
    const res = await fetch(`${feature.primaryPath}/${resourceId}${feature.actionSuffix}`, {
      method: "POST",
      headers: authHeaders(),
      credentials: "include",
      body: JSON.stringify(feature.actionPayload),
    });
    const text = await res.text();
    if (!res.ok) {
      setErrorMsg(`Action failed (${res.status}): ${text}`);
      return;
    }
    setActionResult(text);
  };

  const handleDelete = async (resourceId: string) => {
    setErrorMsg("");
    const res = await fetch(`${feature.primaryPath}/${resourceId}`, {
      method: "DELETE",
      headers: authHeaders(),
      credentials: "include",
    });
    if (!res.ok) {
      const text = await res.text();
      setErrorMsg(`Delete failed (${res.status}): ${text}`);
      return;
    }
    setActionResult(`Deleted ${resourceId}`);
    await loadItems();
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-2 border-b pb-4">
        <h1 className="text-2xl font-semibold">R42 Batch 5 Production Workspace (F21–F25)</h1>
        <p className="text-sm text-gray-600">
          Authenticated CRUD &amp; domain controls for Edge Caching, CRDT Co-Editing, RS256 BI
          Embeds, Deterministic PDF/A Export, and MurmurHash3 Feature Flags.
        </p>
        <div className="flex flex-wrap items-center gap-3 pt-2">
          <input
            type="password"
            value={authToken}
            onChange={(e) => setAuthToken(e.target.value)}
            placeholder="Bearer JWT token (or use session cookie)"
            className="w-80 rounded border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => void loadItems()}
            className="rounded border px-3 py-1.5 text-sm font-medium"
          >
            Refresh
          </button>
          <button
            type="button"
            onClick={() => void handleCreate()}
            className="rounded bg-blue-600 px-3 py-1.5 text-sm font-medium text-white"
          >
            Create {feature.code}
          </button>
        </div>
      </header>

      <nav className="flex flex-wrap gap-2">
        {FEATURES.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => {
              setActiveTab(f.id);
              setActionResult("");
              setErrorMsg("");
            }}
            className={`rounded px-3 py-1.5 text-sm font-medium ${
              activeTab === f.id ? "bg-gray-900 text-white" : "bg-gray-100 text-gray-800"
            }`}
          >
            {f.code}: {f.title}
          </button>
        ))}
      </nav>

      {errorMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          {errorMsg}
        </div>
      )}

      {actionResult && (
        <pre className="max-h-64 overflow-auto rounded border bg-gray-50 p-3 text-xs">
          {actionResult}
        </pre>
      )}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">
            {feature.code} Resources ({items.length})
          </h2>
          <code className="text-xs text-gray-500">{feature.primaryPath}</code>
        </div>
        {loading ? (
          <p className="text-sm text-gray-500">Loading...</p>
        ) : items.length === 0 ? (
          <p className="text-sm text-gray-500">No active records for this tenant.</p>
        ) : (
          <div className="space-y-2">
            {items.map((item) => {
              const rid = String(item.resource_id ?? "");
              return (
                <div
                  key={rid}
                  className="flex flex-wrap items-center justify-between gap-3 rounded border p-3"
                >
                  <div className="space-y-1">
                    <div className="font-mono text-xs font-semibold">{rid}</div>
                    <div className="text-xs text-gray-600">
                      v{String(item.version ?? 1)} · status: {String(item.status ?? "active")}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void handleDomainAction(rid)}
                      className="rounded bg-emerald-600 px-3 py-1 text-xs font-medium text-white"
                    >
                      {feature.actionLabel}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(rid)}
                      className="rounded bg-red-600 px-3 py-1 text-xs font-medium text-white"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </main>
  );
}
