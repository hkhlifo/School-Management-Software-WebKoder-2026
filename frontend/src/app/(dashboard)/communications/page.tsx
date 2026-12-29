"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

const eventLabels = {
  EMAIL_VERIFICATION_INVITATION: "Email verification invitation",
  EMAIL_VERIFICATION_REMINDER: "Email verification reminder",
  ATTENDANCE_ABSENCE: "Attendance absence",
  PAYMENT_CONFIRMATION: "Payment confirmation",
  PUSH_NOTIFICATION_SIMULATION: "Push simulation",
  FEE_REMINDER_SCAN: "Automatic fee reminder scan",
  SCHOOL_EMAIL: "School email",
  SCHOOL_EMAIL_FANOUT: "School email list",
  FEE_EMAIL_SCAN: "Fee email scan",
};

const queueCards = [
  { key: "pending", label: "Pending", style: "border-slate-200 text-slate-900" },
  { key: "processing", label: "Processing", style: "border-blue-200 text-blue-900" },
  { key: "held", label: "Held for review", style: "border-amber-200 text-amber-900" },
  { key: "failed", label: "Failed", style: "border-red-200 text-red-900" },
] as const;

const statuses = ["PENDING", "PROCESSING", "PROCESSED", "CANCELLED", "HELD", "FAILED"];
const provenanceLabels: Record<string, string> = {
  SIMULATED: "Simulation",
  REAL: "Provider",
  LEGACY_UNKNOWN: "Legacy (unknown)",
};

type Workflow = {
  id: string;
  event_type: keyof typeof eventLabels;
  status: string;
  created_at: string;
};

type Dashboard = {
  queue: Record<(typeof queueCards)[number]["key"], number>;
  workflows: Workflow[];
  deliveries: (Workflow & { channel: string; provenance: string; attempt_number: number })[];
};

const panelClass = "overflow-hidden rounded-xl border border-slate-200 bg-white";
const headerCell = "px-5 py-3 text-left font-medium";
const cell = "px-5 py-3 align-top";
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function statusLabel(value: string) {
  return value.charAt(0) + value.slice(1).toLowerCase().replaceAll("_", " ");
}

export default function CommunicationDashboard() {
  const [event, setEvent] = useState("");
  const [status, setStatus] = useState("");
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<{ key: string; data?: Dashboard; error?: string }>();
  const requestKey = JSON.stringify([event, status, reload]);
  const current = result?.key === requestKey ? result : undefined;

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams();
    if (event) query.set("event_type", event);
    if (status) query.set("status", status);
    async function load() {
      try {
        const response = await fetch(`/api/v1/admin/communications/dashboard?${query}`, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (response.status === 401 || response.status === 403) {
          if (!controller.signal.aborted) {
            setResult({ key: requestKey, error: "A school admin session is required to view communications." });
          }
          return;
        }
        if (!response.ok) throw new Error("Dashboard request failed");
        const data: Dashboard = await response.json();
        if (!controller.signal.aborted) setResult({ key: requestKey, data });
      } catch {
        if (!controller.signal.aborted) {
          setResult({
            key: requestKey,
            error: "Communication activity could not be loaded. Try refreshing.",
          });
        }
      }
    }
    void load();
    return () => controller.abort();
  }, [event, status, requestKey]);

  const data = current?.data;
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Communications</h1>
        <div className="flex flex-wrap items-center gap-4 text-sm font-medium">
          <Link href="/communications/school" className="text-indigo-700 hover:underline">Announcements, exams, results and settings</Link>
          <Link href="/communications/email-senders" className="text-indigo-700 hover:underline">Email senders</Link>
          <Link href="/email-verification" className="text-indigo-700 hover:underline">Email verification</Link>
          <Link href="/fees" className="text-indigo-700 hover:underline">Fees</Link>
          <button type="button" onClick={() => setReload((value) => value + 1)}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-slate-800 hover:bg-slate-50">
            Refresh
          </button>
        </div>
      </header>

      {data && (
        <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="School-wide workflow counts">
          {queueCards.map(({ key, label, style }) => (
            <div key={key} className={`rounded-xl border bg-white p-4 ${style}`}>
              <dt className="text-sm font-medium">{label}</dt>
              <dd className="mt-2 text-3xl font-semibold tabular-nums">{data.queue[key].toLocaleString()}</dd>
            </div>
          ))}
        </dl>
      )}

      <section className={panelClass} aria-labelledby="workflows-heading" aria-busy={!current}>
        <div className="flex flex-wrap items-end justify-between gap-4 p-5">
          <div>
            <h2 id="workflows-heading" className="font-semibold text-slate-900">Recent workflows</h2>
            <p className="mt-1 text-sm text-slate-600">Processed means the worker finished handling the event.</p>
          </div>
          <div className="flex flex-wrap gap-3">
            <label className="grid gap-1 text-xs font-medium text-slate-700">
              Event
              <select value={event} onChange={(change) => setEvent(change.target.value)}
                className="max-w-full rounded-lg border border-slate-300 bg-white px-2 py-2 text-sm">
                <option value="">All events</option>
                {Object.entries(eventLabels).map(([value, label]) =>
                  <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="grid gap-1 text-xs font-medium text-slate-700">
              Status
              <select value={status} onChange={(change) => setStatus(change.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2 py-2 text-sm">
                <option value="">All statuses</option>
                {statuses.map((value) => <option key={value} value={value}>{statusLabel(value)}</option>)}
              </select>
            </label>
          </div>
        </div>
        {!current && <p role="status" className="px-5 pb-5 text-sm text-slate-600">Loading communications…</p>}
        {current?.error && <p role="alert" className="mx-5 mb-5 rounded-lg bg-red-50 p-3 text-sm text-red-800">{current.error}</p>}
        {data && (data.workflows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-labelledby="workflows-heading">
              <thead className="bg-slate-50 text-slate-600">
                <tr><th scope="col" className={headerCell}>Event</th><th scope="col" className={headerCell}>Status</th><th scope="col" className={headerCell}>Created</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-800">
                {data.workflows.map((record) => (
                  <tr key={record.id}>
                    <td className={cell}>{eventLabels[record.event_type]}</td>
                    <td className={cell}>{statusLabel(record.status)}</td>
                    <td className={cell}><time dateTime={record.created_at}>{dateFormat.format(new Date(record.created_at))}</time></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="px-5 pb-5 text-sm text-slate-600">No workflows match these filters.</p>)}
      </section>

      {data && (
        <section className={panelClass} aria-labelledby="deliveries-heading">
          <div className="p-5">
            <h2 id="deliveries-heading" className="font-semibold text-slate-900">Recent delivery attempts</h2>
            <p className="mt-1 text-sm text-slate-600">School-wide history. Workflow filters apply only to the table above.</p>
          </div>
          {data.deliveries.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-sm" aria-labelledby="deliveries-heading">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>{["Event", "Channel", "Source", "Status", "Attempt", "Created"].map((heading) =>
                    <th key={heading} scope="col" className={headerCell}>{heading}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-800">
                  {data.deliveries.map((record) => (
                    <tr key={record.id}>
                      <td className={cell}>{eventLabels[record.event_type]}</td>
                      <td className={cell}>{statusLabel(record.channel)}</td>
                      <td className={cell}>{provenanceLabels[record.provenance] ?? "Unknown"}</td>
                      <td className={cell}>{statusLabel(record.status)}</td>
                      <td className={cell}>{record.attempt_number}</td>
                      <td className={cell}><time dateTime={record.created_at}>{dateFormat.format(new Date(record.created_at))}</time></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="px-5 pb-5 text-sm text-slate-600">No delivery attempts recorded.</p>}
        </section>
      )}
    </div>
  );
}
