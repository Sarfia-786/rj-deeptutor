"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f76" | "f77" | "f78" | "f79" | "f80";

interface FeatureConfig {
  key: FeatureKey;
  id: string;
  title: string;
  endpoint: string;
  defaultPayload: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f76",
    id: "R42-F76",
    title: "Independent Tauri Desktop Offline Tutor",
    endpoint: "/api/v2/r42/f76/tauri-offline",
    defaultPayload: {
      name: "Flight-Mode Offline Desktop Tutor",
      embedded_graph_engine: "sqlite-vec+kuzu",
      local_model_endpoint: "http://127.0.0.1:11434/v1",
      available_ram_gb: 16,
    },
  },
  {
    key: "f77",
    id: "R42-F77",
    title: "Self-Improving Curriculum & Exam Generator",
    endpoint: "/api/v2/r42/f77/exam-generator",
    defaultPayload: {
      name: "Linear Algebra Anti-Cheat Exam Generator",
      course_code: "MATH-201",
      anti_cheat_variants_enabled: true,
    },
  },
  {
    key: "f78",
    id: "R42-F78",
    title: "P6 StrataIQ + Portfolio GraphRAG Blueprint",
    endpoint: "/api/v2/r42/f78/strataiq-blueprint",
    defaultPayload: {
      name: "StrataIQ Portfolio Reasoning OS",
      connected_repos: ["R24", "R37", "R41", "R19", "R26", "R32"],
      global_rebac_enforced: true,
      e2ee_enabled: true,
    },
  },
  {
    key: "f79",
    id: "R42-F79",
    title: "Open-Weight AI Model Research",
    endpoint: "/api/v2/r42/f79/open-weight-models",
    defaultPayload: {
      name: "Commercial-Safe Open-Weight Model Matrix",
      default_tier: "balanced",
      enforce_commercial_safe_only: true,
    },
  },
  {
    key: "f80",
    id: "R42-F80",
    title: "Autonomous Natural-Language AI Execution",
    endpoint: "/api/v2/r42/f80/autonomous-nl-exec",
    defaultPayload: {
      name: "DeepTutor MCP Autonomous Execution Runtime",
      max_graph_extract_usd: 200.0,
      verify_symbolic_math_sympy: true,
      keypool_failover_enforced: true,
      require_hitl_approval: true,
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

export default function R42Batch16WorkspacePage() {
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
        <h1 className="text-2xl font-semibold">DeepTutor R42 Batch 16 Workspace (F76–F80 Final)</h1>
        <p className="text-sm text-gray-600">{statusMessage}</p>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="Batch 16 Features">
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
