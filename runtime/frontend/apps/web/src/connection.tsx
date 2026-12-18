import React, { useEffect, useRef, useState } from "react";
import Form from "@rjsf/core";
import validator from "@rjsf/validator-ajv8";
import type { RJSFSchema, UiSchema, WidgetProps } from "@rjsf/utils";

export type Prompt = { id: string; resource: string; name: string; defaults: Record<string, unknown>; schema: RJSFSchema };
type Answer = (params: Record<string, unknown> | null) => Promise<void>;

function ui(schema: RJSFSchema): UiSchema {
  const result: UiSchema = {};
  for (const key of ["oneOf", "anyOf"] as const) {
    if (schema[key]) result[key] = schema[key].map((option: RJSFSchema | boolean) => typeof option === "object" ? ui(option) : {});
  }
  if (schema.type === "object" || schema.properties) {
    const properties = schema.properties ?? {};
    const order = (key: string) => Number((properties[key] as RJSFSchema).order ?? Infinity);
    result["ui:order"] = [...Object.keys(properties).sort((a,b) => order(a)-order(b)), "*"];
    for (const [key, child] of Object.entries(properties)) {
      if (typeof child === "object") result[key] = ui(child);
    }
  }
  if (schema.items && typeof schema.items === "object" && !Array.isArray(schema.items)) {
    result.items = ui(schema.items);
  }
  if (schema.airbyte_hidden || schema.const !== undefined) result["ui:widget"] = "hidden";
  else if (schema.multiline) result["ui:widget"] = "textarea";
  return result;
}

// Selected oneOf branches can introduce fields absent from the outer uiSchema.
function TextWidget(props: WidgetProps) {
  const { schema, registry: { widgets } } = props;
  const Widget = schema.airbyte_hidden ? widgets.HiddenWidget : schema.multiline ? widgets.TextareaWidget : undefined;
  if (Widget) return <Widget {...props}/>;
  const Input = props.registry.templates.BaseInputTemplate;
  if (schema.airbyte_secret || schema.format === "password") return <Input {...props} type="text"/>;
  return <Input {...props}/>;
}

export function ConnectionForm({prompt, answer}: {prompt: Prompt; answer: Answer}) {
  const [data, setData] = useState<Record<string, unknown> | undefined>(prompt.defaults);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  async function send(params: Record<string, unknown> | null) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await answer(params);
    } catch {
      setError(params
        ? "Could not validate and save the connection. Check your settings and try again."
        : "Could not cancel the request. Try again.");
    } finally { setBusy(false); }
  }
  return <dialog lang="en" ref={dialog} className="dp-external dp-connection" aria-labelledby="connection-title"
    onCancel={event => {event.preventDefault(); void send(null);}}>
    <h2 id="connection-title">Set up connection</h2>
    <p>{prompt.resource} / <strong>{prompt.name}</strong></p>
    <p>The connector for this resource will receive your settings. Continue only if you trust it.</p>
    <Form schema={prompt.schema} uiSchema={ui(prompt.schema)} validator={validator}
      formData={data} onChange={({formData}) => setData(formData)} widgets={{TextWidget, PasswordWidget: TextWidget}} disabled={busy} autoComplete="off" showErrorList={false}
      onSubmit={({formData}) => void send(formData ?? {})}>
      {error && <section role="alert">{error}</section>}
      <footer>
        <button type="button" disabled={busy} onClick={() => void send(null)}>Cancel</button>
        <button type="submit" disabled={busy}>{busy ? "Please wait…" : "Validate & Save"}</button>
      </footer>
    </Form>
  </dialog>;
}
