"use client";

import { FeatureForm, type Contracts } from "./FeatureForm";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { apiFetch, apiUrl } from "@/shared/api/client";

type Feature = { id: string; path: string; batch: number; actions: string[]; forms?: boolean; views?: string[] };
type Item = { resource_id: string; status: string; version: number };

async function request(path: string, signal: AbortSignal, options: RequestInit = {}) {
  const res = await apiFetch(apiUrl(path), {
    credentials: "include",
    cache: "no-store",
    ...options,
    signal,
  });
  if (!res.ok) throw new Error(String(res.status));
  return res.status === 204 ? null : res.json();
}

function contracts(data: unknown): Contracts {
  if (!data || typeof data !== "object") throw new Error("Invalid contract");
  return data as Contracts;
}

function useRecords<T>(path: string, revision: number, decode: (data: unknown) => T): { data?: T; error?: string } {
  const [state, setState] = useState<{ source: string; data?: T; error?: string }>();
  const source = path + "#" + revision;
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    request(path, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setState({ source, data: decode(data) });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setState({ source, error: String(error.message) });
      });
    return () => controller.abort();
  }, [path, source, decode]);
  return state?.source === source ? state : {};
}

function catalog(data: unknown): Feature[] {
  const features = (data as { features?: Feature[] })?.features;
  if (!Array.isArray(features) || features.some((f) =>
    !/^R42-F\d\d$/.test(f.id) || !/^\/api\/v2\/rj_deeptutor\/[a-z0-9-]+$/.test(f.path)
    || !Array.isArray(f.actions) || f.actions.some((a: unknown) =>
      typeof a !== "string" || !/^[a-z][a-z0-9-]*$/.test(a))
    || (f.forms && (!Array.isArray(f.views) || f.views.some(name => !/^[a-z][a-z0-9-]*$/.test(name))))
    || f.batch !== Math.ceil(Number(f.id.slice(-2)) / 5)
  )) throw new Error("Invalid catalog");
  return features;
}

function items(data: unknown): Item[] {
  if (!Array.isArray(data) || data.some((item) =>
    typeof item?.resource_id !== "string" || !Number.isInteger(item.version) ||
    typeof item.status !== "string"
  )) throw new Error("Invalid record");
  return data;
}

const productId = "R42";
const button = "rounded-md border border-[var(--border)] px-3 py-2 text-sm hover:bg-[var(--background)] disabled:opacity-50";
const input = "w-full rounded-md border border-[var(--border)] bg-transparent p-3 text-sm";

function useCopy() {
  const { i18n } = useTranslation();
  return (en: string, zh: string) => i18n.language.startsWith("zh") ? zh : en;
}

function Failure({ code, retry }: { code: string; retry: () => void }) {
  const copy = useCopy();
  return <div role="alert" className="space-y-2">
    <p>{code === "401" ? copy("Sign in to open this workspace.", "请先登录。")
      : code === "403" ? copy("You do not have access.", "没有访问权限。")
      : code === "409" ? copy("The record changed. Reload before editing.", "记录已更改，请先重新加载。")
      : code === "410" ? copy("This record was deleted.", "此记录已删除。")
      : code === "429" ? copy("Request limit reached. Try again later.", "请求次数已达上限，请稍后再试。")
      : ["400","422"].includes(code) ? copy("Check the fields for this feature.", "请检查字段。")
      : copy("Could not complete the request.", "请求未完成。")}</p>
    <button className={button} onClick={retry}>{copy("Reload", "重新加载")}</button>
  </div>;
}

function Collection({ feature }: { feature: Feature }) {
  const copy = useCopy();
  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState<Item | null>(null);
  const [action, setAction] = useState("");
  const [result, setResult] = useState("");
  const [fields, setFields] = useState("");
  const [failure, setFailure] = useState("");
  const [pending, setPending] = useState(false);
  const [key, setKey] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  const state = useRecords(feature.path, revision, items);
  const forms = useRecords(feature.forms ? feature.path + "/contract" : "", revision, contracts);
  const schema = forms.data?.[action || (editing ? "update" : "create")];
  function reset() {
    setEditing(null);
    setAction("");
    setResult("");
    setFields("");
    setFailure("");
    setKey("");
    setRevision((current) => current + 1);
  }
  async function showView(row: Item, view: string) {
    if (pending || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setFailure("");
    setResult("");
    try {
      const path = feature.path + "/" + encodeURIComponent(row.resource_id) + "/" + view;
      const data = await request(path, controller.signal);
      if (!controller.signal.aborted) setResult(JSON.stringify(data, null, 2));
    } catch (error) {
      if (!controller.signal.aborted) setFailure((error as Error).message);
    } finally {
      active.current = null;
      setPending(false);
    }
  }
  async function save(remove?: Item) {
    if (pending || active.current) return;
    const item = remove || editing;
    if (remove && !window.confirm(copy("Delete this record?", "删除此记录？"))) return;
    setFailure("");
    setResult("");
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    try {
      let body;
      if (!remove) {
        const data = JSON.parse(fields || "{}");
        if (!data || Array.isArray(data) || typeof data !== "object" ||
            ["actor_id","tenant_id","roles","resource_id","expected_version"].some((k) => k in data))
          throw new Error("400");
        body = JSON.stringify(editing && (!action || feature.forms) ? { ...data, expected_version: editing.version } : data);
      }
      const invoke = !remove && editing && action;
      const id = (!remove && key) || crypto.randomUUID();
      if (!remove) setKey(id);
      const response = await request(feature.path + (item ? "/" + encodeURIComponent(item.resource_id) : "")
          + (invoke ? "/" + invoke : ""),
        controller.signal, {
          method: remove ? "DELETE" : editing && !invoke ? "PUT" : "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": id },
          body,
        });
      reset();
      if (invoke) setResult(JSON.stringify(response, null, 2));
    } catch (error) {
      if (!controller.signal.aborted)
        setFailure(error instanceof SyntaxError ? "400" : (error as Error).message);
    } finally {
      active.current = null;
      setPending(false);
    }
  }
  return <section className="space-y-4">
    <h2 className="font-semibold">{feature.id} · {feature.path.split("/").at(-1)?.replaceAll("-", " ")}</h2>
    {state.error ? <Failure code={state.error} retry={reset} /> : !state.data ?
      <p role="status">{copy("Loading records…", "正在加载记录…")}</p> :
      <>
        <form onSubmit={(event) => { event.preventDefault(); void save(); }} className="space-y-2">
          {editing && <>
            <p>{editing.resource_id}</p>
            <label htmlFor="r42-operation">{copy("Operation", "操作")}</label>
            <select id="r42-operation" disabled={pending} className={input} value={action}
              onChange={(event) => {
                setAction(event.target.value); setFields(""); setFailure(""); setKey("");
              }}>
              <option value="">{copy("Edit record", "编辑记录")}</option>
              {feature.actions.map((name) =>
                <option key={name} value={name}>{name.replaceAll("-", " ")}</option>)}
            </select>
          </>}
          {feature.forms ? forms.error ? <Failure code={forms.error} retry={reset} /> : schema ?
            <fieldset disabled={pending}><FeatureForm key={action} schema={schema} value={fields} copy={copy}
              onChange={next => { setFields(next); setKey(""); setFailure(""); }} /></fieldset>
            : <p role="status">{copy("Loading fields…", "正在加载字段…")}</p> : <>
          <label htmlFor="r42-fields">{copy("Fields for this feature (JSON object)", "功能字段（JSON 对象）")}</label>
          <textarea id="r42-fields" className={input} rows={5} required disabled={pending}
            value={fields} onChange={(event) => {setFields(event.target.value); setKey("");}} />
          </>}
          <div className="flex flex-wrap gap-2">
            <button className={button} disabled={pending || (feature.forms ? !schema : !fields.trim())}>{action ? copy("Run operation", "执行操作") : editing ?
              copy("Save changes", "保存更改") : copy("Create record", "新建记录")}</button>
            <button className={button} type="button" disabled={pending} onClick={reset}>
              {editing ? copy("Cancel", "取消") : copy("Reload", "重新加载")}
            </button>
          </div>
        </form>
        {result && <div role="status">
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap">{result}</pre>
          <button className={button} onClick={() => setResult("")}>{copy("Dismiss", "关闭")}</button>
        </div>}
        {failure && <Failure code={failure} retry={reset} />}
        {!state.data.length && <p>{copy("No records yet.", "暂无记录。")}</p>}
        {state.data.map((row) => <div key={row.resource_id} className="flex flex-wrap items-center gap-3 border-t py-3">
          <span className="min-w-0 flex-1 break-all">{row.resource_id} · {row.status} · {`v${row.version}`}</span>
          <button className={button} disabled={pending} onClick={() => {
            setEditing(row); setAction(""); setResult(""); setFields(""); setKey(""); setFailure("");
          }}>{copy("Edit or run", "编辑或执行")}</button>
          {feature.views?.map(view => (
            <button key={view} className={button} disabled={pending || !!editing}
              onClick={() => void showView(row, view)}>{copy("View ", "查看")}{view.replaceAll("-", " ")}</button>
          ))}
          <button className={button} disabled={pending || !!editing} onClick={() => void save(row)}>{copy("Delete", "删除")}</button>
        </div>)}
      </>}
  </section>;
}

export default function R42Workspace({ batch }: { batch: number }) {
  const copy = useCopy();
  const [revision,setRevision] = useState(0);
  const [selection,setSelection] = useState("");
  const state = useRecords("/api/v2/r42/catalog",revision,catalog);
  const choices = state.data?.filter((f) => f.batch === batch);
  const selected = choices?.find((f) => f.id === selection) ?? choices?.[0];
  return <div className="h-full overflow-y-auto">
    <div className="mx-auto max-w-4xl space-y-6 px-5 py-8">
      <h1 className="text-2xl font-semibold">{productId} · {copy("Workspace", "工作区")} {batch}</h1>
      <nav aria-label={productId} className="flex flex-wrap gap-2">
        {Array.from({ length: 16 }, (_, i) => i + 1).map((n) =>
          <Link key={n} href={`/r42-batch-${n}`} aria-current={n === batch ? "page" : undefined}
            className={button + (n === batch ? " bg-[var(--primary)]/15 font-bold" : "")}>{n}</Link>)}
      </nav>
      {state.error ? <Failure code={state.error} retry={() => setRevision(revision+1)} />
        : !choices ? <p role="status">{copy("Loading workspace…", "正在加载工作区…")}</p>
        : !selected ? <p role="status">{copy("No features enabled in this workspace.", "此工作区尚未启用功能。")}</p>
        : <>
          <select className={input} aria-label={copy("Feature", "功能")} value={selected.id} onChange={e => setSelection(e.target.value)}>
            {choices.map(f => <option key={f.id} value={f.id}>{f.id} · {f.path.split("/").at(-1)?.replaceAll("-", " ")}</option>)}
          </select>
          <Collection key={selected.id} feature={selected} />
        </>}
    </div>
  </div>;
}
