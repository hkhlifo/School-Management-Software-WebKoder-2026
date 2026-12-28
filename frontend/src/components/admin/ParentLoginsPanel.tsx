"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Check, Copy, Key, Loader2, Plus, ShieldAlert, Users } from "lucide-react";
import { parseApiResponse } from "@/lib/api";

interface Guardian {
  id: string;
  display_name: string;
  relationship_type: string;
  contact_phone?: string | null;
  contact_email?: string | null;
  login_id?: string | null;
  login_pending: boolean;
}

interface ParentLogin {
  name: string;
  login_id: string;
  temporary_password: string | null;
  school_code: string | null;
}

interface LoginForm {
  guardianId: string | null; // null adds a new parent
  name: string;
  relationship: string;
  loginId: string;
}

const RELATIONSHIPS = [
  { value: "FATHER", label: "Father" },
  { value: "MOTHER", label: "Mother" },
  { value: "LEGAL_GUARDIAN", label: "Legal Guardian" },
];

const inputClass =
  "w-full px-3 py-2 bg-white border border-slate-200 rounded-lg text-slate-900 focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500";
const smallButton =
  "px-2.5 py-1.5 text-[11px] font-semibold rounded-lg border transition-colors disabled:opacity-50";

async function callApi(url: string, options?: RequestInit) {
  const res = await fetch(url, options);
  const body = await parseApiResponse(res);
  if (!res.ok) {
    const message = typeof body?.detail === "string" ? body.detail : body?.error?.message;
    throw new Error(message || `Request failed (${res.status}).`);
  }
  return body;
}

export default function ParentLoginsPanel({ studentId }: { studentId: string }) {
  const [guardians, setGuardians] = useState<Guardian[] | null>(null);
  const [form, setForm] = useState<LoginForm | null>(null);
  const [login, setLogin] = useState<ParentLogin | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const loginsUrl = `/api/v1/students/${encodeURIComponent(studentId)}/parent-logins`;

  const loadGuardians = useCallback(async () => {
    try {
      const body = await callApi(`/api/v1/students/${encodeURIComponent(studentId)}`);
      setGuardians(body.data.guardians);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not load the parents.");
      setGuardians([]);
    }
  }, [studentId]);

  useEffect(() => {
    loadGuardians();
  }, [loadGuardians]);

  const run = async (url: string, options: RequestInit) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    setLogin(null);
    setCopied(false);
    try {
      const body = await callApi(url, options);
      setForm(null);
      if (body.data.temporary_password) setLogin(body.data);
      else setNotice(body.message);
      await loadGuardians();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  const handleCreate = (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    run(loginsUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        login_id: form.loginId.trim(),
        ...(form.guardianId
          ? { guardian_relationship_id: form.guardianId }
          : { full_name: form.name.trim(), relationship_type: form.relationship }),
      }),
    });
  };

  const handleReset = (guardian: Guardian) => {
    if (!confirm(`Reset the password for ${guardian.display_name}? The current password will stop working.`)) return;
    run(`${loginsUrl}/${encodeURIComponent(guardian.id)}/reset-password`, { method: "POST" });
  };

  const handleRemove = (guardian: Guardian) => {
    if (!confirm(`Remove ${guardian.display_name}'s access to this student in the parent portal?`)) return;
    run(`${loginsUrl}/${encodeURIComponent(guardian.id)}`, { method: "DELETE" });
  };

  const loginPage = login
    ? `${window.location.origin}/login${login.school_code ? `?school=${encodeURIComponent(login.school_code)}` : ""}`
    : "";

  const copyLogin = () => {
    if (!login) return;
    navigator.clipboard.writeText(
      `Login page: ${loginPage}\nLogin ID: ${login.login_id}\nTemporary password: ${login.temporary_password}`
    );
    setCopied(true);
  };

  return (
    <div className="p-4 bg-slate-50 rounded-xl border border-slate-200/80 space-y-3 text-xs">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 font-bold text-slate-800">
          <Users className="w-3.5 h-3.5 text-slate-500" />
          Parents &amp; Portal Logins
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => setForm({ guardianId: null, name: "", relationship: "FATHER", loginId: "" })}
          className={`${smallButton} inline-flex items-center gap-1 text-indigo-700 bg-indigo-50 border-indigo-200 hover:bg-indigo-100`}
        >
          <Plus className="w-3 h-3" />
          Add parent
        </button>
      </div>

      {error && (
        <div role="alert" className="p-2.5 bg-red-50 border border-red-200 rounded-lg text-red-700">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="p-2.5 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-800">
          {notice}
        </div>
      )}

      {login && (
        <div role="status" className="p-3 bg-white border border-emerald-200 rounded-lg space-y-2">
          <div className="font-bold text-slate-900">Login for {login.name}</div>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            <dt className="text-slate-500">Login page</dt>
            <dd className="font-mono text-slate-900 break-all">{loginPage}</dd>
            <dt className="text-slate-500">Login ID</dt>
            <dd className="font-mono text-slate-900 break-all">{login.login_id}</dd>
            <dt className="text-slate-500">Temporary password</dt>
            <dd className="font-mono font-semibold text-slate-900 break-all">{login.temporary_password}</dd>
          </dl>
          <div className="flex items-start gap-2 text-[11px] text-amber-800">
            <ShieldAlert className="w-3.5 h-3.5 shrink-0 mt-0.5" />
            <span>This password is shown only once. The parent sets their own password when they first sign in.</span>
          </div>
          <button
            type="button"
            onClick={copyLogin}
            className={`${smallButton} inline-flex items-center gap-1 text-indigo-700 bg-indigo-50 border-indigo-200 hover:bg-indigo-100`}
          >
            {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
            {copied ? "Copied" : "Copy login details"}
          </button>
        </div>
      )}

      {guardians === null ? (
        <div className="flex items-center gap-2 text-slate-400">
          <Loader2 className="w-3.5 h-3.5 animate-spin" />
          Loading parents...
        </div>
      ) : guardians.length === 0 ? (
        <p className="text-slate-500">No parents recorded for this student yet.</p>
      ) : (
        <ul className="divide-y divide-slate-200/80">
          {guardians.map((g) => (
            <li key={g.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="font-semibold text-slate-900">{g.display_name}</span>{" "}
                <span className="text-slate-500">
                  ({g.relationship_type.replace(/_/g, " ").toLowerCase()})
                  {[g.contact_phone, g.contact_email].filter(Boolean).map((contact) => ` • ${contact}`)}
                </span>
                <div className={g.login_id ? "text-emerald-700" : "text-slate-400"}>
                  {g.login_id
                    ? `Login ID: ${g.login_id}${g.login_pending ? " — has not set a password yet" : ""}`
                    : "No login"}
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                {g.login_id ? (
                  <>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleReset(g)}
                      className={`${smallButton} text-slate-700 bg-white border-slate-200 hover:bg-slate-100`}
                    >
                      Reset password
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleRemove(g)}
                      className={`${smallButton} text-red-700 bg-white border-red-200 hover:bg-red-50`}
                    >
                      Remove access
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      setForm({
                        guardianId: g.id,
                        name: g.display_name,
                        relationship: g.relationship_type,
                        loginId: g.contact_email || g.contact_phone || "",
                      })
                    }
                    className={`${smallButton} inline-flex items-center gap-1 text-white bg-indigo-600 border-indigo-600 hover:bg-indigo-700`}
                  >
                    <Key className="w-3 h-3" />
                    Create login
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {form && (
        <form onSubmit={handleCreate} className="p-3 bg-white border border-indigo-200 rounded-lg space-y-3">
          <div className="font-bold text-slate-900">
            {form.guardianId ? `Create login for ${form.name}` : "Add a parent and create their login"}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {!form.guardianId && (
              <>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">Name</span>
                  <input
                    required
                    minLength={2}
                    maxLength={150}
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    className={inputClass}
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-slate-700">Relationship</span>
                  <select
                    value={form.relationship}
                    onChange={(e) => setForm({ ...form, relationship: e.target.value })}
                    className={inputClass}
                  >
                    {RELATIONSHIPS.map((r) => (
                      <option key={r.value} value={r.value}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            )}
            <label className="space-y-1">
              <span className="font-semibold text-slate-700">Login ID (email or phone number)</span>
              <input
                required
                maxLength={254}
                autoComplete="off"
                value={form.loginId}
                onChange={(e) => setForm({ ...form, loginId: e.target.value })}
                className={inputClass}
              />
            </label>
          </div>
          <p className="text-[11px] text-slate-500">
            If this parent already has a login for another child, enter the same login ID. This student is added to it.
          </p>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => setForm(null)}
              className={`${smallButton} text-slate-600 bg-white border-slate-200 hover:bg-slate-50`}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busy}
              className={`${smallButton} text-white bg-indigo-600 border-indigo-600 hover:bg-indigo-700`}
            >
              {busy ? "Creating..." : "Create login"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
