"use client";

import { useId } from "react";

type Schema = {
  type?: string;
  title?: string;
  description?: string;
  $ref?: string;
  $defs?: Record<string, Schema>;
  anyOf?: Schema[];
  properties?: Record<string, Schema>;
  required?: string[];
  items?: Schema;
  default?: unknown;
  enum?: string[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  minItems?: number;
  maxItems?: number;
};
export type Contracts = Record<string, Schema>;
type Props = {
  schema: Schema;
  root: Schema;
  label: string;
  required?: boolean;
  value: unknown;
  change: (value: unknown) => void;
  copy: (en: string, zh: string) => string;
};
const fieldClass = "block w-full rounded-md border border-[var(--border)] bg-transparent px-3 py-2 text-sm";

function Field({ schema, root, label, required, value, change, copy }: Props) {
  const id = useId();
  const node = schema.anyOf?.find(item => item.type !== "null") ?? schema;
  const shape = node.$ref ? root.$defs?.[node.$ref.split("/").at(-1) ?? ""] : node;
  if (!shape) return <p role="alert">{copy("Unsupported field", "不支持的字段")}</p>;
  const title = schema.title || label;
  if (shape.type === "object") {
    const optional = !required && !!schema.anyOf;
    if (optional && value == null) {
      return <button type="button" className="rounded-md border px-2 py-1"
        onClick={() => change({})}>{copy("Add ", "添加")}{title}</button>;
    }
    const data = (value ?? {}) as Record<string, unknown>;
    return <fieldset className="space-y-3">
      <legend className="font-semibold">{title}</legend>
      {optional && <button type="button" onClick={() => change(undefined)}>{copy("Remove", "移除")}</button>}
      {Object.entries(shape.properties ?? {}).filter(([key]) => key !== "expected_version").map(([key, child]) =>
        <Field key={key} root={root} schema={child} label={key.replaceAll("_", " ")}
          required={shape.required?.includes(key)} value={data[key]} copy={copy}
          change={next => change({ ...data, [key]: next })} />)}
    </fieldset>;
  }
  if (shape.type === "array" && shape.items) {
    const entries: unknown[] = Array.isArray(value) ? value : [];
    return <fieldset className="space-y-2 rounded-md border border-[var(--border)] p-3">
      <legend>{title}{required ? " *" : ""}</legend>
      {entries.map((entry, i) =>
        <div className="flex items-end gap-2" key={i}>
          <div className="flex-1"><Field root={root} schema={shape.items!} label={title + " " + (i + 1)}
            required value={entry} copy={copy} change={next => change(entries.map((old, pos) => pos === i ? next : old))} /></div>
          <button type="button" onClick={() => {
            const remaining = entries.filter((_, pos) => pos !== i);
            change(remaining.length || required ? remaining : undefined);
          }}>{copy("Remove", "移除")}</button>
        </div>)}
      <button type="button" className="rounded-md border px-2 py-1" disabled={entries.length >= (shape.maxItems ?? 500)}
        onClick={() => change([...entries, shape.items?.$ref ? {} : ""])}>{copy("Add ", "添加")}{title}</button>
    </fieldset>;
  }
  const current = value ?? schema.default ?? "";
  const numeric = shape.type === "number" || shape.type === "integer";
  const boolean = shape.type === "boolean";
  const choices = boolean ? ["true", "false"] : shape.enum;
  return <div>
    <label htmlFor={id} className="mb-1 block text-sm">{title}{required ? " *" : ""}</label>
    {choices ? <select className={fieldClass} id={id} required={required} value={String(current)}
      onChange={e => change(!e.target.value ? undefined : boolean ? e.target.value === "true" : e.target.value)}>
      <option value="">{copy("Choose…", "请选择…")}</option>
      {choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
    </select> : <input className={fieldClass} type={numeric ? "number" : "text"} step={shape.type === "integer" ? 1 : "any"}
      min={shape.minimum} max={shape.maximum} minLength={shape.minLength} maxLength={shape.maxLength}
      required={required} value={String(current)} id={id} autoComplete="off"
      onChange={e => change(e.target.value === "" ? undefined : numeric ? e.target.valueAsNumber : e.target.value)} />}
    {schema.description && <p className="text-xs opacity-80">{schema.description}</p>}
  </div>;
}

export function FeatureForm({ schema, value, onChange, copy }: {
  schema: Schema; value: string; onChange: (value: string) => void; copy: Props["copy"];
}) {
  return <Field schema={schema} root={schema} label="" copy={copy}
    value={value ? JSON.parse(value) : {}} change={next => onChange(JSON.stringify(next))} />;
}
