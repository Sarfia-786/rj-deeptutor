"use client";

import React, { useMemo, useState } from "react";

type FeatureKey = "f36" | "f37" | "f38" | "f39" | "f40";

interface FeatureMeta {
  key: FeatureKey;
  id: string;
  title: string;
  endpoint: string;
  alias: string;
  sla: string;
  actionPath: string;
  sampleCreate: Record<string, unknown>;
  sampleAction: Record<string, unknown>;
}

const FEATURES: FeatureMeta[] = [
  {
    key: "f36",
    id: "R42-F36",
    title: "Active-Active Multi-Region Geo-Replication",
    endpoint: "/api/v2/rj_deeptutor/active-active-multi-region-geo-replication",
    alias: "/api/v2/r42/f36/multi-region",
    sla: "<80ms global P95 edge-to-region TTFB",
    actionPath: "route-edge",
    sampleCreate: {
      shard_name: "eu-primary-shard-01",
      home_region: "eu-central-1",
      replica_regions: ["eu-central-1", "us-east-1"],
      residency_locked: false,
    },
    sampleAction: {
      client_region: "us-east-1",
      simulate_target_degraded: false,
    },
  },
  {
    key: "f37",
    id: "R42-F37",
    title: "Cross-Org Federated Sharing & Data Marketplace",
    endpoint: "/api/v2/rj_deeptutor/cross-org-federated-sharing-data-marketplace",
    alias: "/api/v2/r42/f37/federation",
    sla: "<50ms capability negotiation",
    actionPath: "negotiate",
    sampleCreate: {
      partner_org_id: "org-mit-open",
      offered_capabilities: ["graph:read", "corpus:cite"],
      pricing_tier: "revenue_share",
    },
    sampleAction: {
      requested_capabilities: ["graph:read"],
      simulate_partner_degraded: false,
    },
  },
  {
    key: "f38",
    id: "R42-F38",
    title: "Standalone Web Application",
    endpoint: "/api/v2/rj_deeptutor/standalone-web-application",
    alias: "/api/v2/r42/f38/web-app",
    sla: "LCP <1.2s, CLS <0.05, INP <100ms, WCAG 2.2 AA",
    actionPath: "bootstrap",
    sampleCreate: {
      user_display_name: "Architect Admin",
      theme: "system",
      locale: "en-US",
      enabled_flags: ["graph_explorer", "socratic_tutor"],
    },
    sampleAction: {
      simulate_siblings_offline: false,
    },
  },
  {
    key: "f39",
    id: "R42-F39",
    title: "Standalone Desktop Application",
    endpoint: "/api/v2/rj_deeptutor/standalone-desktop-application",
    alias: "/api/v2/r42/f39/desktop-app",
    sla: "Cold launch <1.5s, idle RAM <180MB",
    actionPath: "health-audit",
    sampleCreate: {
      device_id: "macbook-m4-01",
      os_platform: "macos",
      air_gapped: false,
      local_store: "sqlite_cipher",
      idle_ram_mb: 120,
      cold_launch_ms: 820,
    },
    sampleAction: {},
  },
  {
    key: "f40",
    id: "R42-F40",
    title: "Final Platform Integration (P6: StrataIQ)",
    endpoint: "/api/v2/rj_deeptutor/final-platform-integration",
    alias: "/api/v2/r42/f40/platform-integration",
    sla: "<25ms SDK/event hop overhead",
    actionPath: "bootstrap-bridge",
    sampleCreate: {
      platform_id: "P6_STRATAIQ_CLOUD",
      zed_token: "zt_2026_init",
      participating_repos: ["R07", "R16", "R24", "R37", "R41", "R42"],
      standalone_mode_allowed: true,
    },
    sampleAction: {
      simulate_peer_outage: false,
    },
  },
];

export default function R42Batch8WorkspacePage() {
  const [selected, setSelected] = useState<FeatureKey>("f36");
  const [token, setToken] = useState("");
  const [resourceId, setResourceId] = useState("");
  const [createJson, setCreateJson] = useState(
    JSON.stringify(FEATURES[0].sampleCreate, null, 2)
  );
  const [actionJson, setActionJson] = useState(
    JSON.stringify(FEATURES[0].sampleAction, null, 2)
  );
  const [output, setOutput] = useState("Ready.");
  const [loading, setLoading] = useState(false);

  const meta = useMemo(
    () => FEATURES.find((f) => f.key === selected) ?? FEATURES[0],
    [selected]
  );

  const switchFeature = (key: FeatureKey) => {
    const next = FEATURES.find((f) => f.key === key) ?? FEATURES[0];
    setSelected(key);
    setResourceId("");
    setCreateJson(JSON.stringify(next.sampleCreate, null, 2));
    setActionJson(JSON.stringify(next.sampleAction, null, 2));
    setOutput(`Switched to ${next.id}: ${next.title}`);
  };

  const authHeaders = () => {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (token.trim()) {
      headers.Authorization = `Bearer ${token.trim()}`;
    }
    return headers;
  };

  const handleCreate = async () => {
    setLoading(true);
    try {
      const res = await fetch(meta.endpoint, {
        credentials: "include",
        method: "POST",
        headers: {
          ...authHeaders(),
          "Idempotency-Key": `${meta.key}-${Date.now()}`,
        },
        body: createJson,
      });
      const data = await res.json();
      if (data?.resource_id) setResourceId(String(data.resource_id));
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(`Request error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  };

  const handleAction = async () => {
    if (!resourceId.trim()) {
      setOutput("Create or enter a resource_id before running action.");
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(
        `${meta.endpoint}/${encodeURIComponent(resourceId.trim())}/${meta.actionPath}`,
        {
          credentials: "include",
        method: "POST",
          credentials: "include",
        headers: authHeaders(),
          body: actionJson,
        }
      );
      const data = await res.json();
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(`Action error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-1 border-b pb-4">
        <h1 className="text-2xl font-semibold">
          R42 Batch 8 Control Plane (F36–F40) — Issue #28 Finale
        </h1>
        <p className="text-sm text-neutral-600">
          Multi-Region Geo-Replication, Cross-Org Federation, Standalone Web &amp;
          Desktop Apps, and P6 StrataIQ Cloud Platform Integration.
        </p>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="Batch 8 Features">
        {FEATURES.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => switchFeature(item.key)}
            className={`rounded-md border px-3 py-2 text-sm font-medium ${
              selected === item.key
                ? "border-black bg-black text-white"
                : "border-neutral-300 bg-white text-neutral-800 hover:bg-neutral-100"
            }`}
          >
            {item.id}
          </button>
        ))}
      </nav>

      <section className="grid gap-4 rounded-lg border p-4 md:grid-cols-2">
        <div className="space-y-2">
          <h2 className="text-lg font-medium">
            {meta.id}: {meta.title}
          </h2>
          <p className="text-xs text-neutral-600">
            Primary: <code>{meta.endpoint}</code>
            <br />
            Alias: <code>{meta.alias}</code>
            <br />
            Target SLA: <strong>{meta.sla}</strong>
          </p>
        </div>
        <div className="space-y-2">
          <label className="block text-xs font-medium">
            Bearer JWT (HS256)
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste tenant bearer token"
              className="mt-1 w-full rounded border px-2 py-1 text-sm"
            />
          </label>
          <label className="block text-xs font-medium">
            Active Resource ID
            <input
              type="text"
              value={resourceId}
              onChange={(e) => setResourceId(e.target.value)}
              placeholder="Auto-filled on Create"
              className="mt-1 w-full rounded border px-2 py-1 text-sm"
            />
          </label>
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2 rounded-lg border p-4">
          <h3 className="text-sm font-semibold">1. Create Resource Payload</h3>
          <textarea
            rows={10}
            value={createJson}
            onChange={(e) => setCreateJson(e.target.value)}
            className="w-full rounded border p-2 font-mono text-xs"
          />
          <button
            type="button"
            disabled={loading}
            onClick={handleCreate}
            className="rounded bg-black px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            POST Create
          </button>
        </div>
        <div className="space-y-2 rounded-lg border p-4">
          <h3 className="text-sm font-semibold">
            2. Execute Domain Action (/{meta.actionPath})
          </h3>
          <textarea
            rows={10}
            value={actionJson}
            onChange={(e) => setActionJson(e.target.value)}
            className="w-full rounded border p-2 font-mono text-xs"
          />
          <button
            type="button"
            disabled={loading}
            onClick={handleAction}
            className="rounded bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            POST /{meta.actionPath}
          </button>
        </div>
      </section>

      <section className="space-y-2 rounded-lg border p-4">
        <h3 className="text-sm font-semibold">Live API Response</h3>
        <pre className="max-h-80 overflow-auto rounded bg-neutral-950 p-3 text-xs text-emerald-300">
          {output}
        </pre>
      </section>
    </main>
  );
}
