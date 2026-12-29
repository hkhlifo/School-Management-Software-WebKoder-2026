"use client";

import { useState } from "react";
import { Alert, buttonClass, call, dateTime, inputClass, labelClass, useAction, useLoad } from "./shared";

type EmailRecord = {
  id: string;
  template: string;
  student_name: string | null;
  status: string;
  reason: string | null;
  can_retry: boolean;
  created_at: string;
};

const statusLabels: Record<string, string> = {
  PENDING: "Waiting",
  PROCESSING: "Sending",
  PROCESSED: "Sent",
  HELD: "Being checked",
  FAILED: "Failed",
  CANCELLED: "Not needed",
};

const reasonLabels: Record<string, string> = {
  ATTEMPTS_EXHAUSTED: "Several tries failed",
  SENDER_NOT_READY: "The sender address is not ready",
  SENDER_IDENTITY_UNVERIFIED: "No verified sender address",
  COMPOSE_FAILED: "The email could not be written",
  UNKNOWN_OUTCOME: "Waiting for proof that it was sent",
  PREVIOUS_SUBMISSION_UNCERTAIN: "Waiting for proof that it was sent",
  SOURCE_CHANGED: "The record changed, so this email was out of date",
  SOURCE_MISSING: "The record no longer exists",
  TOO_OLD: "Too old to be useful",
  PAST_DUE: "The date has passed",
  FEE_SETTLED: "The fee was paid",
  PAYMENT_REVERSED: "The payment was reversed",
  NOT_IN_AUDIENCE: "The student left this class",
  STUDENT_INACTIVE: "The student is not active",
  RECIPIENT_SUPPRESSED: "The address bounced or complained",
  RECIPIENT_PREFERENCE_DISABLED: "The parent turned these emails off",
  RECIPIENT_NOT_ELIGIBLE: "This parent may not receive it",
  EXTERNAL_DISPATCH_DISABLED: "Email is off for this school",
  SCHOOL_EVENT_DISABLED: "This email type is off in Settings",
  SCHOOL_CHANNEL_DISABLED: "Email is off for this school",
  EMAIL_NOT_VERIFIED: "The parent has not verified the address",
};

const readable = (code: string) => {
  const text = code.toLowerCase().replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export default function SentEmails() {
  const [status, setStatus] = useState("");
  const { data, error, reload } = useLoad<EmailRecord[]>(`/emails?limit=100${status ? `&status=${status}` : ""}`);
  const { busy, message, run } = useAction(reload);

  function retry(eventIds?: string[]) {
    void run(
      () => call<{ retried: number }>("/retry", "POST", eventIds ? { event_ids: eventIds } : {}),
      ({ retried }) => (retried ? `${retried} email${retried === 1 ? "" : "s"} queued again.` : "Nothing could be retried."),
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className={labelClass}>Status
          <select className={inputClass} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <div className="flex gap-2">
          <button type="button" className={buttonClass} onClick={reload}>Refresh</button>
          <button type="button" disabled={busy} className={buttonClass}
            onClick={() => window.confirm("Queue every failed email that can be retried?") && retry()}>
            Retry all failed
          </button>
        </div>
      </div>
      <Alert message={message} error={error} />
      {data?.length === 0 && <p className="text-sm text-slate-600">No emails here.</p>}
      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-600">
              <tr>{["Email", "Student", "Status", "Created", ""].map((heading) => <th key={heading} className="px-4 py-3 font-medium">{heading}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-slate-800">
              {data.map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-3">{row.template}</td>
                  <td className="px-4 py-3">{row.student_name ?? "—"}</td>
                  <td className="px-4 py-3">
                    {statusLabels[row.status] ?? readable(row.status)}
                    {row.reason && row.status !== "PROCESSED" && (
                      <p className="text-xs text-slate-600">{reasonLabels[row.reason] ?? readable(row.reason)}</p>
                    )}
                  </td>
                  <td className="px-4 py-3">{dateTime(row.created_at)}</td>
                  <td className="px-4 py-3 text-right">
                    {row.can_retry && (
                      <button type="button" disabled={busy} className={buttonClass} onClick={() => retry([row.id])}>Retry</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-slate-600">Shows the latest 100. Sent means Amazon accepted the email. A bounce can still follow.</p>
    </div>
  );
}
