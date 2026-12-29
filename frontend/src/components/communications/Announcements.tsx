"use client";

import { FormEvent, useState } from "react";
import {
  Alert, Badge, EmailCounts, EmailSummary, Options, buttonClass, call, currentYear, dateTime, inputClass, labelClass,
  panelClass, primaryClass, useAction, useLoad,
} from "./shared";

type Announcement = {
  id: string;
  title: string;
  content: string;
  status: "SCHEDULED" | "PUBLISHED" | "CANCELLED";
  target_audience: string;
  class_ids: string[];
  section_ids: string[];
  send_email: boolean;
  published_at: string;
  sender_name: string | null;
  emails: EmailCounts;
};

const audiences = [
  { value: "PARENTS", label: "Parents" },
  { value: "ALL", label: "Everyone (parents and teachers)" },
  { value: "TEACHERS", label: "Teachers" },
];
const newKey = () => `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
const emptyForm = () => ({
  title: "", content: "", target_audience: "PARENTS", class_ids: [] as string[], section_ids: [] as string[],
  send_email: false, publish_at: "", request_key: newKey(),
});

export default function Announcements({ options }: { options?: Options }) {
  const { data, error, reload } = useLoad<Announcement[]>("/announcements");
  const { busy, message, run } = useAction(reload);
  const [form, setForm] = useState(emptyForm);
  const forParents = form.target_audience !== "TEACHERS";
  const year = currentYear(options);
  const className = (id: string) => options?.classes.find((item) => item.id === id)?.name ?? "Class";
  const sections = options?.sections.filter((section) => section.academic_year_id === year?.id) ?? [];
  const sectionName = (id: string) => {
    const section = options?.sections.find((item) => item.id === id);
    return section ? `${className(section.class_id)} ${section.name}` : "Section";
  };

  function toggle(field: "class_ids" | "section_ids", id: string) {
    const chosen = form[field];
    setForm({ ...form, [field]: chosen.includes(id) ? chosen.filter((item) => item !== id) : [...chosen, id] });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const result = await run(
      () => call<Announcement>("/announcements", "POST", {
        ...form,
        send_email: forParents && form.send_email,
        class_ids: forParents ? form.class_ids : [],
        section_ids: forParents ? form.section_ids : [],
        publish_at: form.publish_at ? new Date(form.publish_at).toISOString() : null,
      }),
      (saved) => (saved.status === "SCHEDULED" ? `Scheduled for ${dateTime(saved.published_at)}.` : "Announcement published."),
    );
    if (result) setForm(emptyForm());
  }

  return (
    <div className="space-y-5">
      <form onSubmit={submit} className={`${panelClass} space-y-4`}>
        <h2 className="font-semibold text-slate-900">New announcement</h2>
        <label className={labelClass}>Title
          <input required maxLength={200} className={inputClass} value={form.title}
            onChange={(e) => setForm({ ...form, title: e.target.value })} />
        </label>
        <label className={labelClass}>Message
          <textarea required maxLength={4000} rows={6} className={inputClass} value={form.content}
            onChange={(e) => setForm({ ...form, content: e.target.value })} />
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className={labelClass}>For
            <select className={inputClass} value={form.target_audience}
              onChange={(e) => setForm({ ...form, target_audience: e.target.value })}>
              {audiences.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select>
          </label>
          <label className={labelClass}>Publish at (your local time). Leave empty for now
            <input type="datetime-local" className={inputClass} value={form.publish_at}
              onChange={(e) => setForm({ ...form, publish_at: e.target.value })} />
          </label>
        </div>
        {forParents && (
          <>
            <fieldset>
              <legend className="text-sm font-medium text-slate-700">Classes and sections. Choose none for the whole school</legend>
              <div className="mt-2 grid max-h-48 grid-cols-2 gap-x-4 gap-y-1 overflow-y-auto rounded-lg border border-slate-200 p-3 text-sm text-slate-800 sm:grid-cols-4">
                {options?.classes.map((item) => (
                  <label key={item.id} className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={form.class_ids.includes(item.id)} onChange={() => toggle("class_ids", item.id)} />
                    {item.name}
                  </label>
                ))}
                {sections.map((section) => (
                  <label key={section.id} className="flex items-center gap-2">
                    <input type="checkbox" checked={form.section_ids.includes(section.id)} onChange={() => toggle("section_ids", section.id)} />
                    {sectionName(section.id)}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="flex items-center gap-2 text-sm text-slate-800">
              <input type="checkbox" checked={form.send_email} onChange={(e) => setForm({ ...form, send_email: e.target.checked })} />
              Email this to parents. Parents see announcements only by email
            </label>
          </>
        )}
        <Alert message={message} />
        <button type="submit" disabled={busy} className={primaryClass}>
          {form.publish_at ? "Schedule announcement" : "Publish announcement"}
        </button>
      </form>

      <Alert error={error} />
      {data?.length === 0 && <p className="text-sm text-slate-600">No announcements yet.</p>}
      {data?.map((item) => (
        <article key={item.id} className={panelClass}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="font-semibold text-slate-900">{item.title} <Badge status={item.status} /></h3>
              <p className="mt-1 text-xs text-slate-600">
                {audiences.find((entry) => entry.value === item.target_audience)?.label ?? item.target_audience}
                {item.class_ids.length + item.section_ids.length > 0
                  && ` · ${[...item.class_ids.map(className), ...item.section_ids.map(sectionName)].join(", ")}`}
                {` · ${dateTime(item.published_at)}`}{item.sender_name && ` · by ${item.sender_name}`}
              </p>
            </div>
            {item.status !== "CANCELLED" && (
              <button type="button" disabled={busy} className={`${buttonClass} !text-red-700`}
                onClick={() => window.confirm("Cancel this announcement? Emails already sent cannot be recalled.")
                  && run(() => call(`/announcements/${item.id}/cancel`, "POST"), "Announcement cancelled.")}>
                Cancel
              </button>
            )}
          </div>
          <p className="mt-3 whitespace-pre-wrap text-sm text-slate-800">{item.content}</p>
          {item.send_email && <p className="mt-3 text-xs text-slate-600"><EmailSummary emails={item.emails} /></p>}
        </article>
      ))}
    </div>
  );
}
