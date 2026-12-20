"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureKey = "f61" | "f62" | "f63" | "f64" | "f65";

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
    key: "f61",
    code: "R42-F61",
    title: "Live Interactive Code-Execution Tutor Lab",
    endpoint: "/api/v2/r42/f61/code-lab",
    actionPath: "execute-trace",
    actionLabel: "Run Trace",
    defaultCreatePayload: {
      name: "CS101 Loop Lab",
      language: "python",
      memory_limit_mb: 128,
      cpu_quota_seconds: 3.0,
      max_trace_steps: 200,
    },
    defaultActionPayload: {
      source_code: "total = 0\nfor i in range(4):\n    total += i\nprint(total)",
    },
  },
  {
    key: "f62",
    code: "R42-F62",
    title: "Handwriting & LaTeX Equation Step Grader",
    endpoint: "/api/v2/r42/f62/equation-grader",
    actionPath: "grade-steps",
    actionLabel: "Grade Steps",
    defaultCreatePayload: {
      name: "Algebra Homework Grader",
      auto_delete_raw_photo: true,
      ocr_confidence_threshold: 0.75,
    },
    defaultActionPayload: {
      latex_steps: ["2x + 4 = 10", "2x = 6", "x = 3"],
      expected_final_latex: "x = 3",
      ocr_confidence: 0.96,
      raw_photo_present: true,
    },
  },
  {
    key: "f63",
    code: "R42-F63",
    title: "MCP GraphRAG & Curriculum Tool Server",
    endpoint: "/api/v2/r42/f63/mcp-server",
    actionPath: "invoke-tool",
    actionLabel: "Invoke MCP Tool",
    defaultCreatePayload: {
      name: "Curriculum MCP Server",
      allowed_roles: ["member", "admin", "owner", "agent"],
      adjacency: { calculus: ["limits", "derivatives"], limits: ["continuity"] },
    },
    defaultActionPayload: {
      tool_name: "hop_traverse",
      start_node: "calculus",
      requested_hops: 2,
    },
  },
  {
    key: "f64",
    code: "R42-F64",
    title: "R19/R06 Career-Skill & Gap Graph Engine",
    endpoint: "/api/v2/r42/f64/career-skills",
    actionPath: "analyze-gap",
    actionLabel: "Analyze Skill Gap",
    defaultCreatePayload: {
      name: "ESCO Data Science Graph",
      esco_version: "1.2.0",
      taxonomy_age_days: 30,
      blind_mode: true,
      skill_graph: { python: ["pytorch", "pandas"], sql: ["dbt"] },
    },
    defaultActionPayload: {
      resume_skills: ["python", "sql"],
      target_role: "ML Engineer",
      required_skills: ["python", "pytorch", "kubernetes"],
      candidate_metadata: { name: "Redacted Candidate", email: "user@example.com" },
    },
  },
  {
    key: "f65",
    code: "R42-F65",
    title: "R32 UBO & Supply-Chain Graph Resolver",
    endpoint: "/api/v2/r42/f65/ubo-resolver",
    actionPath: "resolve-ubo",
    actionLabel: "Resolve UBO",
    defaultCreatePayload: {
      name: "Maritime & Corporate UBO Graph",
      allowed_intel_roles: ["intel_analyst", "admin", "owner"],
      damping_factor: 0.85,
    },
    defaultActionPayload: {
      root_entity: "VESSEL_IMO_9123456",
      edges: [
        { source: "VESSEL_IMO_9123456", target: "SHELL_HOLDCO_A", ownership_pct: 100, registry: "imo", filing_confidence: 0.9 },
        { source: "SHELL_HOLDCO_A", target: "BENEFICIAL_OWNER_X", ownership_pct: 60, registry: "corporate", filing_confidence: 0.5 },
      ],
      sanctioned_entities: ["BENEFICIAL_OWNER_X"],
      max_hops: 3,
    },
  },
];

interface ResourceItem {
  resource_id: string;
  version: number;
  status: string;
  payload: Record<string, unknown>;
}

export default function R42Batch13WorkspacePage() {
  const [activeKey, setActiveKey] = useState<FeatureKey>("f61");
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
        <h1 className="text-2xl font-semibold">DeepTutor R42 Batch 13 Workspace (F61–F65)</h1>
        <p className="text-sm text-gray-600">
          Authenticated CRUD & domain execution console for Code Lab, LaTeX Grader, MCP Server, Career-Skill Graph, and UBO Resolver.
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
