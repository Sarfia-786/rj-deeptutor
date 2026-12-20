"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f06" | "f07" | "f08" | "f09" | "f10";

interface DomainActionConfig {
  label: string;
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
    key: "f06",
    id: "R42-F06",
    label: "Temporal KG Versioning",
    endpoint: "/api/v2/rj_deeptutor/temporal-knowledge-graph-versioning",
    defaultPayload: JSON.stringify(
      {
        graph_id: "kg-calculus-2026",
        valid_from_epoch: 1735689600,
        valid_to_epoch: 1767225600,
        rrf_k: 60,
        candidates: [
          {
            node_id: "node:limits",
            lexical_rank: 1,
            vector_rank: 2,
            bit_index: 0,
            tags: ["calculus", "core"],
            estimated_bytes: 2048,
          },
          {
            node_id: "node:derivatives",
            lexical_rank: 2,
            vector_rank: 1,
            bit_index: 1,
            tags: ["calculus"],
            estimated_bytes: 2048,
          },
        ],
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Query Bitmap + Pushdown",
        method: "POST",
        suffix: "/query",
        body: {
          as_of_epoch: 1750000000,
          allowed_bitmask: 3,
          required_tag: "calculus",
          cursor: 0,
          limit: 10,
          simulate_pool_degraded: false,
        },
      },
      {
        label: "SES-2 Lexical Fallback",
        method: "POST",
        suffix: "/query",
        body: {
          as_of_epoch: 1750000000,
          allowed_bitmask: 3,
          simulate_pool_degraded: true,
        },
      },
      {
        label: "Version History",
        method: "GET",
        suffix: "/versions",
      },
    ],
  },
  {
    key: "f07",
    id: "R42-F07",
    label: "Socratic Voice Tutoring Loop",
    endpoint: "/api/v2/rj_deeptutor/r10-r02-socratic-voice-tutoring-loop",
    defaultPayload: JSON.stringify(
      {
        session_key: "voice-sess-001",
        topic: "Newton's Second Law",
        learner_utterance: "Force equals mass times acceleration?",
        stage: "question",
        max_retries: 3,
        base_backoff_ms: 250,
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Dispatch TTS Turn",
        method: "POST",
        suffix: "/dispatch",
        body: {
          dispatch_key: "ui-dispatch-turn-1",
          target_pool: "tts_pool",
          simulate_target_failure: false,
        },
      },
      {
        label: "SES-2 Text Fallback Drill",
        method: "POST",
        suffix: "/dispatch",
        body: {
          dispatch_key: "ui-dispatch-fallback-1",
          target_pool: "tts_pool",
          simulate_target_failure: true,
        },
      },
    ],
  },
  {
    key: "f08",
    id: "R42-F08",
    label: "LTI 1.3 LMS Integration",
    endpoint: "/api/v2/rj_deeptutor/lti-1-3-university-lms-integration",
    defaultPayload: JSON.stringify(
      {
        issuer: "https://canvas.example.edu",
        client_id: "cli_deeptutor_lti_01",
        deployment_id: "dep-fall-2026",
        scopes: ["https://purl.imsglobal.org/spec/lti-ags/scope/lineitem"],
        nonce: "nonce_9f8e7d6c5b4a",
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "OIDC Launch",
        method: "POST",
        suffix: "/launch",
        body: {
          nonce: "ui_launch_nonce_2026",
          state: "state_xyz_123",
          student_sub: "student_42",
          course_id: "calc-101",
          target_link_uri: "https://deeptutor.local/launch",
          simulate_lms_outage: false,
        },
      },
      {
        label: "AGS Grade Passback",
        method: "POST",
        suffix: "/grade-passback",
        body: {
          lineitem_id: "lineitem-midterm-1",
          student_sub: "student_42",
          score_given: 94.5,
          score_maximum: 100.0,
          activity_progress: "Completed",
        },
      },
      {
        label: "Run Isolate (ABI v2)",
        method: "POST",
        suffix: "/isolate-run",
        body: {
          abi_version: "abi_v2",
          requested_capabilities: ["lti.launch.read", "ags.score.write"],
          cpu_ms_requested: 40,
          ram_mb_requested: 64,
          cpu_ms_limit: 500,
          ram_mb_limit: 256,
        },
      },
    ],
  },
  {
    key: "f09",
    id: "R42-F09",
    label: "R22 Authzed ReBAC & Isolation",
    endpoint: "/api/v2/rj_deeptutor/r22-authzed-rebac-tenant-isolation",
    defaultPayload: JSON.stringify(
      {
        policy_name: "university-isolation-v1",
        sla_target_pct: 99.95,
        severity: "info",
        edges: [
          { parent: "org:univ", child: "dept:math" },
          { parent: "dept:math", child: "course:calc101" },
        ],
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Check ReBAC Path",
        method: "POST",
        suffix: "/check",
        body: {
          subject: "org:univ",
          relation: "member",
          object_id: "course:calc101",
          simulate_outage: false,
        },
      },
      {
        label: "SES-2 Fail-Closed Drill",
        method: "POST",
        suffix: "/check",
        body: {
          subject: "org:univ",
          relation: "member",
          object_id: "course:calc101",
          simulate_outage: true,
        },
      },
      {
        label: "Replay Outbox",
        method: "POST",
        suffix: "/replay-outbox",
        body: { max_events: 25 },
      },
    ],
  },
  {
    key: "f10",
    id: "R42-F10",
    label: "R38 AI Router & DLP Guardrails",
    endpoint: "/api/v2/rj_deeptutor/r38-unified-ai-router-dlp-guardrails",
    defaultPayload: JSON.stringify(
      {
        route_name: "tutor-chat-default",
        prompt_preview: "Explain quadratic equations step by step.",
        candidates: [
          {
            model_id: "gemini-2.5-flash",
            cost_per_1k_usd: 0.0005,
            p99_latency_ms: 420,
            quality_score: 0.92,
          },
          {
            model_id: "gemini-2.5-pro",
            cost_per_1k_usd: 0.004,
            p99_latency_ms: 950,
            quality_score: 0.97,
          },
          {
            model_id: "dominated-legacy",
            cost_per_1k_usd: 0.01,
            p99_latency_ms: 1500,
            quality_score: 0.8,
          },
        ],
      },
      null,
      2,
    ),
    domainActions: [
      {
        label: "Pareto Route + DLP Redact",
        method: "POST",
        suffix: "/route",
        body: {
          prompt: "Help student@univ.edu solve x^2 - 4 = 0",
          dlp_mode: "redact",
          priority: "balanced",
          simulate_primary_degraded: false,
        },
      },
      {
        label: "DLP Block Drill",
        method: "POST",
        suffix: "/route",
        body: {
          prompt: "Leak key sk-testsecret1234567890",
          dlp_mode: "block",
          priority: "balanced",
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

export default function R42Batch2WorkspacePage() {
  const [selectedKey, setSelectedKey] = useState<FeatureKey>("f06");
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
        <h1 className="text-2xl font-semibold">
          R42 Batch 2 Control Plane (F06-F10)
        </h1>
        <p className="text-sm text-neutral-600">
          Live SQLite-backed CRUD, domain actions (Temporal KG query/bitmap, Socratic voice
          dispatch, LTI 1.3 OIDC/AGS/isolate, Authzed ReBAC check/outbox replay, Pareto AI
          router/DLP), and verified DeepTutor auth.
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

      <nav className="flex flex-wrap gap-2" aria-label="R42 Batch 2 Features">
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
