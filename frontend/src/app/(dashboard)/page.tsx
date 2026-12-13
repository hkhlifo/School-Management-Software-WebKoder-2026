"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Users,
  GraduationCap,
  Layers,
  Grid,
  ArrowUpRight,
  Calendar,
  ShieldCheck,
  KeyRound,
  Copy,
  Check,
  ShieldAlert,
  Loader2,
  RefreshCw,
  UserCheck,
} from "lucide-react";

interface Stats {
  students: number;
  teachers: number;
  classes: number;
  sections: number;
  active_academic_year?: string;
  active_academic_year_code?: string;
  enrolled_in_active_session?: number;
}

interface PrincipalInfo {
  id: string;
  name: string;
  email: string;
  is_active: boolean;
  must_change_password: boolean;
  updated_at?: string;
}

interface CredentialModalData {
  name: string;
  email: string;
  password: string;
}

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats>({
    students: 0,
    teachers: 0,
    classes: 0,
    sections: 0,
  });

  const [principal, setPrincipal] = useState<PrincipalInfo | null>(null);
  const [isProvisioned, setIsProvisioned] = useState<boolean>(false);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formName, setFormName] = useState("");
  const [formEmail, setFormEmail] = useState("");
  const [credentialModalData, setCredentialModalData] = useState<CredentialModalData | null>(null);
  const [copied, setCopied] = useState(false);

  const fetchPrincipalStatus = () => {
    fetch("/api/v1/admin/principal/status")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.status === "ok") {
          setIsProvisioned(data.is_provisioned);
          setPrincipal(data.principal);
        }
      })
      .catch(() => {});
  };

  useEffect(() => {
    fetch("/api/v1/admin/dashboard/stats")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) setStats(data);
      })
      .catch(() => {});

    fetchPrincipalStatus();
  }, []);

  const handleProvision = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      const res = await fetch("/api/v1/admin/principal/provision", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: formName, email: formEmail }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Provisioning failed");
      setIsModalOpen(false);
      setCredentialModalData({
        name: json.data.name,
        email: json.data.email,
        password: json.data.one_time_password,
      });
      fetchPrincipalStatus();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Error provisioning principal");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleResetPassword = async () => {
    if (!confirm("Are you sure you want to reset the Principal's password? A new one-time CSPRNG credential will be generated.")) {
      return;
    }
    setIsSubmitting(true);
    try {
      const res = await fetch("/api/v1/admin/principal/reset-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: principal?.email }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Reset failed");
      setCredentialModalData({
        name: json.data.name,
        email: json.data.email,
        password: json.data.one_time_password,
      });
      fetchPrincipalStatus();
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Error resetting password");
    } finally {
      setIsSubmitting(false);
    }
  };

  const copyToClipboard = () => {
    if (!credentialModalData) return;
    const txt = `WebKoder Principal Login:\nPortal: /login\nEmail: ${credentialModalData.email}\nTemporary Password: ${credentialModalData.password}`;
    navigator.clipboard.writeText(txt);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const cards = [
    {
      label: "Active Students",
      value: stats.students,
      icon: GraduationCap,
      href: "/students",
      color: "bg-blue-50 text-blue-600",
    },
    {
      label: "Teaching Staff",
      value: stats.teachers,
      icon: Users,
      href: "/teachers",
      color: "bg-emerald-50 text-emerald-600",
    },
    {
      label: "Class Levels",
      value: stats.classes,
      icon: Layers,
      href: "/academics/classes",
      color: "bg-amber-50 text-amber-600",
    },
    {
      label: "Active Sections",
      value: stats.sections,
      icon: Grid,
      href: "/academics/classes",
      color: "bg-indigo-50 text-indigo-600",
    },
  ];

  return (
    <div className="space-y-8 max-w-7xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Overview</h1>
          <p className="text-sm text-slate-500 mt-1">Tenant Administration Dashboard</p>
        </div>
        {stats.active_academic_year && (
          <div className="flex items-center gap-2 px-3.5 py-1.5 bg-indigo-50 border border-indigo-200 rounded-xl text-xs font-semibold text-indigo-700">
            <Calendar className="w-4 h-4 text-indigo-600" />
            <span>Active Session: {stats.active_academic_year}</span>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <Link
              key={c.label}
              href={c.href}
              className="p-5 bg-white border border-slate-200 rounded-xl shadow-xs hover:shadow-md transition-shadow group"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  {c.label}
                </span>
                <div className={`p-2 rounded-lg ${c.color}`}>
                  <Icon className="w-5 h-5" />
                </div>
              </div>
              <div className="mt-4 flex items-baseline justify-between">
                <span className="text-3xl font-bold text-slate-900">{c.value}</span>
                <span className="text-xs font-medium text-indigo-600 flex items-center group-hover:translate-x-0.5 transition-transform">
                  View <ArrowUpRight className="w-3.5 h-3.5 ml-0.5" />
                </span>
              </div>
            </Link>
          );
        })}
      </div>

      {/* Principal Portal Access Card */}
      <div className="p-6 bg-white border border-slate-200 rounded-2xl shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-4 border-b border-slate-100">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl">
              <KeyRound className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-slate-900">Principal Portal Access</h3>
              <p className="text-xs text-slate-500">
                Provision or reset authoritative credentials for the School Principal
              </p>
            </div>
          </div>
          {isProvisioned && (
            <button
              onClick={handleResetPassword}
              disabled={isSubmitting}
              className="inline-flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-xl transition-colors disabled:opacity-50"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Reset Password (CSPRNG)
            </button>
          )}
        </div>

        <div className="mt-5">
          {isProvisioned && principal ? (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-slate-50/80 p-4 rounded-xl border border-slate-200/80">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-full bg-indigo-100 text-indigo-700 font-bold flex items-center justify-center text-sm">
                  {principal.name.charAt(0)}
                </div>
                <div>
                  <div className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                    {principal.name}
                    <span className="text-[10px] font-bold px-2 py-0.5 bg-emerald-100 text-emerald-800 rounded-full uppercase">
                      Principal
                    </span>
                  </div>
                  <div className="text-xs text-slate-500 font-mono mt-0.5">{principal.email}</div>
                </div>
              </div>
              <div className="flex items-center gap-3">
                {principal.must_change_password ? (
                  <span className="text-xs font-medium text-amber-700 bg-amber-50 px-2.5 py-1 rounded-lg border border-amber-200">
                    First-Login Password Change Pending
                  </span>
                ) : (
                  <span className="text-xs font-medium text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded-lg border border-emerald-200">
                    Active & Verified
                  </span>
                )}
              </div>
            </div>
          ) : (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-slate-50/80 p-4 rounded-xl border border-slate-200/80">
              <div>
                <div className="text-sm font-semibold text-slate-900">No Principal Provisioned</div>
                <p className="text-xs text-slate-500 mt-0.5">
                  The Principal Portal has not yet been activated for this school tenant.
                </p>
              </div>
              <button
                onClick={() => setIsModalOpen(true)}
                className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-xl transition-colors shadow-xs"
              >
                <UserCheck className="w-3.5 h-3.5" />
                Provision Principal Access
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="p-5 bg-white border border-slate-200 rounded-xl shadow-xs flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2 bg-emerald-50 text-emerald-600 rounded-lg">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Tenant Isolation Active</h3>
            <p className="text-xs text-slate-500">
              Authenticated tenant boundary and role permissions enforced.
            </p>
          </div>
        </div>
      </div>

      {/* PROVISION PRINCIPAL MODAL */}
      {isModalOpen && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 space-y-5 animate-in fade-in zoom-in-95">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600">
                <KeyRound className="w-6 h-6" />
              </div>
              <div>
                <h3 className="font-bold text-slate-900 text-lg">Provision Principal Account</h3>
                <p className="text-xs text-slate-500">Issues one-time CSPRNG onboarding credentials</p>
              </div>
            </div>

            <form onSubmit={handleProvision} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-700 mb-1.5">
                  Full Name
                </label>
                <input
                  type="text"
                  required
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  placeholder="e.g. Dr. S. Radhakrishnan"
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-700 mb-1.5">
                  Official Email Address
                </label>
                <input
                  type="email"
                  required
                  value={formEmail}
                  onChange={(e) => setFormEmail(e.target.value)}
                  placeholder="principal@school.edu"
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800 leading-relaxed">
                The server will generate a cryptographically strong one-time password with mandatory first-login password change enforced.
              </div>

              <div className="flex items-center justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  disabled={isSubmitting}
                  className="px-4 py-2.5 border border-slate-200 text-slate-700 text-sm font-semibold rounded-xl hover:bg-slate-50 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-semibold rounded-xl transition-colors shadow-xs flex items-center gap-2 disabled:opacity-50"
                >
                  {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                  Generate Credentials
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ONE-TIME CREDENTIAL MODAL */}
      {credentialModalData && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 space-y-4 animate-in fade-in zoom-in-95">
            <div className="flex items-center gap-3 text-amber-600">
              <div className="p-3 bg-amber-50 border border-amber-100 rounded-xl">
                <ShieldAlert className="w-6 h-6" />
              </div>
              <div>
                <h3 className="font-bold text-slate-900 text-lg">Principal Credentials Issued</h3>
                <p className="text-xs text-slate-500">One-Time Secure Disclosure (PP-01)</p>
              </div>
            </div>

            <div className="p-3.5 bg-amber-50/70 border border-amber-200 rounded-xl text-xs text-amber-800 leading-relaxed">
              <span className="font-semibold">Security Notice:</span> This temporary password is generated on the server using cryptographically secure random entropy. It is returned <strong>strictly once</strong> and will never be logged, emailed, or stored in plaintext. The Principal will be required to change this password upon first sign in.
            </div>

            <div className="space-y-2 bg-slate-50 p-4 rounded-xl border border-slate-200">
              <div>
                <span className="text-xs text-slate-400 uppercase font-semibold">Principal Name</span>
                <p className="text-sm font-semibold text-slate-900">{credentialModalData.name}</p>
              </div>
              <div>
                <span className="text-xs text-slate-400 uppercase font-semibold">Login Email</span>
                <p className="text-sm font-mono text-slate-700">{credentialModalData.email}</p>
              </div>
              <div className="pt-2">
                <span className="text-xs text-slate-400 uppercase font-semibold">One-Time Password</span>
                <div className="flex items-center justify-between gap-2 bg-white px-3 py-2 rounded-lg border border-slate-200 font-mono text-base font-bold text-indigo-700">
                  <span>{credentialModalData.password}</span>
                  <button
                    onClick={copyToClipboard}
                    className="p-1.5 hover:bg-slate-100 rounded-md text-slate-500 hover:text-indigo-600 transition-colors"
                    title="Copy to Clipboard"
                  >
                    {copied ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>

            <button
              onClick={() => {
                setCredentialModalData(null);
                setCopied(false);
              }}
              className="w-full py-2.5 bg-slate-900 text-white font-medium rounded-xl hover:bg-slate-800 transition-colors text-sm shadow-xs"
            >
              I Have Securely Copied This Password
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
