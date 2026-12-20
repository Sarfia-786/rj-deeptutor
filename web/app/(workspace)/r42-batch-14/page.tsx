"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f66" | "f67" | "f68" | "f69" | "f70";

interface FeatureConfig {
  key: FeatureKey;
  code: string;
  title: string;
  endpoint: string;
  actionPath: string;
  actionLabel: string;
  defaultCreatePayload: Record<string, unknown>;
  defaultActionPayload: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f66",
    code: "R42-F66",
    title: "R22/R21 VoC-to-Feature Impact Graph",
    endpoint: "/api/v2/r42/f66/voc-impact",
    actionPath: "compute-impact",
    actionLabel: "Compute Impact",
    defaultCreatePayload: {
      name: "Enterprise VoC Impact",
      account_arr_registry: { "acct-1": 120000, "acct-2": 45000 },
      canonical_account_names: { "acct-1": "Acme Corp", "acct-2": "Beta LLC" },
    },
    defaultActionPayload: {
      signals: [
        {
          feature_key: "sso_saml",
          r22_theme: "enterprise_auth",
          r21_ticket_id: "T-101",
          r26_account_id: "acct-1",
          reported_account_name: "Acme Corporation",
          nps_detractor_weight: 1.5,
        },
      ],
    },
  },
  {
    key: "f67",
    code: "R42-F67",
    title: "R41 Open-Notebook Deep-Synthesis Hook",
    endpoint: "/api/v2/r42/f67/notebook-hook",
    actionPath: "synthesize-notebook",
    actionLabel: "Synthesize Notebook",
    defaultCreatePayload: {
      name: "Research Notebook Hook",
      allowed_notebook_roles: ["notebook_editor", "admin", "owner"],
      chunk_size_pages: 25,
    },
    defaultActionPayload: {
      notebook_id: "nb-research-01",
      sources: ["GraphRAG improves CausalReasoning in DeepTutor."],
      source_pages: 12,
    },
  },
  {
    key: "f68",
    code: "R42-F68",
    title: "Sovereign Air-Gapped Local GraphRAG",
    endpoint: "/api/v2/r42/f68/airgap",
    actionPath: "query-local",
    actionLabel: "Query Air-Gap",
    defaultCreatePayload: {
      name: "On-Prem vLLM + PG-AGE",
      local_llm_endpoint: "http://localhost:8000/v1",
      graph_backend: "postgres_age",
      model_param_b: 7.0,
    },
    defaultActionPayload: {
      prompt: "Summarize local defense compliance policy",
      expected_schema_keys: ["answer", "citations", "confidence"],
    },
  },
  {
    key: "f69",
    code: "R42-F69",
    title: "Classroom Roster, LTI 1.3 & LMS Sync",
    endpoint: "/api/v2/r42/f69/lti-sync",
    actionPath: "sync-gradebook",
    actionLabel: "Sync Gradebook",
    defaultCreatePayload: {
      name: "Canvas University LTI 1.3",
      lms_provider: "canvas",
      issuer: "https://canvas.instructure.com",
      deployment_id: "dep-1",
      ferpa_hash_student_ids: true,
    },
    defaultActionPayload: {
      idempotency_key: "grade-sync-1",
      lti_claims: {
        iss: "https://canvas.instructure.com",
        aud: "deeptutor-client",
        nonce: "n-123",
        deployment_id: "dep-1",
        message_type: "LtiResourceLinkRequest",
      },
      student_id: "stu-9001",
      score: 94.5,
      simulate_lms_outage: false,
    },
  },
  {
    key: "f70",
    code: "R42-F70",
    title: "Per-Node/Edge & Query-Token Metering",
    endpoint: "/api/v2/r42/f70/metering",
    actionPath: "meter-query",
    actionLabel: "Meter Query",
    defaultCreatePayload: {
      name: "GraphRAG Usage Meter",
      token_budget_cap: 8000,
      micro_usd_per_node: 2,
      micro_usd_per_edge: 1,
      micro_usd_per_1k_tokens: 500,
    },
    defaultActionPayload: {
      query_id: "q-1001",
      nodes_traversed: 40,
      edges_traversed: 85,
      requested_tokens: 2400,
      enforce_hard_cap: false,
    },
  },
];

interface ResourceItem {
  resource_id: string;
  version: number;
  status: string;
  payload: Record<string, unknown>;
}

export default function R42Batch14WorkspacePage() {
  const [activeKey, setActiveKey] = useState<FeatureKey>("f66");
  const [items, setItems] = useState<ResourceItem[]>([]);
  const [output, setOutput] = useState<string>("");
  const [error, setError] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);

  const feature = FEATURES.find((f) => f.key === activeKey) ?? FEATURES[0];

  const loadItems = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await fetch(feature.endpoint, {
        method: "GET",
        credentials: "include",
        headers: { Accept: "application/json" },
      });
      if (!res.ok) {
        throw new Error(`GET ${feature.endpoint} failed (${res.status})`);
      }
      const data = (await res.json()) as ResourceItem[];
      setItems(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load resources");
    } finally {
      setLoading(false);
    }
  }, [feature.endpoint]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const handleCreate = async () => {
    setError("");
    try {
      const res = await fetch(feature.endpoint, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": `ui-${feature.key}-${Date.now()}`,
        },
        body: JSON.stringify(feature.defaultCreatePayload),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(JSON.stringify(body));
      }
      setOutput(JSON.stringify(body, null, 2));
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    }
  };

  const handleAction = async (resourceId: string) => {
    setError("");
    try {
      const res = await fetch(`${feature.endpoint}/${resourceId}/${feature.actionPath}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(feature.defaultActionPayload),
      });
      const body = await res.json();
      if (!res.ok) {
        throw new Error(JSON.stringify(body));
      }
      setOutput(JSON.stringify(body, null, 2));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    }
  };

  const handleDelete = async (resourceId: string) => {
    setError("");
    try {
      const res = await fetch(`${feature.endpoint}/${resourceId}`, {
        method: "DELETE",
        credentials: "include",
      });
      if (!res.ok) {
        throw new Error(`DELETE failed (${res.status})`);
      }
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  };

  return (
    <main className="p-6 max-w-6xl mx-auto space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold">DeepTutor R42 Batch 14 Workspace (F66–F70)</h1>
        <p className="text-sm text-gray-600">
          Authenticated CRUD & domain console for VoC Impact Graph, Notebook Hook, Air-Gapped GraphRAG, LTI 1.3 Sync, and Query Metering.
        </p>
      </header>

      <nav className="flex flex-wrap gap-2">
        {FEATURES.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setActiveKey(f.key)}
            className={`px-3 py-1.5 rounded border text-sm ${
              f.key === activeKey ? "bg-black text-white" : "bg-white text-gray-800"
            }`}
          >
            {f.code}: {f.title}
          </button>
        ))}
      </nav>

      <section className="border rounded p-4 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-medium">
            {feature.code} — {feature.title}
          </h2>
          <button
            type="button"
            onClick={() => void handleCreate()}
            className="px-3 py-1.5 rounded bg-blue-600 text-white text-sm"
          >
            Create Default {feature.code}
          </button>
        </div>

        {error && <div className="p-3 rounded bg-red-50 text-red-700 text-sm">{error}</div>}
        {loading && <p className="text-sm text-gray-500">Loading...</p>}

        <ul className="divide-y">
          {items.map((item) => (
            <li key={item.resource_id} className="py-3 flex items-center justify-between gap-4">
              <div>
                <div className="font-mono text-sm">{item.resource_id}</div>
                <div className="text-xs text-gray-500">
                  v{item.version} · {item.status} · {String(item.payload?.name ?? "")}
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void handleAction(item.resource_id)}
                  className="px-2.5 py-1 rounded bg-emerald-600 text-white text-xs"
                >
                  {feature.actionLabel}
                </button>
                <button
                  type="button"
                  onClick={() => void handleDelete(item.resource_id)}
                  className="px-2.5 py-1 rounded bg-red-600 text-white text-xs"
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>

        {output && (
          <pre className="p-3 rounded bg-gray-900 text-green-300 text-xs overflow-auto max-h-80">
            {output}
          </pre>
        )}
      </section>
    </main>
  );
}
