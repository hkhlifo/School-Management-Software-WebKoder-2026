"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";

type DnsRecord = { type: string; name: string; value: string };
type Sender = {
  id: string;
  display_name: string;
  from_email: string;
  reply_to_email: string | null;
  status: string;
  is_default: boolean;
  is_active: boolean;
  domain: string | null;
  ses_verified: boolean;
  dkim_status: string | null;
  ownership_verified: boolean;
  tenant_sending_status: string | null;
  associated: boolean;
  readiness_checked_at: string | null;
  dns_records: DnsRecord[];
  managed: boolean;
};
type ManagedOption = { domain: string | null; reply_to: string | null };

const API = "/api/v1/admin/email-senders";
const inputClass = "w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none";
const buttonClass = "rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50";

async function call(path: string, init?: RequestInit): Promise<unknown> {
  const response = await fetch(path, { cache: "no-store", ...init });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : "The request could not be completed.";
    throw new Error(response.status === 401 || response.status === 403 ? "A school admin session is required." : detail);
  }
  return body;
}

function Check({ ok, label }: { ok: boolean; label: string }) {
  return (
    <li className={ok ? "text-emerald-700" : "text-slate-500"}>
      {ok ? "✓" : "○"} {label}
    </li>
  );
}

export default function EmailSendersPage() {
  const [senders, setSenders] = useState<Sender[]>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ display_name: "", from_email: "", reply_to_email: "" });
  const [managed, setManaged] = useState<ManagedOption>();
  const [managedForm, setManagedForm] = useState({ display_name: "", local_part: "office" });

  const load = useCallback(async () => {
    try {
      setSenders((await call(API)) as Sender[]);
      setManaged((await call(`${API}/managed`)) as ManagedOption);
      setError(undefined);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(path: string, body?: object) {
    setBusy(true);
    try {
      await call(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined,
      });
      await load();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function register(event: FormEvent) {
    event.preventDefault();
    const ok = await act(API, { ...form, reply_to_email: form.reply_to_email.trim() || null });
    if (ok) setForm({ display_name: "", from_email: "", reply_to_email: "" });
  }

  async function registerManaged(event: FormEvent) {
    event.preventDefault();
    if (await act(`${API}/managed`, managedForm)) setManagedForm({ display_name: "", local_part: "office" });
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Email senders</h1>
        <Link href="/communications" className="text-sm font-medium text-indigo-700 hover:underline">Communications</Link>
      </header>
      <p className="text-sm text-slate-600">
        School email is sent from a domain your school controls. Register an address, publish the DNS records shown,
        then check the status. Sending starts only after every check passes.
      </p>
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}

      <form onSubmit={register} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-5 sm:grid-cols-3">
        <label className="text-sm text-slate-700">Display name
          <input required maxLength={150} className={inputClass} value={form.display_name}
            onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
        </label>
        <label className="text-sm text-slate-700">From address
          <input required type="email" className={inputClass} placeholder="office@yourschool.edu.in" value={form.from_email}
            onChange={(e) => setForm({ ...form, from_email: e.target.value })} />
        </label>
        <label className="text-sm text-slate-700">Reply-To (optional, same domain)
          <input type="email" className={inputClass} value={form.reply_to_email}
            onChange={(e) => setForm({ ...form, reply_to_email: e.target.value })} />
        </label>
        <div className="sm:col-span-3">
          <button type="submit" disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
            Register sender
          </button>
        </div>
      </form>

      {managed?.domain && (
        <form onSubmit={registerManaged} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-5 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <h2 className="font-semibold text-slate-900">No domain of your own? Use a WebKoder address</h2>
            <p className="mt-1 text-sm text-slate-600">
              WebKoder publishes the DNS records for you. Sending starts after the same checks pass.
              {managed.reply_to
                ? ` Replies go to ${managed.reply_to}, the contact address in your school profile.`
                : " Add a contact email to your school profile first, or parents cannot reply."}
            </p>
          </div>
          <label className="text-sm text-slate-700">Display name
            <input required maxLength={150} className={inputClass} value={managedForm.display_name}
              onChange={(e) => setManagedForm({ ...managedForm, display_name: e.target.value })} />
          </label>
          <label className="text-sm text-slate-700">Address
            <span className="flex items-center gap-2">
              <input required maxLength={40} pattern="[A-Za-z0-9.\-]+" className={inputClass} value={managedForm.local_part}
                onChange={(e) => setManagedForm({ ...managedForm, local_part: e.target.value })} />
              <span className="text-slate-600">@{managed.domain}</span>
            </span>
          </label>
          <div className="sm:col-span-2">
            <button type="submit" disabled={busy} className={buttonClass}>Register WebKoder address</button>
          </div>
        </form>
      )}

      {senders?.length === 0 && <p className="text-sm text-slate-600">No sender is registered yet.</p>}
      {senders?.map((sender) => (
        <section key={sender.id} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="font-semibold text-slate-900">{sender.display_name} &lt;{sender.from_email}&gt;</h2>
              <p className="text-sm text-slate-600">
                Status: {sender.status.toLowerCase()}{sender.is_default ? " · default sender" : ""}
                {sender.reply_to_email ? ` · replies to ${sender.reply_to_email}` : ""}
              </p>
            </div>
            {sender.status !== "REVOKED" && (
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy} className={buttonClass} onClick={() => act(`${API}/${sender.id}/sync`)}>Check status</button>
                {sender.status === "VERIFIED" && !sender.is_default && (
                  <button type="button" disabled={busy} className={buttonClass} onClick={() => act(`${API}/${sender.id}/default`)}>Make default</button>
                )}
                <button type="button" disabled={busy} className={`${buttonClass} !text-red-700`}
                  onClick={() => window.confirm("Revoke this sender? Sending from it stops immediately.") && act(`${API}/${sender.id}/revoke`)}>
                  Revoke
                </button>
              </div>
            )}
          </div>
          {sender.status !== "REVOKED" && (
            <ul className="grid gap-1 text-sm sm:grid-cols-2">
              <Check ok={sender.ownership_verified} label="School ownership record found" />
              <Check ok={sender.ses_verified} label="Domain verified by Amazon SES" />
              <Check ok={sender.dkim_status === "SUCCESS"} label="DKIM signing active" />
              <Check ok={sender.associated && ["ENABLED", "REINSTATED"].includes(sender.tenant_sending_status ?? "")}
                label="School sending account ready" />
            </ul>
          )}
          {sender.managed && sender.status !== "REVOKED" && sender.status !== "VERIFIED" && (
            <p className="text-sm text-slate-600">WebKoder publishes these records. You do not need to do anything.</p>
          )}
          {sender.dns_records.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-500"><tr><th className="py-1 pr-3">Type</th><th className="py-1 pr-3">Name</th><th className="py-1">Value</th></tr></thead>
                <tbody className="font-mono text-slate-800">
                  {sender.dns_records.map((record) => (
                    <tr key={`${record.type}-${record.name}`} className="border-t border-slate-100">
                      <td className="py-1 pr-3">{record.type}</td>
                      <td className="break-all py-1 pr-3">{record.name}</td>
                      <td className="break-all py-1">{record.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
