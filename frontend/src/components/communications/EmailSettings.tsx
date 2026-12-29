"use client";

import { FormEvent, useState } from "react";
import { Alert, call, inputClass, labelClass, panelClass, primaryClass, useAction, useLoad } from "./shared";

const switches = [
  ["attendance_alerts_enabled", "Absence alerts", "Sent when a teacher submits the register with the student absent"],
  ["late_alerts_enabled", "Late arrival alerts", "Sent when the register shows the student late"],
  ["fee_reminders_enabled", "Fee reminders", "Sent before, on and after the due date, on the schedule below"],
  ["payment_confirmations_enabled", "Payment receipts", "Sent after a payment is confirmed, refunded or reversed"],
  ["homework_alerts_enabled", "Homework", "Sent when homework is assigned, changed or cancelled"],
  ["exam_alerts_enabled", "Exam schedules", "Sent when a schedule is published, changed or cancelled"],
  ["result_alerts_enabled", "Results", "Sent when results are published. Marks are never in the email"],
  ["announcements_enabled", "Announcements", "Sent only when you choose email for an announcement"],
] as const;

type Switch = (typeof switches)[number][0];
type Editable = Record<Switch, boolean> & {
  fee_schedule: { before_days: number[]; on_due_date: boolean; after_days: number[]; send_hour: number };
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
  daily_email_limit: number | null;
};
type Settings = Editable & {
  timezone: string;
  platform_daily_limit: number;
  sent_last_24_hours: number;
  email_enabled: boolean;
  external_dispatch_enabled: boolean;
  has_verified_sender: boolean;
};

const parseDays = (text: string) => text.split(/[\s,]+/).filter(Boolean).map(Number);

function SettingsForm({ saved, onSaved }: { saved: Settings; onSaved: () => void }) {
  const { busy, message, setMessage, run } = useAction(onSaved);
  const [form, setForm] = useState<Editable>(saved);
  const [before, setBefore] = useState(saved.fee_schedule.before_days.join(", "));
  const [after, setAfter] = useState(saved.fee_schedule.after_days.join(", "));

  function submit(event: FormEvent) {
    event.preventDefault();
    const before_days = parseDays(before);
    const after_days = parseDays(after);
    if ([...before_days, ...after_days].some((day) => !Number.isInteger(day) || day < 1)) {
      setMessage({ ok: false, text: "Write reminder days as whole numbers, such as 7, 3, 1." });
      return;
    }
    const body = {
      ...Object.fromEntries(switches.map(([key]) => [key, form[key]])),
      fee_schedule: { ...form.fee_schedule, before_days, after_days },
      quiet_hours_start: form.quiet_hours_start || null,
      quiet_hours_end: form.quiet_hours_end || null,
      daily_email_limit: form.daily_email_limit,
    };
    void run(() => call("/settings", "PUT", body), "Settings saved.");
  }

  const schedule = (change: Partial<Editable["fee_schedule"]>) =>
    setForm({ ...form, fee_schedule: { ...form.fee_schedule, ...change } });
  const ready = saved.external_dispatch_enabled && saved.has_verified_sender;

  return (
    <form onSubmit={submit} className="space-y-5">
      <section className={`rounded-xl border p-4 text-sm ${ready ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
        <p className="font-medium">{ready ? "This school is set up to send email." : "This school cannot send email yet."}</p>
        <ul className="mt-1 list-disc pl-5">
          <li>Verified sender address: {saved.has_verified_sender ? "yes" : "no. Register one on the Email senders page"}</li>
          <li>Email switched on by WebKoder: {saved.external_dispatch_enabled ? "yes" : "no"}</li>
          <li>Sent in the last 24 hours: {saved.sent_last_24_hours} of {Math.min(saved.platform_daily_limit, saved.daily_email_limit ?? saved.platform_daily_limit)}</li>
        </ul>
      </section>

      <fieldset className={panelClass}>
        <legend className="sr-only">Email types</legend>
        <h2 className="font-semibold text-slate-900">Which emails parents get</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {switches.map(([key, label, help]) => (
            <label key={key} className="flex items-start gap-3 text-sm">
              <input type="checkbox" className="mt-1" checked={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.checked })} />
              <span><span className="font-medium text-slate-900">{label}</span><br /><span className="text-slate-600">{help}</span></span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className={panelClass}>
        <legend className="sr-only">Fee reminder schedule</legend>
        <h2 className="font-semibold text-slate-900">Fee reminder schedule</h2>
        <p className="mt-1 text-sm text-slate-600">Reminders are sent only for fees with a confirmed due date and an unpaid balance.</p>
        <div className="mt-3 grid gap-4 sm:grid-cols-3">
          <label className={labelClass}>Days before the due date
            <input className={inputClass} value={before} placeholder="7, 3, 1" onChange={(e) => setBefore(e.target.value)} />
          </label>
          <label className={labelClass}>Days after the due date
            <input className={inputClass} value={after} placeholder="3, 7, 15" onChange={(e) => setAfter(e.target.value)} />
          </label>
          <label className={labelClass}>Send from
            <select className={inputClass} value={form.fee_schedule.send_hour} onChange={(e) => schedule({ send_hour: Number(e.target.value) })}>
              {Array.from({ length: 24 }, (_, hour) => <option key={hour} value={hour}>{String(hour).padStart(2, "0")}:00</option>)}
            </select>
          </label>
        </div>
        <label className="mt-3 flex items-center gap-2 text-sm text-slate-800">
          <input type="checkbox" checked={form.fee_schedule.on_due_date} onChange={(e) => schedule({ on_due_date: e.target.checked })} />
          Also remind on the due date
        </label>
      </fieldset>

      <fieldset className={panelClass}>
        <legend className="sr-only">Limits</legend>
        <h2 className="font-semibold text-slate-900">Quiet hours and daily limit</h2>
        <p className="mt-1 text-sm text-slate-600">Only payment receipts go out in quiet hours. Times use {saved.timezone}.</p>
        <div className="mt-3 grid gap-4 sm:grid-cols-3">
          <label className={labelClass}>Quiet from
            <input type="time" className={inputClass} value={form.quiet_hours_start ?? ""}
              onChange={(e) => setForm({ ...form, quiet_hours_start: e.target.value.slice(0, 5) || null })} />
          </label>
          <label className={labelClass}>Quiet until
            <input type="time" className={inputClass} value={form.quiet_hours_end ?? ""}
              onChange={(e) => setForm({ ...form, quiet_hours_end: e.target.value.slice(0, 5) || null })} />
          </label>
          <label className={labelClass}>Most emails in 24 hours (up to {saved.platform_daily_limit})
            <input type="number" min={0} className={inputClass} placeholder={String(saved.platform_daily_limit)} value={form.daily_email_limit ?? ""}
              onChange={(e) => setForm({ ...form, daily_email_limit: e.target.value === "" ? null : Number(e.target.value) })} />
          </label>
        </div>
      </fieldset>

      <Alert message={message} />
      <button type="submit" disabled={busy} className={primaryClass}>Save settings</button>
    </form>
  );
}

export default function EmailSettings() {
  const { data, error, reload } = useLoad<Settings>("/settings");
  if (error) return <Alert error={error} />;
  if (!data) return <p role="status" className="text-sm text-slate-600">Loading settings…</p>;
  return <SettingsForm saved={data} onSaved={reload} />;
}
