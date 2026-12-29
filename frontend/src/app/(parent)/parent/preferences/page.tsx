"use client";

import { useEffect, useState } from "react";
import { parseApiResponse } from "@/lib/api";

type Preference = { category: string; name: string; enabled: boolean; locked: boolean };

async function request(init?: RequestInit): Promise<Preference[]> {
  const response = await fetch("/api/v1/parent/email-preferences", { cache: "no-store", ...init });
  const body = await parseApiResponse(response);
  if (!response.ok) {
    throw new Error(typeof body?.detail === "string" ? body.detail : "Your choices could not be loaded or saved.");
  }
  return body as Preference[];
}

export default function EmailPreferencesPage() {
  const [items, setItems] = useState<Preference[]>();
  const [message, setMessage] = useState<{ ok: boolean; text: string }>();
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    request().then(setItems, (error: Error) => setMessage({ ok: false, text: error.message }));
  }, []);

  async function save() {
    if (!items) return;
    setSaving(true);
    setMessage(undefined);
    try {
      const enabled = Object.fromEntries(items.filter((item) => !item.locked).map((item) => [item.category, item.enabled]));
      setItems(await request({
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      }));
      setMessage({ ok: true, text: "Your choices are saved." });
    } catch (error) {
      setMessage({ ok: false, text: (error as Error).message });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <header>
        <h1 className="text-xl font-bold text-slate-900">Email preferences</h1>
        <p className="mt-1 text-sm text-slate-600">
          Choose which emails you want from the school. You can always see the same information in this portal, except announcements and exam dates.
        </p>
      </header>
      {message && (
        <p role={message.ok ? "status" : "alert"}
          className={`rounded-xl border p-3 text-sm ${message.ok ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-red-200 bg-red-50 text-red-800"}`}>
          {message.text}
        </p>
      )}
      {!items && !message && <p role="status" className="text-sm text-slate-600">Loading…</p>}
      {items && (
        <div className="divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white">
          {items.map((item) => (
            <label key={item.category} className="flex items-center justify-between gap-4 px-5 py-4 text-sm text-slate-900">
              <span>
                <span className="font-semibold">{item.name}</span>
                {item.locked && <span className="block text-xs text-slate-600">The school turned this off. Contact the school to change it.</span>}
              </span>
              <input type="checkbox" className="h-5 w-5 accent-emerald-600" checked={item.enabled} disabled={item.locked || saving}
                onChange={(e) => setItems(items.map((other) => (other.category === item.category ? { ...other, enabled: e.target.checked } : other)))} />
            </label>
          ))}
        </div>
      )}
      {items && (
        <button type="button" onClick={save} disabled={saving}
          className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
          Save choices
        </button>
      )}
    </div>
  );
}
