"use client";

import React, { useState } from "react";

type FeatureKey = "f51" | "f52" | "f53" | "f54" | "f55";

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
    key: "f51",
    id: "R42-F51",
    title: "R24 Hybrid + R42 Graph Dual-Index Sync",
    endpoint: "/api/v2/rj_deeptutor/r24-hybrid-r42-graph-dual-index-sync",
    actionPath: "sync-document",
    actionLabel: "Sync Document Dual-Index",
    defaultCreateBody: {
      pipeline_name: "p6-dual-sync-spine",
      r22_namespace: "org-stem-default",
      two_phase_outbox: true,
    },
    defaultActionBody: {
      doc_id: "textbook-ch04",
      content: "Maxwell equations unify electricity and magnetism in four PDEs.",
      entities: ["Maxwell Equations", "Electromagnetism"],
      simulate_partial_write: false,
    },
  },
  {
    key: "f52",
    id: "R42-F52",
    title: "ColQwen2 Visual-PDF & Diagram Grapher",
    endpoint: "/api/v2/rj_deeptutor/colqwen2-visual-pdf-diagram-grapher",
    actionPath: "graph-diagram",
    actionLabel: "Graph Diagram Patches",
    defaultCreateBody: {
      grapher_name: "circuit-diagram-grapher",
      min_maxsim_score: 0.6,
      binary_quantization_enabled: true,
    },
    defaultActionBody: {
      page_id: "page-12",
      patches: [
        {
          figure_id: "fig-4a",
          symbol_label: "V = I * R",
          patch_vec: [0.8, 0.4, -0.2, 0.9],
          query_vec: [0.75, 0.35, -0.15, 0.85],
          contains_pii: false,
        },
      ],
      simulate_vram_pressure: false,
    },
  },
  {
    key: "f53",
    id: "R42-F53",
    title: "Interactive 3D/2D Concept Graph Explorer",
    endpoint: "/api/v2/rj_deeptutor/interactive-3d-2d-concept-graph-explorer",
    actionPath: "viewport-lod",
    actionLabel: "Compute Viewport LOD",
    defaultCreateBody: {
      explorer_name: "webgl-kg-explorer",
      render_mode: "3d",
      lod_node_threshold: 2000,
    },
    defaultActionBody: {
      raw_node_count: 50000,
      community_count: 120,
      zoom_level: 1.0,
      simulate_hairball: false,
    },
  },
  {
    key: "f54",
    id: "R42-F54",
    title: "Citation-Grounded Multi-Hop Proof Chain",
    endpoint: "/api/v2/rj_deeptutor/citation-grounded-multi-hop-proof-chain",
    actionPath: "build-proof",
    actionLabel: "Build Grounded Proof Chain",
    defaultCreateBody: {
      chain_name: "auditable-proof-chain",
      prune_unsupported: true,
      max_hops: 4,
    },
    defaultActionBody: {
      claim: "Faraday induction drives transformer voltage step-up",
      hops: [
        {
          entity: "Faraday Law",
          edge: "governs",
          target_entity: "Transformer",
          chunk_id: "chk-em-101",
        },
      ],
    },
  },
  {
    key: "f55",
    id: "R42-F55",
    title: "Domain Ontology & Schema Compiler",
    endpoint: "/api/v2/rj_deeptutor/domain-ontology-schema-compiler",
    actionPath: "validate-triples",
    actionLabel: "Validate Extracted Triples",
    defaultCreateBody: {
      ontology_name: "stem-owl-v1",
      allowed_entity_types: ["concept", "theorem", "scientist"],
      allowed_predicates: ["proved_by", "depends_on", "generalizes"],
    },
    defaultActionBody: {
      triples: [
        {
          subject: "Stokes Theorem",
          subject_type: "theorem",
          predicate: "generalizes",
          object_value: "Green Theorem",
          object_type: "theorem",
        },
      ],
    },
  },
];

export default function R42Batch11WorkspacePage() {
  const [activeKey, setActiveKey] = useState<FeatureKey>("f51");
  const [token, setToken] = useState<string>("");
  const [resourceId, setResourceId] = useState<string>("");
  const [output, setOutput] = useState<string>("Ready for R42 Batch 11 live API operations.");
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
          R42 Batch 11 — Dual-Index Sync, Visual Diagrams, 3D Explorer &amp; Ontology Control Plane
        </h1>
        <p className="text-sm text-gray-600">
          Interactive 4-layer workspace for R42-F51 through R42-F55 backed by live SQLite persistence and HMAC-SHA256 auth.
        </p>
      </header>

      <section className="flex flex-wrap gap-2" aria-label="Batch 11 features">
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
