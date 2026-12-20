"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f11" | "f12" | "f13" | "f14" | "f15";

interface FeatureConfig {
  key: FeatureKey;
  id: string;
  label: string;
  endpoint: string;
  defaultPayload: string;
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f11",
    id: "R42-F11",
    label: "R07 Telemetry & SLO Hook",
    endpoint: "/api/v2/rj_deeptutor/r07-telemetry-error-usage-metering-hook",
    defaultPayload: JSON.stringify(
      {
        service_name: "deeptutor-rag-api",
        window_minutes: 5,
        p99_latency_ms: 145.0,
        slo_p99_budget_ms: 250.0,
        error_count: 0,
        cost_anomaly_ratio: 1.0,
        base_sample_rate: 0.1,
      },
      null,
      2,
    ),
  },
  {
    key: "f12",
    id: "R42-F12",
    label: "Typed MCP Gateway",
    endpoint: "/api/v2/rj_deeptutor/typed-mcp-server-tool-schema-contract",
    defaultPayload: JSON.stringify(
      {
        tool_name: "graph.upsert_node",
        schema_version: "1.0.0",
        risk_tier: "mutating",
        arguments: { graph_id: "kg-1", node: "calculus" },
        required_keys: ["graph_id", "node"],
      },
      null,
      2,
    ),
  },
  {
    key: "f13",
    id: "R42-F13",
    label: "R03 Workflow Bridge",
    endpoint: "/api/v2/rj_deeptutor/r03-cloudevents-durable-workflow-bridge",
    defaultPayload: JSON.stringify(
      {
        workflow_name: "assignment-grading-bus",
        target_webhook_url: "https://n8n.internal/webhook/grade",
        steps: [
          { step_id: "fetch", action: "lti.pull_submission", depends_on: [] },
          { step_id: "verify", action: "sympy.verify_steps", depends_on: ["fetch"] },
        ],
      },
      null,
      2,
    ),
  },
  {
    key: "f14",
    id: "R42-F14",
    label: "R24 Hybrid Search Adapter",
    endpoint: "/api/v2/rj_deeptutor/r24-hybrid-lexical-vector-search-adapter",
    defaultPayload: JSON.stringify(
      {
        index_name: "curriculum-hybrid-v1",
        checkpoint_seq: 42,
        lexical_weight: 0.5,
        rrf_k: 60,
        hits: [
          { doc_id: "doc:gauss", bm25_rank: 1, ann_rank: 3 },
          { doc_id: "doc:stokes", bm25_rank: 2, ann_rank: 1 },
        ],
      },
      null,
      2,
    ),
  },
  {
    key: "f15",
    id: "R42-F15",
    label: "Contract & Load CI Suite",
    endpoint: "/api/v2/rj_deeptutor/automated-contract-load-regression-ci-suite",
    defaultPayload: JSON.stringify(
      {
        pipeline_name: "r42-nightly-regression",
        baseline_schema_sha256: "aaaaaaaaaaaaaaaa1111111111111111",
        current_schema_sha256: "aaaaaaaaaaaaaaaa1111111111111111",
        idor_checks_passed: 25,
        idor_checks_total: 25,
        p95_load_ms: 38.5,
      },
      null,
      2,
    ),
  },
];

interface ResourceItem {
  resource_id: string;
  tenant_id: string;
  version: number;
  status: string;
  [key: string]: unknown;
}

export default function R42Batch3WorkspacePage() {
  const [selectedKey, setSelectedKey] = useState<FeatureKey>("f11");
  const [authToken, setAuthToken] = useState<string>("");
  const [payloadText, setPayloadText] = useState<string>(FEATURES[0].defaultPayload);
  const [items, setItems] = useState<ResourceItem[]>([]);
  const [ledger, setLedger] = useState<Record<string, unknown> | null>(null);
  const [statusMessage, setStatusMessage] = useState<string>("Ready");
  const [busy, setBusy] = useState<boolean>(false);

  const activeFeature = FEATURES.find((f) => f.key === selectedKey) ?? FEATURES[0];

  const authHeaders = useCallback(
    (extra: Record<string, string> = {}): Record<string, string> => {
      const headers: Record<string, string> = { "Content-Type": "application/json", ...extra };
      if (authToken.trim()) {
        headers.Authorization = `Bearer ${authToken.trim()}`;
      }
      return headers;
    },
    [authToken],
  );

  const refreshData = useCallback(async () => {
    setBusy(true);
    try {
      const [listRes, ledgerRes] = await Promise.all([
        fetch(activeFeature.endpoint, { method: "GET", credentials: "include", headers: authHeaders() }),
        fetch(`${activeFeature.endpoint}/ledger`, { method: "GET", credentials: "include", headers: authHeaders() }),
      ]);
      if (!listRes.ok) {
        setStatusMessage(`Load failed (${listRes.status})`);
        return;
      }
      const listData = (await listRes.json()) as ResourceItem[];
      setItems(listData);
      if (ledgerRes.ok) {
        setLedger((await ledgerRes.json()) as Record<string, unknown>);
      }
      setStatusMessage(`Loaded ${listData.length} ${activeFeature.id} resource(s).`);
    } catch (err) {
      setStatusMessage(`Network error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  }, [activeFeature, authHeaders]);

  useEffect(() => {
    setPayloadText(activeFeature.defaultPayload);
  }, [activeFeature]);

  const handleCreate = async () => {
    setBusy(true);
    try {
      const idempotencyKey = `${activeFeature.key}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await fetch(activeFeature.endpoint, {
        method: "POST",
        credentials: "include",
        headers: authHeaders({ "Idempotency-Key": idempotencyKey }),
        body: payloadText,
      });
      const body = await res.json();
      if (!res.ok) {
        setStatusMessage(`Create rejected (${res.status}): ${JSON.stringify(body)}`);
        return;
      }
      setStatusMessage(`Created ${body.resource_id} (v${body.version})`);
      await refreshData();
    } catch (err) {
      setStatusMessage(`Create error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleBumpVersion = async (item: ResourceItem) => {
    setBusy(true);
    try {
      const res = await fetch(`${activeFeature.endpoint}/${encodeURIComponent(item.resource_id)}`, {
        method: "PUT",
        credentials: "include",
        headers: authHeaders(),
        body: JSON.stringify({ expected_version: item.version }),
      });
      const body = await res.json();
      if (!res.ok) {
        setStatusMessage(`Update rejected (${res.status}): ${JSON.stringify(body)}`);
        return;
      }
      setStatusMessage(`Updated ${item.resource_id} to v${body.version}`);
      await refreshData();
    } catch (err) {
      setStatusMessage(`Update error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (resourceId: string) => {
    setBusy(true);
    try {
      const res = await fetch(`${activeFeature.endpoint}/${encodeURIComponent(resourceId)}`, {
        method: "DELETE",
        credentials: "include",
        headers: authHeaders(),
      });
      const body = await res.json();
      if (!res.ok) {
        setStatusMessage(`Delete rejected (${res.status}): ${JSON.stringify(body)}`);
        return;
      }
      setStatusMessage(`Soft-deleted ${resourceId} (ledger_refunded=${String(body.ledger_refunded)})`);
      await refreshData();
    } catch (err) {
      setStatusMessage(`Delete error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b pb-4">
        <div>
          <h1 className="text-2xl font-semibold">R42 Batch 3 Production Control Plane (F11–F15)</h1>
          <p className="text-sm text-neutral-500">
            Telemetry SLO, Typed MCP Gateway, CloudEvents Workflow Bridge, Hybrid Search, and CI Quality Suite.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            aria-label="Bearer Token"
            type="password"
            value={authToken}
            onChange={(e) => setAuthToken(e.target.value)}
            placeholder="Optional Bearer JWT (or dt_token cookie)"
            className="w-72 rounded border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void refreshData()}
            className="rounded bg-black px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="R42 Batch 3 Features">
        {FEATURES.map((feat) => (
          <button
            key={feat.key}
            type="button"
            onClick={() => setSelectedKey(feat.key)}
            className={`rounded border px-3 py-1.5 text-sm font-medium ${
              feat.key === selectedKey ? "bg-blue-600 text-white" : "bg-white text-neutral-800"
            }`}
          >
            {feat.id}: {feat.label}
          </button>
        ))}
      </nav>

      <section className="grid gap-6 md:grid-cols-2">
        <div className="space-y-3 rounded border p-4">
          <h2 className="font-medium">
            Create {activeFeature.id} Resource ({activeFeature.endpoint})
          </h2>
          <textarea
            aria-label="Resource JSON Payload"
            rows={12}
            value={payloadText}
            onChange={(e) => setPayloadText(e.target.value)}
            className="w-full rounded border p-2 font-mono text-xs"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleCreate()}
            className="rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            Create Resource
          </button>
          <p className="text-xs text-neutral-600" role="status">
            {statusMessage}
          </p>
        </div>

        <div className="space-y-3 rounded border p-4">
          <h2 className="font-medium">Active Tenant Resources &amp; Immutable Usage Ledger</h2>
          {ledger && (
            <pre className="overflow-x-auto rounded bg-neutral-100 p-2 text-xs">
              {JSON.stringify(ledger, null, 2)}
            </pre>
          )}
          <ul className="space-y-2">
            {items.map((item) => (
              <li
                key={item.resource_id}
                className="flex items-center justify-between gap-2 rounded border p-2 text-xs"
              >
                <div>
                  <div className="font-mono font-semibold">{item.resource_id}</div>
                  <div className="text-neutral-500">
                    v{item.version} · {item.status} · tenant={item.tenant_id}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleBumpVersion(item)}
                    className="rounded border px-2 py-1 hover:bg-neutral-100"
                  >
                    Update
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleDelete(item.resource_id)}
                    className="rounded border border-red-300 px-2 py-1 text-red-700 hover:bg-red-50"
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
            {items.length === 0 && (
              <li className="text-xs text-neutral-500">No active resources loaded yet.</li>
            )}
          </ul>
        </div>
      </section>
    </main>
  );
}
