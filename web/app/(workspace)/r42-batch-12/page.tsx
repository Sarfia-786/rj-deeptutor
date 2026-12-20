"use client";

import React, { useState } from "react";

type FeatureConfig = {
  id: string;
  title: string;
  basePath: string;
  actionSlug: string;
  actionLabel: string;
  defaultCreate: string;
  defaultAction: string;
};

const FEATURES: FeatureConfig[] = [
  {
    id: "R42-F56",
    title: "Cross-Repo Portfolio Knowledge Fabric",
    basePath: "/api/v2/r42/f56/portfolio-fabric",
    actionSlug: "traverse-hop",
    actionLabel: "Traverse Cross-Repo Hop",
    defaultCreate: JSON.stringify(
      {
        fabric_name: "strataiq-portfolio-fabric",
        repos: ["R19", "R26", "R32", "R41", "R42"],
        edges: [
          {
            source_repo: "R19",
            source_entity: "User",
            target_repo: "R42",
            target_entity: "CalculusGraph",
            relation: "STUDIES",
            required_role: "member",
          },
          {
            source_repo: "R32",
            source_entity: "User",
            target_repo: "R41",
            target_entity: "Notebook",
            relation: "OWNS",
            required_role: "member",
          },
        ],
      },
      null,
      2
    ),
    defaultAction: JSON.stringify(
      { source_repo: "R19", source_entity: "User", max_hops: 2 },
      null,
      2
    ),
  },
  {
    id: "R42-F57",
    title: "Interactive Manim/Code-Sim STEM Visualizer",
    basePath: "/api/v2/r42/f57/stem-visualizer",
    actionSlug: "render-visual",
    actionLabel: "AST Pre-Check & Render Visual",
    defaultCreate: JSON.stringify(
      {
        scene_title: "Fourier Transform Wave",
        engine: "manim",
        concept_topic: "Fourier Analysis",
      },
      null,
      2
    ),
    defaultAction: JSON.stringify(
      { script_source: "x = 2\ny = x ** 2 + 1\n", fps: 30 },
      null,
      2
    ),
  },
  {
    id: "R42-F58",
    title: "Automated GraphRAG-Bench & RAGAS CI",
    basePath: "/api/v2/r42/f58/bench-ci",
    actionSlug: "run-eval",
    actionLabel: "Run RAGAS + Exact-Match Eval",
    defaultCreate: JSON.stringify(
      {
        suite_name: "stem-golden-v1",
        min_faithfulness: 0.75,
        min_exact_match: 0.5,
      },
      null,
      2
    ),
    defaultAction: JSON.stringify(
      {
        cases: [
          {
            question: "What is the derivative of x^2?",
            expected_answer: "2x",
            predicted_answer: "2x",
            retrieved_contexts: ["By the power rule, the derivative of x^2 is 2x."],
            judge_score: 0.95,
          },
        ],
        detect_judge_bias: true,
      },
      null,
      2
    ),
  },
  {
    id: "R42-F59",
    title: "Multi-Tenant Graph Snapshot & Branching",
    basePath: "/api/v2/r42/f59/graph-branching",
    actionSlug: "clone-branch",
    actionLabel: "Clone Copy-on-Write Branch",
    defaultCreate: JSON.stringify(
      {
        graph_name: "prod-stem-kg",
        default_branch: "main",
        base_nodes: ["algebra", "calculus"],
        max_delta_layers: 3,
      },
      null,
      2
    ),
    defaultAction: JSON.stringify(
      {
        branch_name: "exp-ontology-v2",
        parent_branch: "main",
        delta_ops: [
          { key: "n1", op: "add", label: "Linear Algebra" },
          { key: "n1", op: "update", label: "Linear Algebra v2" },
        ],
        compact_deltas: true,
      },
      null,
      2
    ),
  },
  {
    id: "R42-F60",
    title: "646-Language Cross-Lingual Entity Linking",
    basePath: "/api/v2/r42/f60/cross-lingual",
    actionSlug: "link-entities",
    actionLabel: "Link Multilingual Mentions",
    defaultCreate: JSON.stringify(
      {
        linker_name: "global-stem-linker",
        supported_locales: ["en", "hi", "ar"],
        entities: [
          {
            qid: "Q11412",
            canonical_label: "Gravity",
            aliases: ["गुरुत्वाकर्षण", "الجاذبية", "gravity"],
            domain_context: ["physics", "force", "mass"],
          },
        ],
      },
      null,
      2
    ),
    defaultAction: JSON.stringify(
      {
        mentions: [
          { surface_form: "गुरुत्वाकर्षण", locale: "hi", context_tokens: ["physics"] },
          { surface_form: "الجاذبية", locale: "ar", context_tokens: ["mass"] },
        ],
      },
      null,
      2
    ),
  },
];

export default function R42Batch12WorkspacePage() {
  const [activeIdx, setActiveIdx] = useState(0);
  const [token, setToken] = useState("");
  const [resourceId, setResourceId] = useState("");
  const [createBody, setCreateBody] = useState(FEATURES[0].defaultCreate);
  const [actionBody, setActionBody] = useState(FEATURES[0].defaultAction);
  const [output, setOutput] = useState<string>("");
  const [loading, setLoading] = useState(false);

  const feature = FEATURES[activeIdx];

  const selectFeature = (idx: number) => {
    setActiveIdx(idx);
    setResourceId("");
    setCreateBody(FEATURES[idx].defaultCreate);
    setActionBody(FEATURES[idx].defaultAction);
    setOutput("");
  };

  const authHeaders = (withIdem = false): Record<string, string> => {
    const h: Record<string, string> = { "Content-Type": "application/json" };
    if (token.trim()) {
      h["Authorization"] = `Bearer ${token.trim()}`;
    }
    if (withIdem) {
      h["Idempotency-Key"] = `ui-${feature.id}-${Date.now()}`;
    }
    return h;
  };

  const runCreate = async () => {
    setLoading(true);
    try {
      const res = await fetch(feature.basePath, {
        credentials: "include",
        method: "POST",
        headers: authHeaders(true),
        body: createBody,
      });
      const data = await res.json();
      if (data?.resource_id) setResourceId(data.resource_id);
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(String(err));
    } finally {
      setLoading(false);
    }
  };

  const runList = async () => {
    setLoading(true);
    try {
      const res = await fetch(feature.basePath, {
        credentials: "include",
        headers: authHeaders(false),
      });
      const data = await res.json();
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(String(err));
    } finally {
      setLoading(false);
    }
  };

  const runAction = async () => {
    if (!resourceId.trim()) {
      setOutput("Create or enter a resource_id first.");
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(`${feature.basePath}/${resourceId}/${feature.actionSlug}`, {
        credentials: "include",
        method: "POST",
        headers: authHeaders(false),
        body: actionBody,
      });
      const data = await res.json();
      setOutput(JSON.stringify({ status: res.status, data }, null, 2));
    } catch (err) {
      setOutput(String(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="p-6 max-w-5xl mx-auto space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-bold">R42 Batch 12 Workspace (F56–F60)</h1>
        <p className="text-sm text-gray-600">
          Cross-Repo Fabric, AST-Sandboxed STEM Visualizer, GraphRAG-Bench CI, Graph Branching &amp;
          646-Language Entity Linking
        </p>
      </header>

      <div className="flex flex-wrap gap-2">
        {FEATURES.map((f, idx) => (
          <button
            key={f.id}
            onClick={() => selectFeature(idx)}
            className={`px-3 py-1.5 rounded text-sm font-medium border ${
              idx === activeIdx
                ? "bg-blue-600 text-white border-blue-600"
                : "bg-white text-gray-800 border-gray-300"
            }`}
          >
            {f.id}
          </button>
        ))}
      </div>

      <section className="p-4 border rounded space-y-4 bg-white">
        <h2 className="text-lg font-semibold">
          {feature.id} — {feature.title}
        </h2>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Optional Bearer JWT (cookie auth included)"
            className="border rounded px-3 py-2 text-sm"
          />
          <input
            type="text"
            value={resourceId}
            onChange={(e) => setResourceId(e.target.value)}
            placeholder="Resource ID (auto-filled on Create)"
            className="border rounded px-3 py-2 text-sm"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="space-y-2">
            <label className="block text-xs font-semibold uppercase">Create Payload</label>
            <textarea
              rows={9}
              value={createBody}
              onChange={(e) => setCreateBody(e.target.value)}
              className="w-full border rounded p-2 font-mono text-xs"
            />
            <div className="flex gap-2">
              <button
                disabled={loading}
                onClick={runCreate}
                className="px-3 py-1.5 bg-blue-600 text-white rounded text-sm"
              >
                Create Resource
              </button>
              <button
                disabled={loading}
                onClick={runList}
                className="px-3 py-1.5 bg-gray-100 border rounded text-sm"
              >
                List Active
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <label className="block text-xs font-semibold uppercase">Domain Action Payload</label>
            <textarea
              rows={9}
              value={actionBody}
              onChange={(e) => setActionBody(e.target.value)}
              className="w-full border rounded p-2 font-mono text-xs"
            />
            <button
              disabled={loading}
              onClick={runAction}
              className="px-3 py-1.5 bg-emerald-600 text-white rounded text-sm"
            >
              {feature.actionLabel}
            </button>
          </div>
        </div>

        <pre className="bg-gray-50 border rounded p-3 text-xs overflow-auto max-h-80">
          {output || "Response output will appear here."}
        </pre>
      </section>
    </main>
  );
}
