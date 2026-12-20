"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f16" | "f17" | "f18" | "f19" | "f20";

interface DomainActionConfig {
  label: string;
  credentials: "include",
        method: "GET" | "POST";
  suffix: string;
  body?: Record<string, unknown>;
}

interface FeatureConfig {
  key: FeatureKey;
  id: string;
  label: string;
  endpoint: string;
  defaultPayload: string;
  domainActions: DomainActionConfig[];
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f16",
    id: "R42-F16",
    label: "Frozen v1.0 OpenAPI/gRPC SDKs",
    endpoint: "/api/v2/rj_deeptutor/frozen-v1-0-openapi-grpc-typed-client-sdks",
    defaultPayload: JSON.stringify(
      {
        package_name: "deeptutor-sdk",
        sdk_version: "1.0.0",
        endpoints: [
          {
            path: "/api/v2/mastery",
            credentials: "include",
        method: "GET",
            request_fields: {},
            response_fields: { mastery_score: "float", topic: "string" },
          },
        ],
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Generate TypeScript SDK",
        credentials: "include",
        method: "POST",
        suffix: "/codegen",
        body: { target_language: "typescript", simulate_codegen_degraded: false },
      },
      {
        label: "Generate Proto3 Stub",
        credentials: "include",
        method: "POST",
        suffix: "/codegen",
        body: { target_language: "proto3", simulate_codegen_degraded: false },
      },
      {
        label: "Verify Compat Diff",
        credentials: "include",
        method: "POST",
        suffix: "/verify-compat",
        body: {
          proposed_endpoints: [
            {
              path: "/api/v2/mastery",
              credentials: "include",
        method: "GET",
              request_fields: {},
              response_fields: { mastery_score: "float", topic: "string" },
            },
          ],
        },
      },
    ],
  },
  {
    key: "f17",
    id: "R42-F17",
    label: "Postgres Partitioning & Backup",
    endpoint: "/api/v2/rj_deeptutor/postgres-object-store-partitioning-backup",
    defaultPayload: JSON.stringify(
      {
        table_name: "tutor_events",
        hash_buckets: 16,
        retention_days: 365,
        object_store_bucket: "deeptutor-backups-prod",
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Route Partition & DDL",
        credentials: "include",
        method: "POST",
        suffix: "/route-partition",
        body: { record_epoch: 1767225600, simulate_primary_degraded: false },
      },
      {
        label: "Create Backup Snapshot",
        credentials: "include",
        method: "POST",
        suffix: "/backup",
        body: {
          partition_name: "tutor_events_p_h000_y2026_m01",
          row_count: 150000,
          sample_row_hashes: ["abc123", "def456"],
        },
      },
    ],
  },
  {
    key: "f18",
    id: "R42-F18",
    label: "R08 Zero-Knowledge E2EE Vault",
    endpoint: "/api/v2/rj_deeptutor/r08-zero-knowledge-e2ee-sensitive-vault-mode",
    defaultPayload: JSON.stringify(
      {
        vault_name: "ferpa-sensitive-vault",
        key_version: 1,
        rebac_edges: [
          { parent: "org:univ", child: "role:counselor" },
          { parent: "role:counselor", child: "vault:ferpa" },
        ],
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Seal Secret (AES-256-GCM)",
        credentials: "include",
        method: "POST",
        suffix: "/seal",
        body: {
          plaintext: "Confidential student accommodation record",
          client_passphrase: "correct-horse-battery-staple",
          aad_context: "ferpa-2026",
        },
      },
      {
        label: "Cached ReBAC Check",
        credentials: "include",
        method: "POST",
        suffix: "/rebac-check",
        body: { subject: "org:univ", object_id: "vault:ferpa", simulate_outage: false },
      },
    ],
  },
  {
    key: "f19",
    id: "R42-F19",
    label: "Zero-Friction Importer & Templates",
    endpoint: "/api/v2/rj_deeptutor/zero-friction-importer-interactive-templates",
    defaultPayload: JSON.stringify(
      {
        workspace_name: "Calculus Fall 2026",
        template_id: "stem_syllabus_v1",
        initial_stage: "welcome",
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Import CSV Preview",
        credentials: "include",
        method: "POST",
        suffix: "/import-preview",
        body: {
          source_format: "csv",
          raw_content: "topic,week\nLimits,1\nDerivatives,2\nLimits,1",
          simulate_parser_degraded: false,
        },
      },
      {
        label: "Apply STEM Template",
        credentials: "include",
        method: "POST",
        suffix: "/apply-template",
        body: { template_id: "stem_syllabus_v1" },
      },
    ],
  },
  {
    key: "f20",
    id: "R42-F20",
    label: "Stripe/Usage Metering & Billing",
    endpoint: "/api/v2/rj_deeptutor/stripe-usage-metering-self-serve-billing",
    defaultPayload: JSON.stringify(
      {
        plan_tier: "pro",
        monthly_unit_quota: 50000,
        stripe_customer_id: "cus_deeptutor_001",
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Meter Usage Event",
        credentials: "include",
        method: "POST",
        suffix: "/meter",
        body: {
          event_key: "ui-meter-evt-1",
          metric_name: "tutor_tokens",
          window_bucket: "2026-12",
          quantity: 500,
        },
      },
      {
        label: "Cached Entitlement Check",
        credentials: "include",
        method: "POST",
        suffix: "/entitlement-check",
        body: {
          metric_name: "tutor_tokens",
          window_bucket: "2026-12",
          requested_units: 100,
          simulate_billing_outage: false,
        },
      },
    ],
  },
];

interface ResourceItem {
  resource_id: string;
  tenant_id: string;
  version: number;
  status: string;
  [key: string]: unknown;
}

export default function R42Batch4WorkspacePage() {
  const [selectedKey, setSelectedKey] = useState<FeatureKey>("f16");
  const [authToken, setAuthToken] = useState<string>("");
  const [authMode, setAuthMode] = useState<"bearer" | "apikey">("bearer");
  const [payloadText, setPayloadText] = useState<string>(FEATURES[0].defaultPayload);
  const [items, setItems] = useState<ResourceItem[]>([]);
  const [ledger, setLedger] = useState<Record<string, unknown> | null>(null);
  const [domainResult, setDomainResult] = useState<Record<string, unknown> | null>(null);
  const [statusMessage, setStatusMessage] = useState<string>("Ready.");
  const [busy, setBusy] = useState<boolean>(false);

  const activeFeature = FEATURES.find((f) => f.key === selectedKey) ?? FEATURES[0];

  useEffect(() => {
    setPayloadText(activeFeature.defaultPayload);
    setDomainResult(null);
  }, [activeFeature]);

  const buildHeaders = useCallback(
    (extra?: Record<string, string>): HeadersInit => {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...extra,
      };
      if (authToken.trim()) {
        if (authMode === "bearer") {
          headers.Authorization = `Bearer ${authToken.trim()}`;
        } else {
          headers["X-API-Key"] = authToken.trim();
        }
      }
      return headers;
    },
    [authMode, authToken],
  );

  const refreshData = useCallback(async () => {
    if (!authToken.trim()) {
      setStatusMessage("Enter a verified Bearer JWT or API key to load tenant resources.");
      return;
    }
    setBusy(true);
    try {
      const [listRes, ledgerRes] = await Promise.all([
        fetch(activeFeature.endpoint, { headers: buildHeaders() }),
        fetch(`${activeFeature.endpoint}/ledger`, { headers: buildHeaders() }),
      ]);
      if (!listRes.ok) {
        setStatusMessage(`List failed (${listRes.status}): ${await listRes.text()}`);
        return;
      }
      setItems((await listRes.json()) as ResourceItem[]);
      if (ledgerRes.ok) {
        setLedger((await ledgerRes.json()) as Record<string, unknown>);
      }
      setStatusMessage(`Loaded ${activeFeature.id} resources.`);
    } catch (err) {
      setStatusMessage(`Network error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  }, [activeFeature.endpoint, activeFeature.id, authToken, buildHeaders]);

  const handleCreate = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(payloadText);
      const idempotencyKey = `ui-${activeFeature.key}-${Date.now()}`;
      const res = await fetch(activeFeature.endpoint, {
        credentials: "include",
        method: "POST",
        headers: buildHeaders({ "Idempotency-Key": idempotencyKey }),
        body: JSON.stringify(parsed),
      });
      const text = await res.text();
      if (!res.ok) {
        setStatusMessage(`Create failed (${res.status}): ${text}`);
        return;
      }
      setStatusMessage(`Created ${activeFeature.id} resource (${res.status}).`);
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
      const res = await fetch(`${activeFeature.endpoint}/${item.resource_id}`, {
        credentials: "include",
        method: "PUT",
        headers: buildHeaders(),
        body: JSON.stringify({ expected_version: item.version }),
      });
      if (!res.ok) {
        setStatusMessage(`Update failed (${res.status}): ${await res.text()}`);
        return;
      }
      setStatusMessage(`Updated ${item.resource_id} to v${item.version + 1}.`);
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
      const res = await fetch(`${activeFeature.endpoint}/${resourceId}`, {
        credentials: "include",
        method: "DELETE",
        headers: buildHeaders(),
      });
      if (!res.ok) {
        setStatusMessage(`Delete failed (${res.status}): ${await res.text()}`);
        return;
      }
      setStatusMessage(`Soft-deleted ${resourceId}.`);
      await refreshData();
    } catch (err) {
      setStatusMessage(`Delete error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleDomainAction = async (resourceId: string, action: DomainActionConfig) => {
    setBusy(true);
    try {
      const res = await fetch(`${activeFeature.endpoint}/${resourceId}${action.suffix}`, {
        credentials: "include",
        method: action.method,
        headers: buildHeaders(),
        ...(action.method === "POST" ? { body: JSON.stringify(action.body ?? {}) } : {}),
      });
      const text = await res.text();
      let parsed: Record<string, unknown>;
      try {
        parsed = JSON.parse(text) as Record<string, unknown>;
      } catch {
        parsed = { raw: text };
      }
      setDomainResult({
        action: action.label,
        status: res.status,
        resource_id: resourceId,
        response: parsed,
      });
      setStatusMessage(`${action.label} completed (${res.status}).`);
    } catch (err) {
      setStatusMessage(`${action.label} error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="flex flex-col gap-2 border-b pb-4">
        <h1 className="text-2xl font-semibold">R42 Batch 4 Control Plane (F16-F20)</h1>
        <p className="text-sm text-neutral-600">
          Live SQLite-backed CRUD, domain actions (SDK codegen/compat, Postgres partition/backup,
          AES-256-GCM E2EE vault, zero-friction importer, Stripe usage metering), and verified
          DeepTutor auth.
        </p>
        <div className="flex flex-wrap items-center gap-2 pt-2">
          <select
            aria-label="Auth mode"
            value={authMode}
            onChange={(e) => setAuthMode(e.target.value as "bearer" | "apikey")}
            className="rounded border px-2 py-1 text-sm"
          >
            <option value="bearer">Authorization: Bearer JWT</option>
            <option value="apikey">X-API-Key</option>
          </select>
          <input
            type="password"
            aria-label="Verified credential"
            placeholder="Paste verified JWT or API key"
            value={authToken}
            onChange={(e) => setAuthToken(e.target.value)}
            className="min-w-[280px] flex-1 rounded border px-3 py-1 text-sm"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void refreshData()}
            className="rounded bg-black px-3 py-1 text-sm text-white disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
      </header>

      <nav className="flex flex-wrap gap-2" aria-label="R42 Batch 4 Features">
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
          <ul className="space-y-3">
            {items.map((item) => (
              <li key={item.resource_id} className="space-y-2 rounded border p-3 text-xs">
                <div className="flex items-center justify-between gap-2">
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
                </div>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {activeFeature.domainActions.map((action) => (
                    <button
                      key={action.label}
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDomainAction(item.resource_id, action)}
                      className="rounded bg-indigo-50 px-2 py-1 text-indigo-800 hover:bg-indigo-100 disabled:opacity-50"
                    >
                      {action.label}
                    </button>
                  ))}
                </div>
              </li>
            ))}
            {items.length === 0 && (
              <li className="text-xs text-neutral-500">No active resources loaded yet.</li>
            )}
          </ul>
          {domainResult && (
            <div className="space-y-1 pt-2">
              <h3 className="text-xs font-semibold text-indigo-700">Domain Action Output</h3>
              <pre className="max-h-60 overflow-auto rounded bg-neutral-900 p-2 text-xs text-emerald-300">
                {JSON.stringify(domainResult, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}
