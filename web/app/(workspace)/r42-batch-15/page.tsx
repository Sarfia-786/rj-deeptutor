"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f71" | "f72" | "f73" | "f74" | "f75";

interface FeatureConfig {
  key: FeatureKey;
  id: string;
  title: string;
  endpoint: string;
  defaultPayload: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f71",
    id: "R42-F71",
    title: "Automated Knowledge-Decay & Contradiction",
    endpoint: "/api/v2/r42/f71/knowledge-decay",
    defaultPayload: {
      name: "Enterprise Policy Decay Guard",
      max_age_days: 90,
      require_newer_source_cite: true,
    },
  },
  {
    key: "f72",
    id: "R42-F72",
    title: "Voice-Driven Socratic STEM Tutor Mode",
    endpoint: "/api/v2/r42/f72/voice-tutor",
    defaultPayload: {
      name: "Multilingual Socratic Voice Tutor",
      default_locale: "en-US",
      no_spoil_enabled: true,
      audit_log_enabled: true,
    },
  },
  {
    key: "f73",
    id: "R42-F73",
    title: "E2EE Confidential Legal/M&A Graph Vault",
    endpoint: "/api/v2/r42/f73/e2ee-vault",
    defaultPayload: {
      name: "Confidential Deal Vault",
      cipher_suite: "AES-256-GCM",
      blind_index_enabled: true,
    },
  },
  {
    key: "f74",
    id: "R42-F74",
    title: "Live CDC Graph Sync from R26/R21/Notion",
    endpoint: "/api/v2/r42/f74/cdc-sync",
    defaultPayload: {
      name: "R26/R21/Notion CDC Pipeline",
      allowed_sources: ["r26", "r21", "notion"],
      burst_threshold: 20,
    },
  },
  {
    key: "f75",
    id: "R42-F75",
    title: "Independent Web Application",
    endpoint: "/api/v2/r42/f75/standalone-saas",
    defaultPayload: {
      name: "Standalone DeepTutor SaaS Workspace",
      sso_protocol: "oidc",
      ferpa_enabled: true,
      soc2_enabled: true,
      vector_store: "pgvector",
      graph_engine: "neo4j_age",
    },
  },
];

interface StoredResource {
  resource_id: string;
  tenant_id: string;
  actor_id: string;
  version: number;
  status: string;
  payload: Record<string, unknown>;
}

export default function R42Batch15WorkspacePage() {
  const [selected, setSelected] = useState<FeatureConfig>(FEATURES[0]);
  const [items, setItems] = useState<StoredResource[]>([]);
  const [payloadText, setPayloadText] = useState<string>(
    JSON.stringify(FEATURES[0].defaultPayload, null, 2)
  );
  const [statusMessage, setStatusMessage] = useState<string>("Ready");
  const [loading, setLoading] = useState<boolean>(false);

  const loadItems = useCallback(async (feature: FeatureConfig) => {
    setLoading(true);
    try {
      const resp = await fetch(feature.endpoint, {
        method: "GET",
        credentials: "include",
        headers: { Accept: "application/json" },
      });
      if (!resp.ok) {
        setStatusMessage(`Load failed (${resp.status})`);
        setItems([]);
        return;
      }
      const data = (await resp.json()) as StoredResource[];
      setItems(Array.isArray(data) ? data : []);
      setStatusMessage(`Loaded ${Array.isArray(data) ? data.length : 0} active ${feature.id} records`);
    } catch (err) {
      setStatusMessage(`Network error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setPayloadText(JSON.stringify(selected.defaultPayload, null, 2));
    void loadItems(selected);
  }, [selected, loadItems]);

  const handleCreate = async () => {
    setLoading(true);
    try {
      const body = JSON.parse(payloadText);
      const resp = await fetch(selected.endpoint, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": `${selected.key}-${Date.now()}`,
        },
        body: JSON.stringify(body),
      });
      if (!resp.ok) {
        setStatusMessage(`Create failed (${resp.status})`);
        return;
      }
      setStatusMessage(`Created ${selected.id} resource`);
      await loadItems(selected);
    } catch (err) {
      setStatusMessage(`Invalid payload or error: ${String(err)}`);
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (resourceId: string) => {
    setLoading(true);
    try {
      const resp = await fetch(`${selected.endpoint}/${encodeURIComponent(resourceId)}`, {
        method: "DELETE",
        credentials: "include",
      });
      if (!resp.ok) {
        setStatusMessage(`Delete failed (${resp.status})`);
        return;
      }
      setStatusMessage(`Soft-deleted ${resourceId}`);
      await loadItems(selected);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="mx-auto max-w-5xl p-6 space-y-6">
      <header className="border-b pb-4">
        <h1 className="text-2xl font-semibold">DeepTutor R42 Batch 15 Workspace (F71–F75)</h1>
        <p className="text-sm text-gray-600">{statusMessage}</p>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="Batch 15 Features">
        {FEATURES.map((feat) => (
          <button
            key={feat.key}
            type="button"
            onClick={() => setSelected(feat)}
            className={`rounded px-3 py-1.5 text-sm font-medium border ${
              selected.key === feat.key
                ? "bg-blue-600 text-white border-blue-600"
                : "bg-white text-gray-800 border-gray-300"
            }`}
          >
            {feat.id}
          </button>
        ))}
      </nav>

      <section className="rounded border p-4 space-y-3">
        <h2 className="text-lg font-medium">
          {selected.id}: {selected.title}
        </h2>
        <textarea
          className="w-full h-40 rounded border p-2 font-mono text-xs"
          value={payloadText}
          onChange={(e) => setPayloadText(e.target.value)}
        />
        <div className="flex gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void handleCreate()}
            className="rounded bg-blue-600 px-4 py-2 text-sm text-white disabled:opacity-50"
          >
            Create Resource
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadItems(selected)}
            className="rounded border px-4 py-2 text-sm disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
      </section>

      <section className="rounded border p-4 space-y-2">
        <h3 className="text-base font-medium">Active Tenant Resources ({items.length})</h3>
        {items.length === 0 ? (
          <p className="text-sm text-gray-500">No active resources found.</p>
        ) : (
          <ul className="divide-y">
            {items.map((item) => (
              <li key={item.resource_id} className="flex items-center justify-between py-2">
                <div>
                  <div className="font-mono text-sm">{item.resource_id}</div>
                  <div className="text-xs text-gray-500">
                    v{item.version} · {item.status} · {String(item.payload?.name ?? "")}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleDelete(item.resource_id)}
                  className="rounded border border-red-300 px-3 py-1 text-xs text-red-700"
                >
                  Delete
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}
