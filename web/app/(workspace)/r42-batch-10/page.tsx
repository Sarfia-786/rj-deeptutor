"use client";

import React, { useState } from "react";

type FeatureKey = "f46" | "f47" | "f48" | "f49" | "f50";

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
    key: "f46",
    id: "R42-F46",
    title: "Incremental Delta Entity-Resolution",
    endpoint: "/api/v2/rj_deeptutor/incremental-delta-entity-resolution",
    actionPath: "resolve-delta",
    actionLabel: "Resolve Entity Delta",
    defaultCreateBody: {
      resolver_name: "stem-entity-resolver",
      cosine_threshold: 0.88,
      type_lock: true,
      seed_entities: [
        { canonical_name: "Isaac Newton", entity_type: "scientist" },
        { canonical_name: "Newton's Second Law", entity_type: "law" },
      ],
    },
    defaultActionBody: {
      incoming_entities: [
        { name: "Isaac Newton", entity_type: "scientist" },
        { name: "Leonhard Euler", entity_type: "scientist" },
      ],
      simulate_embedder_degraded: false,
    },
  },
  {
    key: "f47",
    id: "R42-F47",
    title: "Adaptive Query-Complexity Router",
    endpoint: "/api/v2/rj_deeptutor/adaptive-query-complexity-router",
    actionPath: "route-query",
    actionLabel: "Route Query",
    defaultCreateBody: {
      router_name: "adaptive-cost-router",
      confidence_threshold: 0.72,
      default_fallback_tier: "r24_hybrid",
    },
    defaultActionBody: {
      query: "How do derivatives connect to optimization through gradient descent?",
      simulate_classifier_degraded: false,
    },
  },
  {
    key: "f48",
    id: "R42-F48",
    title: "Bayesian Knowledge Tracing + FSRS Graph",
    endpoint: "/api/v2/rj_deeptutor/bayesian-knowledge-tracing-fsrs-graph",
    actionPath: "update-mastery",
    actionLabel: "Update Mastery & Schedule",
    defaultCreateBody: {
      curriculum_name: "calculus-mastery-dag",
      target_retention: 0.9,
      p_init: 0.25,
      p_transit: 0.18,
      p_slip: 0.1,
      p_guess: 0.2,
    },
    defaultActionBody: {
      learner_id: "student-101",
      concept_id: "chain_rule",
      correct: true,
      simulate_cold_start: false,
    },
  },
  {
    key: "f49",
    id: "R42-F49",
    title: "Prerequisite-Gap Root-Cause Backtracer",
    endpoint: "/api/v2/rj_deeptutor/prerequisite-gap-root-cause-backtracer",
    actionPath: "backtrace",
    actionLabel: "Backtrace Root Gap",
    defaultCreateBody: {
      graph_name: "calc-prereq-dag",
      max_probes: 3,
      confirmation_strikes: 2,
      edges: [
        { prerequisite: "algebra_factoring", concept: "limits" },
        { prerequisite: "limits", concept: "derivatives" },
        { prerequisite: "derivatives", concept: "integration_by_parts" },
      ],
    },
    defaultActionBody: {
      learner_id: "student-101",
      failed_concept: "integration_by_parts",
      concept_scores: {
        integration_by_parts: 0.25,
        derivatives: 0.4,
        limits: 0.35,
        algebra_factoring: 0.9,
      },
      failure_strikes: { limits: 2 },
      simulate_noisy_quiz: false,
    },
  },
  {
    key: "f50",
    id: "R42-F50",
    title: "Socratic Scaffolded Hint FSM (No-Spoil)",
    endpoint: "/api/v2/rj_deeptutor/socratic-scaffolded-hint-fsm-no-spoil",
    actionPath: "next-hint",
    actionLabel: "Generate Next Socratic Hint",
    defaultCreateBody: {
      fsm_name: "socratic-calc-lock",
      teacher_lock_no_spoil: true,
      frustration_threshold: 0.75,
    },
    defaultActionBody: {
      session_id: "sess-001",
      problem_prompt: "Find the derivative of x^3",
      final_answer: "3x^2",
      student_attempt: "Is it x^2?",
      current_stage_index: 0,
      frustration_score: 0.3,
    },
  },
];

export default function R42Batch10WorkspacePage() {
  const [activeKey, setActiveKey] = useState<FeatureKey>("f46");
  const [token, setToken] = useState<string>("");
  const [resourceId, setResourceId] = useState<string>("");
  const [output, setOutput] = useState<string>("Ready for R42 Batch 10 live API operations.");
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
        <h1 className="text-2xl font-semibold">
          R42 Batch 10 — Delta Resolution, Query Routing &amp; Adaptive Mastery Control Plane
        </h1>
        <p className="text-sm text-gray-600">
          Interactive 4-layer workspace for R42-F46 through R42-F50 backed by live SQLite persistence and HMAC-SHA256 auth.
        </p>
      </header>

      <section className="flex flex-wrap gap-2" aria-label="Batch 10 features">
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
