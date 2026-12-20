"use client";

import React, { useMemo, useState } from "react";

type FeatureKey = "f31" | "f32" | "f33" | "f34" | "f35";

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
    key: "f31",
    id: "R42-F31",
    title: "Air-Gapped Sovereign Docker/Helm Bundle",
    endpoint: "/api/v2/rj_deeptutor/air-gapped-sovereign-docker-helm-bundle",
    alias: "/api/v2/r42/f31/sovereign-deploy",
    sla: "<90s cold cluster boot",
    actionPath: "reconcile",
    sampleCreate: {
      cluster_name: "sovereign-eu-01",
      release_tag: "v2.4.0",
      air_gapped: true,
      registry_mirror: "registry.local:5000",
      images: ["registry.local:5000/deeptutor@sha256:abcdef0123456789"],
      replicas: 3,
    },
    sampleAction: {
      observed_replicas: 2,
      observed_release_tag: "v2.3.9",
      simulate_mirror_degraded: false,
    },
  },
  {
    key: "f32",
    id: "R42-F32",
    title: "Sandboxed Plugin & Marketplace Hook Runtime",
    endpoint: "/api/v2/rj_deeptutor/sandboxed-plugin-marketplace-hook-runtime",
    alias: "/api/v2/r42/f32/plugin-runtime",
    sla: "<20ms sandboxed hook cold-start",
    actionPath: "execute-hook",
    sampleCreate: {
      plugin_slug: "latex-citation-guard",
      version_semver: "1.2.0",
      capabilities: ["read:notes", "transform:markdown"],
      hooks: ["on_summary_render"],
      memory_limit_mb: 64,
    },
    sampleAction: {
      hook_name: "on_summary_render",
      required_capability: "transform:markdown",
      input_payload: { section: "theorem-1" },
      simulate_sandbox_degraded: false,
    },
  },
  {
    key: "f33",
    id: "R42-F33",
    title: "Full i18n, RTL & Regional Compliance Pack",
    endpoint: "/api/v2/rj_deeptutor/full-i18n-rtl-regional-compliance-pack",
    alias: "/api/v2/r42/f33/i18n-pack",
    sla: "<15KB gzipped per locale bundle",
    actionPath: "compile-bundle",
    sampleCreate: {
      locale: "ar-SA",
      region_policy: "GDPR",
      messages: {
        welcome: "مرحبا {student_name}",
        score_badge: "النتيجة: {score}",
      },
    },
    sampleAction: {
      simulate_i18n_degraded: false,
    },
  },
  {
    key: "f34",
    id: "R42-F34",
    title: "Offline-First Responsive PWA & Push Alerts",
    endpoint: "/api/v2/rj_deeptutor/offline-first-responsive-pwa-push-alerts",
    alias: "/api/v2/r42/f34/offline-pwa",
    sla: "Lighthouse PWA >=95",
    actionPath: "sync-queue",
    sampleCreate: {
      device_label: "ipad-pro-field-01",
      storage_backend: "opfs",
      push_enabled: true,
      sw_cache_version: "v4.2",
    },
    sampleAction: {
      mutations: [
        {
          client_seq: 1,
          op_type: "upsert",
          entity_key: "note:calculus-1",
          data: { title: "Integration by parts" },
        },
      ],
      simulate_network_offline: false,
    },
  },
  {
    key: "f35",
    id: "R42-F35",
    title: "Self-Optimizing Autonomous Domain Agent v2",
    endpoint: "/api/v2/rj_deeptutor/self-optimizing-autonomous-domain-agent-v2",
    alias: "/api/v2/r42/f35/autonomous-agent",
    sla: "<1.5s sandbox spin-up",
    actionPath: "execute-plan",
    sampleCreate: {
      agent_name: "stem-reflection-agent-v2",
      domain_scope: "physics_mechanics",
      max_steps: 5,
      reflection_threshold: 0.78,
      allowed_tools: ["sympy_solver", "rag_retriever"],
    },
    sampleAction: {
      objective: "Derive Lagrangian equations for double pendulum",
      requested_tools: ["sympy_solver"],
      simulate_evaluator_degraded: false,
    },
  },
];

export default function R42Batch7WorkspacePage() {
  const [selected, setSelected] = useState<FeatureKey>("f31");
  const [token, setToken] = useState("");
  const [resourceId, setResourceId] = useState("");
  const [createJson, setCreateJson] = useState(
    JSON.stringify(FEATURES[0].sampleCreate, null, 2)
  );
  const [actionJson, setActionJson] = useState(
    JSON.stringify(FEATURES[0].sampleAction, null, 2)
  );
  const [output, setOutput] = useState<string>("Ready.");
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
      if (data?.resource_id) {
        setResourceId(String(data.resource_id));
      }
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(`Request error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  };

  const handleAction = async () => {
    if (!resourceId.trim()) {
      setOutput("Create or enter a resource_id before running domain action.");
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

  const handleHealthAndLedger = async () => {
    setLoading(true);
    try {
      const [hRes, lRes] = await Promise.all([
        fetch(`${meta.endpoint}/healthz`, { credentials: "include",
        headers: authHeaders() }),
        fetch(`${meta.endpoint}/ledger`, { credentials: "include",
        headers: authHeaders() }),
      ]);
      const [health, ledger] = await Promise.all([hRes.json(), lRes.json()]);
      setOutput(JSON.stringify({ health, ledger }, null, 2));
    } catch (err) {
      setOutput(`Telemetry error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-1 border-b pb-4">
        <h1 className="text-2xl font-semibold">
          R42 Batch 7 Control Plane (F31–F35)
        </h1>
        <p className="text-sm text-neutral-600">
          Sovereign Air-Gapped Deployments, Sandboxed Plugin Runtime, i18n/RTL
          Compliance Packs, Offline-First PWA Sync, and Autonomous Domain Agent
          v2.
        </p>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="Batch 7 Features">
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
          <div className="flex gap-2">
            <button
              type="button"
              disabled={loading}
              onClick={handleCreate}
              className="rounded bg-black px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              POST Create
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={handleHealthAndLedger}
              className="rounded border px-3 py-1.5 text-xs font-medium"
            >
              Check Health &amp; Ledger
            </button>
          </div>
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
