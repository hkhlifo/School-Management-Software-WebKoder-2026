"use client";

import { useEffect, useState } from "react";
import { parseApiResponse } from "@/lib/api";

export const inputClass =
  "mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none disabled:bg-slate-50 disabled:text-slate-500";
export const buttonClass =
  "rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50";
export const primaryClass =
  "rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50";
export const panelClass = "rounded-xl border border-slate-200 bg-white p-5";
export const labelClass = "block text-sm font-medium text-slate-700";

const dateTimeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
export const dateTime = (value: string) => dateTimeFormat.format(new Date(value));

/** One request to the communications API. Throws an Error with a message that can be shown. */
export async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1/admin/communications${path}`, {
    cache: "no-store",
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await parseApiResponse(response);
  if (response.ok) return data as T;
  if (response.status === 401 || response.status === 403) {
    throw new Error("A school admin or principal session is required.");
  }
  if (Array.isArray(data?.detail)) {
    const lines = data.detail.map(({ msg = "", loc = [] }: { msg?: string; loc?: (string | number)[] }) =>
      msg.startsWith("Value error, ") ? msg.slice(13) : `${String(loc.at(-1) ?? "").replaceAll("_", " ")}: ${msg}`);
    throw new Error(lines.join(" ") || "Check the form and try again.");
  }
  throw new Error(typeof data?.detail === "string" ? data.detail : "The request could not be completed.");
}

/** Load a path, and load it again when it changes or when reload() is called. */
export function useLoad<T>(path: string | null) {
  const [version, setVersion] = useState(0);
  const [result, setResult] = useState<{ path: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!path) return;
    let current = true;
    call<T>(path).then(
      (data) => { if (current) setResult({ path, data }); },
      (error: Error) => { if (current) setResult({ path, error: error.message }); },
    );
    return () => { current = false; };
  }, [path, version]);
  const shown = result?.path === path ? result : undefined;
  return { data: shown?.data, error: shown?.error, reload: () => setVersion((value) => value + 1) };
}

export type Message = { ok: boolean; text: string };

/** Run a change, show its result, and refresh the list after it worked. */
export function useAction(refresh: () => void) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>();
  async function run<T>(action: () => Promise<T>, done: string | ((result: T) => string)): Promise<T | undefined> {
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await action();
      setMessage({ ok: true, text: typeof done === "string" ? done : done(result) });
      refresh();
      return result;
    } catch (error) {
      setMessage({ ok: false, text: (error as Error).message });
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { busy, message, setMessage, run };
}

export function Alert({ message, error }: { message?: Message; error?: string }) {
  const text = message?.text ?? error;
  if (!text) return null;
  const ok = message?.ok ?? false;
  return (
    <p role={ok ? "status" : "alert"}
      className={`rounded-lg border p-3 text-sm ${ok ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-red-200 bg-red-50 text-red-800"}`}>
      {text}
    </p>
  );
}

export type EmailCounts = { queued: number; sent: number; failed: number; checking: number; skipped: number };

export function EmailSummary({ emails }: { emails: EmailCounts | null }) {
  const parts = emails
    ? ([
        [emails.sent, "sent"], [emails.queued, "waiting"], [emails.checking, "being checked"],
        [emails.failed, "failed"], [emails.skipped, "not needed"],
      ] as const).filter(([count]) => count > 0)
    : [];
  return <span>Emails: {parts.length ? parts.map(([count, label]) => `${count} ${label}`).join(", ") : "none yet"}</span>;
}

const badgeStyles: Record<string, string> = {
  PUBLISHED: "bg-emerald-50 text-emerald-800",
  SCHEDULED: "bg-blue-50 text-blue-800",
  CANCELLED: "bg-slate-100 text-slate-600",
  WITHDRAWN: "bg-amber-50 text-amber-800",
};

export function Badge({ status }: { status: string }) {
  const label = status.charAt(0) + status.slice(1).toLowerCase().replaceAll("_", " ");
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${badgeStyles[status] ?? "bg-slate-100 text-slate-700"}`}>
      {label}
    </span>
  );
}

export type Year = { id: string; name: string; status: string; start_date: string; end_date: string };
export type Options = {
  years: Year[];
  classes: { id: string; name: string }[];
  sections: { id: string; name: string; class_id: string; academic_year_id: string }[];
  subjects: { id: string; name: string; class_id: string | null }[];
};

export const currentYear = (options?: Options) =>
  options?.years.find((year) => year.status.toUpperCase() === "ACTIVE") ?? options?.years[0];
