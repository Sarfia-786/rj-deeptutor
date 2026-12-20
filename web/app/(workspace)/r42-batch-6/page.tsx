"use client";

import React, { useCallback, useEffect, useState } from "react";

type FeatureTab = "f26" | "f27" | "f28" | "f29" | "f30";

interface FeatureConfig {
  id: FeatureTab;
  code: string;
  title: string;
  primaryPath: string;
  aliasPath: string;
  sampleCreatePayload: Record<string, unknown>;
  actionLabel: string;
  actionSuffix: string;
  actionPayload: Record<string, unknown>;
}

const FEATURES: FeatureConfig[] = [
  {
    id: "f26",
    code: "R42-F26",
    title: "R25 Branded Email Edge & Inbound Reply Pipe",
    primaryPath: "/api/v2/rj_deeptutor/r25-branded-email-edge-inbound-reply-pipe",
    aliasPath: "/api/v2/r42/f26/email-edge",
    sampleCreatePayload: {
      sender_domain: "mail.deeptutor.app",
      dkim_selector: "s1",
      mta_sts_mode: "enforce",
      reply_subdomain: "reply.deeptutor.app",
    },
    actionLabel: "Dispatch Signed Email",
    actionSuffix: "/dispatch",
    actionPayload: {
      recipient: "learner@university.edu",
      subject: "Weekly Progress Digest",
      body_text: "Your mastery score increased by 14%.",
      thread_id: "thr_digest_01",
      simulate_mta_degraded: false,
    },
  },
  {
    id: "f27",
    code: "R42-F27",
    title: "SSO (SAML/OIDC), SCIM & Immutable Audit Log",
    primaryPath: "/api/v2/rj_deeptutor/sso-saml-oidc-scim-immutable-audit-log",
    aliasPath: "/api/v2/r42/f27/enterprise-sso",
    sampleCreatePayload: {
      provider_name: "Okta Enterprise SAML",
      protocol: "saml2",
      issuer_uri: "https://idp.university.edu/saml2",
      group_role_map: { Faculty: "admin", Students: "member" },
    },
    actionLabel: "Sync SCIM Group",
    actionSuffix: "/scim-sync",
    actionPayload: {
      scim_group_id: "grp_faculty",
      group_name: "Faculty",
      member_user_ids: ["prof_01", "prof_02"],
      simulate_idp_degraded: false,
    },
  },
  {
    id: "f28",
    code: "R42-F28",
    title: "R42 LightRAG Multi-Hop Context Enrichment",
    primaryPath: "/api/v2/rj_deeptutor/r42-lightrag-multi-hop-context-enrichment",
    aliasPath: "/api/v2/r42/f28/lightrag-multihop",
    sampleCreatePayload: {
      graph_name: "stem-prerequisite-graph",
      max_hops: 2,
      enforce_acyclic: true,
      lexical_weight: 0.4,
    },
    actionLabel: "Ingest Knowledge Edges",
    actionSuffix: "/ingest-edges",
    actionPayload: {
      edges: [
        {
          src_entity: "Limits",
          relation: "enables",
          dst_entity: "Derivatives",
          weight: 1.0,
          context_text: "Limits define instantaneous rate of change.",
        },
      ],
    },
  },
  {
    id: "f29",
    code: "R42-F29",
    title: "R02 Multilingual TTS & R10 Voice Command Mode",
    primaryPath: "/api/v2/rj_deeptutor/r02-multilingual-tts-r10-voice-command-mode",
    aliasPath: "/api/v2/r42/f29/voice-multimodal",
    sampleCreatePayload: {
      session_name: "hindi-english-tutor-voice",
      language_code: "en",
      voice_id: "kore",
      codec: "pcm16",
      vad_threshold: 0.5,
    },
    actionLabel: "Synthesize Streaming TTS",
    actionSuffix: "/synthesize",
    actionPayload: {
      text: "Let us break down the chain rule step by step.",
      chunk_size_bytes: 640,
      simulate_tts_degraded: false,
    },
  },
  {
    id: "f30",
    code: "R42-F30",
    title: "R34 Neural OCR & R43 Attachment Ingestion",
    primaryPath: "/api/v2/rj_deeptutor/r34-neural-ocr-r43-attachment-ingestion",
    aliasPath: "/api/v2/r42/f30/neural-ocr",
    sampleCreatePayload: {
      job_name: "lecture-slides-ocr",
      mime_type: "application/pdf",
      min_fastpath_confidence: 0.85,
      extract_tables: true,
    },
    actionLabel: "Extract OCR Page",
    actionSuffix: "/extract-page",
    actionPayload: {
      page_number: 1,
      raw_lines: ["Theorem 1: Fundamental Theorem of Calculus"],
      estimated_confidence: 0.93,
      table_rows: [
        ["Metric", "Value"],
        ["Latency", "12ms"],
      ],
      simulate_ocr_degraded: false,
    },
  },
];

export default function R42Batch6WorkspacePage() {
  const [activeTab, setActiveTab] = useState<FeatureTab>("f26");
  const [authToken, setAuthToken] = useState<string>("");
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [actionResult, setActionResult] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(false);

  const feature = FEATURES.find((f) => f.id === activeTab) ?? FEATURES[0];

  const authHeaders = useCallback(
    (extra?: Record<string, string>): Record<string, string> => {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        ...extra,
      };
      if (authToken.trim()) {
        headers.Authorization = authToken.startsWith("Bearer ")
          ? authToken.trim()
          : `Bearer ${authToken.trim()}`;
      }
      return headers;
    },
    [authToken],
  );

  const loadItems = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await fetch(feature.primaryPath, {
        method: "GET",
        headers: authHeaders(),
        credentials: "include",
      });
      if (!res.ok) {
        setErrorMsg(`List failed (${res.status}): ${await res.text()}`);
        setItems([]);
        return;
      }
      const data = (await res.json()) as Array<Record<string, unknown>>;
      setItems(Array.isArray(data) ? data : []);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Network error");
    } finally {
      setLoading(false);
    }
  }, [authHeaders, feature.primaryPath]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const handleCreate = async () => {
    setErrorMsg("");
    setActionResult("");
    const res = await fetch(feature.primaryPath, {
      method: "POST",
      headers: authHeaders({ "Idempotency-Key": `ui-${feature.id}-${Date.now()}` }),
      credentials: "include",
      body: JSON.stringify(feature.sampleCreatePayload),
    });
    const text = await res.text();
    if (!res.ok) {
      setErrorMsg(`Create failed (${res.status}): ${text}`);
      return;
    }
    setActionResult(`Created (${res.status}): ${text}`);
    await loadItems();
  };

  const handleDomainAction = async (resourceId: string) => {
    setErrorMsg("");
    const res = await fetch(`${feature.primaryPath}/${resourceId}${feature.actionSuffix}`, {
      method: "POST",
      headers: authHeaders(),
      credentials: "include",
      body: JSON.stringify(feature.actionPayload),
    });
    const text = await res.text();
    if (!res.ok) {
      setErrorMsg(`Action failed (${res.status}): ${text}`);
      return;
    }
    setActionResult(text);
  };

  const handleDelete = async (resourceId: string) => {
    setErrorMsg("");
    const res = await fetch(`${feature.primaryPath}/${resourceId}`, {
      method: "DELETE",
      headers: authHeaders(),
      credentials: "include",
    });
    if (!res.ok) {
      setErrorMsg(`Delete failed (${res.status}): ${await res.text()}`);
      return;
    }
    setActionResult(`Deleted ${resourceId}`);
    await loadItems();
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-2 border-b pb-4">
        <h1 className="text-2xl font-semibold">R42 Batch 6 Production Workspace (F26–F30)</h1>
        <p className="text-sm text-gray-600">
          Authenticated CRUD &amp; domain controls for Branded Email Edge, Enterprise SSO/SCIM,
          LightRAG Multi-Hop Graph, Multilingual TTS/Voice Commands, and Neural OCR Ingestion.
        </p>
        <div className="flex flex-wrap items-center gap-3 pt-2">
          <input
            type="password"
            value={authToken}
            onChange={(e) => setAuthToken(e.target.value)}
            placeholder="Bearer JWT token (or use session cookie)"
            className="w-80 rounded border px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => void loadItems()}
            className="rounded border px-3 py-1.5 text-sm font-medium"
          >
            Refresh
          </button>
          <button
            type="button"
            onClick={() => void handleCreate()}
            className="rounded bg-blue-600 px-3 py-1.5 text-sm font-medium text-white"
          >
            Create {feature.code}
          </button>
        </div>
      </header>

      <nav className="flex flex-wrap gap-2">
        {FEATURES.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => {
              setActiveTab(f.id);
              setActionResult("");
              setErrorMsg("");
            }}
            className={`rounded px-3 py-1.5 text-sm font-medium ${
              activeTab === f.id ? "bg-gray-900 text-white" : "bg-gray-100 text-gray-800"
            }`}
          >
            {f.code}: {f.title}
          </button>
        ))}
      </nav>

      {errorMsg && (
        <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          {errorMsg}
        </div>
      )}

      {actionResult && (
        <pre className="max-h-64 overflow-auto rounded border bg-gray-50 p-3 text-xs">
          {actionResult}
        </pre>
      )}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">
            {feature.code} Resources ({items.length})
          </h2>
          <code className="text-xs text-gray-500">{feature.primaryPath}</code>
        </div>
        {loading ? (
          <p className="text-sm text-gray-500">Loading...</p>
        ) : items.length === 0 ? (
          <p className="text-sm text-gray-500">No active records for this tenant.</p>
        ) : (
          <div className="space-y-2">
            {items.map((item) => {
              const rid = String(item.resource_id ?? "");
              return (
                <div
                  key={rid}
                  className="flex flex-wrap items-center justify-between gap-3 rounded border p-3"
                >
                  <div className="space-y-1">
                    <div className="font-mono text-xs font-semibold">{rid}</div>
                    <div className="text-xs text-gray-600">
                      v{String(item.version ?? 1)} · status: {String(item.status ?? "active")}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void handleDomainAction(rid)}
                      className="rounded bg-emerald-600 px-3 py-1 text-xs font-medium text-white"
                    >
                      {feature.actionLabel}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(rid)}
                      className="rounded bg-red-600 px-3 py-1 text-xs font-medium text-white"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </main>
  );
}
