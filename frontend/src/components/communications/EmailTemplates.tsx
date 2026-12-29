"use client";

import { useState } from "react";
import { Alert, buttonClass, call, inputClass, labelClass, panelClass, primaryClass, useAction, useLoad } from "./shared";

type Template = {
  code: string;
  name: string;
  subject: string;
  body: string;
  variables: Record<string, string>;
  is_custom: boolean;
};
type Preview = { subject: string; text: string; html: string };

function TemplateEditor({ template, onSaved }: { template: Template; onSaved: () => void }) {
  const { busy, message, setMessage, run } = useAction(onSaved);
  const [subject, setSubject] = useState(template.subject);
  const [body, setBody] = useState(template.body);
  const [preview, setPreview] = useState<Preview>();
  const path = `/templates/${template.code}`;

  async function show() {
    setMessage(undefined);
    try {
      setPreview(await call<Preview>(`${path}/preview`, "POST", { subject, body }));
    } catch (error) {
      setMessage({ ok: false, text: (error as Error).message });
    }
  }

  async function reset() {
    if (!window.confirm("Go back to the standard wording?")) return;
    const standard = await run(() => call<Template>(path, "DELETE"), "Standard wording restored.");
    if (standard) {
      setSubject(standard.subject);
      setBody(standard.body);
      setPreview(undefined);
    }
  }

  return (
    <div className={`${panelClass} space-y-4`}>
      <h2 className="font-semibold text-slate-900">
        {template.name} <span className="text-sm font-normal text-slate-600">{template.is_custom ? "(your wording)" : "(standard wording)"}</span>
      </h2>
      <label className={labelClass}>Subject
        <input className={inputClass} value={subject} onChange={(e) => setSubject(e.target.value)} />
      </label>
      <label className={labelClass}>Message
        <textarea rows={12} className={`${inputClass} font-mono`} value={body} onChange={(e) => setBody(e.target.value)} />
      </label>
      <div className="text-sm text-slate-700">
        <p className="font-medium">Words you can use, with examples</p>
        <ul className="mt-1 grid gap-x-4 gap-y-1 sm:grid-cols-2">
          {Object.entries(template.variables).map(([name, example]) => (
            <li key={name} className="break-words"><code className="rounded bg-slate-100 px-1 text-xs">{`{{${name}}}`}</code> <span className="text-slate-600">{example}</span></li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-slate-600">The school name, contact details and email choices are added at the end of every email.</p>
      </div>
      <Alert message={message} />
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} className={primaryClass}
          onClick={() => run(() => call(path, "PUT", { subject, body }), "Template saved. New emails use it.")}>
          Save
        </button>
        <button type="button" className={buttonClass} onClick={show}>Preview</button>
        {template.is_custom && <button type="button" disabled={busy} className={buttonClass} onClick={reset}>Use standard wording</button>}
      </div>
      {preview && (
        <div className="space-y-2">
          <p className="text-sm text-slate-800"><span className="font-medium">Subject:</span> {preview.subject}</p>
          {/* An empty sandbox blocks scripts and forms inside the preview. */}
          <iframe title="Email preview" sandbox="" srcDoc={preview.html} className="h-[28rem] w-full rounded-lg border border-slate-200 bg-white" />
        </div>
      )}
    </div>
  );
}

export default function EmailTemplates() {
  const { data, error, reload } = useLoad<Template[]>("/templates");
  const [code, setCode] = useState<string>();
  const template = data?.find((item) => item.code === code) ?? data?.[0];
  return (
    <div className="space-y-5">
      <Alert error={error} />
      {data && (
        <label className={`${labelClass} max-w-md`}>Email
          <select className={inputClass} value={template?.code} onChange={(e) => setCode(e.target.value)}>
            {data.map((item) => <option key={item.code} value={item.code}>{item.name}{item.is_custom ? " (your wording)" : ""}</option>)}
          </select>
        </label>
      )}
      {template && <TemplateEditor key={template.code} template={template} onSaved={reload} />}
    </div>
  );
}
