"use client";

import { FormEvent, useState } from "react";
import { parseApiResponse } from "@/lib/api";

const inputClass = "mt-1 block w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900";
const labelClass = "block text-[11px] font-semibold text-slate-700";
const buttonClass =
  "rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50";

type Report = { onDone: (text: string) => void; onError: (text: string) => void };

/** Send one change and report the result to the page. Returns whether it worked. */
function useSubmit({ onDone, onError }: Report) {
  const [busy, setBusy] = useState(false);
  async function submit(path: string, body: object, done: (data: any) => string): Promise<boolean> {
    setBusy(true);
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await parseApiResponse(response);
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the form and try again.");
      onDone(done(data));
      return true;
    } catch (error) {
      onError((error as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, submit };
}

/** Confirm the real due date for a class or the whole year. Reminder emails are sent only for confirmed dates. */
export function DueDatePanel({ years, classes, unconfirmed, ...report }: Report & {
  years: { id: string; name: string }[];
  classes: { id: string; name: string }[];
  unconfirmed: number;
}) {
  const { busy, submit } = useSubmit(report);
  const [yearId, setYearId] = useState("");
  const [classId, setClassId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const year = yearId || years[0]?.id;
  if (!year) return null;

  function confirmDate(event: FormEvent) {
    event.preventDefault();
    const scope = classes.find((item) => item.id === classId)?.name ?? "every class";
    if (!window.confirm(`Set ${dueDate} as the fee due date for ${scope}? This replaces the date on every unpaid fee there.`)) return;
    void submit(
      "/api/v1/fee-ledgers/due-date",
      { academic_year_id: year, class_id: classId || null, due_date: dueDate },
      (data) => `Due date set for ${data.updated} student(s).${data.needs_amount
        ? ` ${data.needs_amount} skipped: their fee amount does not match the fee structure. Set it in the student's row.` : ""}`,
    );
  }

  return (
    <form onSubmit={confirmDate} className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4">
      <div className="min-w-56 flex-1">
        <h2 className="text-sm font-bold text-slate-900">Fee due date</h2>
        <p className="mt-0.5 text-[11px] text-slate-600">
          Reminder emails are sent only after you confirm the date.
          {unconfirmed > 0 && <strong className="text-amber-800"> {unconfirmed} student(s) in this list are not confirmed.</strong>}
        </p>
      </div>
      <label className={labelClass}>Year
        <select className={inputClass} value={year} onChange={(e) => setYearId(e.target.value)}>
          {years.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <label className={labelClass}>Class
        <select className={inputClass} value={classId} onChange={(e) => setClassId(e.target.value)}>
          <option value="">Every class</option>
          {classes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <label className={labelClass}>Due date
        <input required type="date" className={inputClass} value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
      </label>
      <button type="submit" disabled={busy} className={buttonClass}>Confirm due date</button>
    </form>
  );
}

/** Correct one student's fee amount and due date. */
export function LedgerFeeForm({ ledger, ...report }: Report & {
  ledger: { student_id: string; academic_year_id: string; total_amount: number | string; due_date: string; due_date_confirmed: boolean };
}) {
  const { busy, submit } = useSubmit(report);
  const [amount, setAmount] = useState(String(Number(ledger.total_amount)));
  const [dueDate, setDueDate] = useState(ledger.due_date);

  function save(event: FormEvent) {
    event.preventDefault();
    void submit(
      "/api/v1/fee-ledgers",
      { student_id: ledger.student_id, academic_year_id: ledger.academic_year_id, total_amount: amount, due_date: dueDate },
      () => "Fee amount and due date saved.",
    );
  }

  return (
    <form onSubmit={save} className="flex flex-wrap items-end gap-3 border-t border-slate-200 pt-3">
      <label className={labelClass}>Total fee (₹)
        <input required type="number" min={0} step="0.01" className={inputClass} value={amount} onChange={(e) => setAmount(e.target.value)} />
      </label>
      <label className={labelClass}>Due date
        <input required type="date" className={inputClass} value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
      </label>
      <button type="submit" disabled={busy} className={buttonClass}>
        {ledger.due_date_confirmed ? "Save fee and date" : "Confirm fee and date"}
      </button>
    </form>
  );
}

/** Record a full refund, or reverse a payment that was entered by mistake or bounced. */
export function ReversePayment({ payment, ...report }: Report & {
  payment: { id: string; receipt_number: string; amount: number | string };
}) {
  const { busy, submit } = useSubmit(report);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ kind: "REFUND", reason: "", reference: "" });
  const amount = `₹${Number(payment.amount).toLocaleString("en-IN")}`;

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="text-[10px] font-semibold text-rose-700 hover:underline">
        Refund or reverse
      </button>
    );
  }

  async function reverse(event: FormEvent) {
    event.preventDefault();
    if (!window.confirm(`${form.kind === "REFUND" ? "Record a refund of" : "Reverse"} ${amount} for ${payment.receipt_number}? This cannot be undone.`)) return;
    const worked = await submit(
      `/api/v1/fee-payments/${payment.id}/reverse`,
      { ...form, reference: form.reference.trim() || null },
      () => `${payment.receipt_number} is ${form.kind === "REFUND" ? "refunded" : "reversed"}. The balance is updated.`,
    );
    if (worked) setOpen(false);
  }

  return (
    <form onSubmit={reverse} className="mt-2 w-full space-y-2 rounded-lg border border-rose-200 bg-rose-50/50 p-2">
      <p className="text-[11px] text-slate-700">This records the full amount, {amount}. It does not move money. Return online payments in your payment gateway.</p>
      <div className="grid gap-2 sm:grid-cols-3">
        <label className={labelClass}>Type
          <select className={inputClass} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            <option value="REFUND">Refund to the parent</option>
            <option value="REVERSAL">Reversal (mistake or bounced cheque)</option>
          </select>
        </label>
        <label className={labelClass}>Reason
          <input required minLength={3} maxLength={255} className={inputClass} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
        </label>
        <label className={labelClass}>Bank reference (optional)
          <input maxLength={100} className={inputClass} value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} />
        </label>
      </div>
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className={`${buttonClass} !text-rose-700`}>Confirm</button>
        <button type="button" className={buttonClass} onClick={() => setOpen(false)}>Close</button>
      </div>
    </form>
  );
}
