"use client";

import React, { useState } from "react";

type FeatureKey = "f41" | "f42" | "f43" | "f44" | "f45";

interface FeatureConfig {
  key: FeatureKey;
  id: string;
  title: string;
  endpoint: string;
  actionPath: string;
  actionLabel: string;
  defaultCreateBody: Record<string, unknown>;
  defaultActionBody: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    key: "f41",
    id: "R42-F41",
    title: "LazyGraphRAG Query-Time Community Synth",
    endpoint: "/api/v2/rj_deeptutor/lazygraphrag-query-time-community-synth",
    actionPath: "synthesize",
    actionLabel: "Synthesize Communities",
    defaultCreateBody: {
      corpus_name: "physics-mechanics-corpus",
      documents: [
        "Newton laws relate force mass acceleration momentum conservation",
        "Lagrangian mechanics derives equations motion from stationary action",
      ],
      prewarm_top_k: 50,
      token_budget: 1500,
    },
    defaultActionBody: {
      query: "force momentum lagrangian equations",
      max_communities: 5,
      simulate_synth_degraded: false,
    },
  },
  {
    key: "f42",
    id: "R42-F42",
    title: "HippoRAG2 Personalized PageRank Retr",
    endpoint: "/api/v2/rj_deeptutor/hipporag2-personalized-pagerank-retr",
    actionPath: "query-ppr",
    actionLabel: "Run Personalized PageRank",
    defaultCreateBody: {
      graph_name: "stem-concept-graph",
      damping: 0.85,
      edges: [
        { src: "calculus", dst: "derivatives", weight: 1.0 },
        { src: "derivatives", dst: "optimization", weight: 1.0 },
        { src: "optimization", dst: "exam_key", weight: 1.0 },
      ],
      restricted_nodes: ["exam_key"],
    },
    defaultActionBody: {
      seed_nodes: ["calculus"],
      top_k: 5,
      allow_restricted: false,
      simulate_ppr_degraded: false,
    },
  },
  {
    key: "f43",
    id: "R42-F43",
    title: "SymPy/Z3/Lean4 Symbolic STEM Verifier",
    endpoint: "/api/v2/rj_deeptutor/sympy-z3-lean4-symbolic-stem-verifier",
    actionPath: "verify-steps",
    actionLabel: "Verify Proof Steps",
    defaultCreateBody: {
      verifier_name: "algebra-proof-gate",
      engine: "sympy",
      step_budget_ms: 2000,
    },
    defaultActionBody: {
      variables: ["x"],
      steps: [{ lhs: "(x + 1)**2", rhs: "x**2 + 2*x + 1" }],
      simulate_cas_degraded: false,
    },
  },
  {
    key: "f44",
    id: "R42-F44",
    title: "R22 ReBAC Edge-Filtered Graph Walk",
    endpoint: "/api/v2/rj_deeptutor/r22-rebac-edge-filtered-graph-walk",
    actionPath: "traverse",
    actionLabel: "Traverse Filtered Graph",
    defaultCreateBody: {
      graph_name: "course-access-graph",
      max_hops: 3,
      degree_cap: 25,
      edges: [
        { src: "course_101", dst: "lecture_notes", required_role: "member" },
        { src: "lecture_notes", dst: "grading_rubric", required_role: "instructor" },
      ],
    },
    defaultActionBody: {
      start_node: "course_101",
      caller_roles: ["member"],
      zed_token: "zt_live_001",
      simulate_r22_degraded: false,
    },
  },
  {
    key: "f45",
    id: "R42-F45",
    title: "Bi-Temporal Fact & Conflict Versioning",
    endpoint: "/api/v2/rj_deeptutor/bi-temporal-fact-conflict-versioning",
    actionPath: "ingest-fact",
    actionLabel: "Ingest Temporal Fact",
    defaultCreateBody: {
      store_name: "curriculum-facts-v1",
      conflict_policy: "supersede_newer",
    },
    defaultActionBody: {
      subject: "pluto",
      predicate: "classification",
      object_value: "dwarf_planet",
      valid_from: 1156377600,
    },
  },
];

export default function R42Batch9WorkspacePage() {
  const [activeKey, setActiveKey] = useState<FeatureKey>("f41");
  const [token, setToken] = useState<string>("");
  const [resourceId, setResourceId] = useState<string>("");
  const [output, setOutput] = useState<string>("Ready for R42 Batch 9 live API operations.");
  const [busy, setBusy] = useState<boolean>(false);

  const active = FEATURES.find((f) => f.key === activeKey) ?? FEATURES[0];

  async function callApi(path: string, credentials: "include",
        method: string, body?: Record<string, unknown>) {
    setBusy(true);
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (token.trim()) {
        headers.Authorization = `Bearer ${token.trim()}`;
      }
      if (method === "POST" && !path.includes(active.actionPath)) {
        headers["Idempotency-Key"] = `ui-${active.key}-${Date.now()}`;
      }
      const res = await fetch(path, {
        method,
        headers,
        body: body ? JSON.stringify(body) : undefined,
      });
      const text = await res.text();
      setOutput(`HTTP ${res.status}\n${text}`);
      if (res.ok && method === "POST" && !path.includes(active.actionPath)) {
        try {
          const parsed = JSON.parse(text) as { resource_id?: string };
          if (parsed.resource_id) {
            setResourceId(parsed.resource_id);
          }
        } catch {
          // Non-JSON payload handled as text
        }
      }
    } catch (err) {
      setOutput(`Request error: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <header className="space-y-1 border-b pb-4">
        <h1 className="text-2xl font-semibold">R42 Batch 9 — GraphRAG &amp; Symbolic STEM Control Plane</h1>
        <p className="text-sm text-gray-600">
          Interactive 4-layer workspace for R42-F41 through R42-F45 backed by live SQLite persistence and HMAC-SHA256 auth.
        </p>
      </header>

      <section className="flex flex-wrap gap-2" aria-label="Batch 9 features">
        {FEATURES.map((feat) => (
          <button
            key={feat.key}
            type="button"
            onClick={() => {
              setActiveKey(feat.key);
              setResourceId("");
            }}
            className={`rounded border px-3 py-1.5 text-sm font-medium ${
              activeKey === feat.key ? "bg-blue-600 text-white" : "bg-white text-gray-800"
            }`}
          >
            {feat.id}: {feat.title}
          </button>
        ))}
      </section>

      <section className="grid gap-4 rounded border p-4 md:grid-cols-2">
        <div className="space-y-2">
          <label className="block text-xs font-medium uppercase text-gray-500">
            Bearer Token
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste R42 HMAC Bearer token"
              className="mt-1 w-full rounded border px-3 py-2 text-sm"
            />
          </label>
        </div>
        <div className="space-y-2">
          <label className="block text-xs font-medium uppercase text-gray-500">
            Active Resource ID
            <input
              type="text"
              value={resourceId}
              onChange={(e) => setResourceId(e.target.value)}
              placeholder="Populated after Create"
              className="mt-1 w-full rounded border px-3 py-2 text-sm"
            />
          </label>
        </div>
      </section>

      <section className="space-y-3 rounded border p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">
            {active.id} — {active.title}
          </h2>
          <code className="rounded bg-gray-100 px-2 py-1 text-xs">{active.endpoint}</code>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => callApi(`${active.endpoint}/healthz`, "GET")}
            className="rounded border px-3 py-1.5 text-sm"
          >
            Healthz
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => callApi(active.endpoint, "GET")}
            className="rounded border px-3 py-1.5 text-sm"
          >
            List Active
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => callApi(active.endpoint, "POST", active.defaultCreateBody)}
            className="rounded bg-blue-600 px-3 py-1.5 text-sm text-white"
          >
            Create Resource
          </button>
          <button
            type="button"
            disabled={busy || !resourceId}
            onClick={() =>
              callApi(
                `${active.endpoint}/${resourceId}/${active.actionPath}`,
                "POST",
                active.defaultActionBody,
              )
            }
            className="rounded bg-emerald-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
          >
            {active.actionLabel}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => callApi(`${active.endpoint}/ledger`, "GET")}
            className="rounded border px-3 py-1.5 text-sm"
          >
            Usage Ledger
          </button>
        </div>
      </section>

      <section className="rounded border bg-gray-50 p-4">
        <h3 className="mb-2 text-xs font-semibold uppercase text-gray-500">Live Response</h3>
        <pre className="max-h-96 overflow-auto whitespace-pre-wrap text-xs">{output}</pre>
      </section>
    </main>
  );
}
