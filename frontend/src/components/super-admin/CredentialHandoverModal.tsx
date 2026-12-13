"use client";

import React, { useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  Lock,
  MessageSquareShare,
  ShieldAlert,
} from "lucide-react";
import type { ProvisionedAdminCredentials } from "@/lib/superAdminApi";

interface CredentialHandoverModalProps {
  isOpen: boolean;
  schoolName?: string;
  credentials: ProvisionedAdminCredentials | null;
  seededSubjectsCount?: number;
  title?: string;
  onAcknowledgeClose: () => void;
}

export default function CredentialHandoverModal({
  isOpen,
  schoolName,
  credentials,
  seededSubjectsCount,
  title = "One-Time School Admin Credential Handover",
  onAcknowledgeClose,
}: CredentialHandoverModalProps) {
  const [copiedKey, setCopiedKey] = useState<"bundle" | "password" | null>(null);
  const [confirmedSaved, setConfirmedSaved] = useState(false);

  const loginUrl = useMemo(() => {
    if (!credentials) return "";
    const origin = typeof window !== "undefined" ? window.location.origin : "https://erp.school.edu";
    return `${origin}/login?school=${encodeURIComponent(credentials.school_code)}`;
  }, [credentials]);

  if (!isOpen || !credentials) return null;

  const whatsappBundleText = [
    `*WebKoder School ERP Software — Institutional Admin Access*`,
    schoolName ? `School: ${schoolName}` : null,
    `School Code: ${credentials.school_code}`,
    `Portal Login URL: ${loginUrl}`,
    `Admin Email: ${credentials.admin_email}`,
    `One-Time Password: ${credentials.temporary_password}`,
    `Note: Mandatory password change required on first login.`,
  ]
    .filter(Boolean)
    .join("\n");

  const copyText = async (text: string, which: "bundle" | "password") => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(which);
      setTimeout(() => setCopiedKey(null), 2500);
    } catch {
      // Fallback ignored if clipboard permissions restricted
    }
  };

  const handleConfirmClose = () => {
    if (!confirmedSaved) return;
    setConfirmedSaved(false);
    setCopiedKey(null);
    onAcknowledgeClose();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 backdrop-blur-xs p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="handover-modal-title"
    >
      <div className="w-full max-w-xl rounded-2xl bg-white border-2 border-amber-300 shadow-2xl overflow-hidden">
        {/* Top Banner */}
        <div className="bg-slate-900 px-6 py-4 text-white flex items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="p-2 rounded-xl bg-amber-500/20 text-amber-300 border border-amber-400/30 shrink-0">
              <KeyRound className="w-5 h-5" />
            </div>
            <div>
              <h2 id="handover-modal-title" className="text-base font-bold tracking-tight">
                {title}
              </h2>
              <p className="text-xs text-slate-300 mt-0.5">
                Generated using CSPRNG & Argon2id. Shown strictly once — never stored in plaintext.
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 border border-amber-400/40 px-2.5 py-0.5 text-[11px] font-semibold text-amber-200 shrink-0">
            <Lock className="w-3 h-3" />
            Unclosable
          </span>
        </div>

        <div className="p-6 space-y-5">
          {/* Warning Strip */}
          <div className="rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 flex items-start gap-3 text-amber-900">
            <ShieldAlert className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed">
              <span className="font-semibold block">
                Copy and share securely before closing.
              </span>
              Closing this window permanently clears the temporary password from browser memory.
              {typeof seededSubjectsCount === "number" && seededSubjectsCount > 0 && (
                <span className="block mt-1 text-emerald-700 font-medium">
                  Baseline academic catalog ready: {seededSubjectsCount} subjects auto-seeded.
                </span>
              )}
            </div>
          </div>

          {/* High-Visibility Credential Card */}
          <div className="rounded-xl bg-slate-950 text-slate-100 p-4 border border-slate-800 space-y-3 font-mono text-xs">
            <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <span className="text-slate-400 font-sans">School Code</span>
              <span className="font-bold text-indigo-300 text-sm tracking-wide">
                {credentials.school_code}
              </span>
            </div>
            <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <span className="text-slate-400 font-sans">Login URL</span>
              <span className="text-sky-300 truncate max-w-[340px]" title={loginUrl}>
                {loginUrl}
              </span>
            </div>
            <div className="flex items-center justify-between gap-2 border-b border-slate-800 pb-2">
              <span className="text-slate-400 font-sans">Admin Email</span>
              <span className="text-white select-all">{credentials.admin_email}</span>
            </div>
            <div className="flex items-center justify-between gap-2 pt-1">
              <span className="text-slate-400 font-sans">One-Time Password</span>
              <div className="flex items-center gap-2">
                <code className="px-2.5 py-1 rounded-md bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 font-bold text-sm select-all">
                  {credentials.temporary_password}
                </code>
                <button
                  type="button"
                  onClick={() => copyText(credentials.temporary_password, "password")}
                  className="p-1.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 transition-colors cursor-pointer"
                  title="Copy password only"
                >
                  {copiedKey === "password" ? (
                    <Check className="w-3.5 h-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                </button>
              </div>
            </div>
          </div>

          {/* 1-Click WhatsApp/Email Copy */}
          <button
            type="button"
            onClick={() => copyText(whatsappBundleText, "bundle")}
            className="w-full py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-sm flex items-center justify-center gap-2 transition-colors shadow-xs cursor-pointer"
          >
            {copiedKey === "bundle" ? (
              <>
                <CheckCircle2 className="w-4 h-4 text-emerald-300" />
                <span>Credentials Copied to Clipboard</span>
              </>
            ) : (
              <>
                <MessageSquareShare className="w-4 h-4" />
                <span>Copy Credentials for WhatsApp / Email</span>
              </>
            )}
          </button>

          {/* Mandatory Confirmation before dismiss */}
          <label className="flex items-start gap-2.5 text-xs text-slate-700 bg-slate-50 border border-slate-200 rounded-xl p-3 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={confirmedSaved}
              onChange={(e) => setConfirmedSaved(e.target.checked)}
              className="mt-0.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            <span>
              I confirm the School Code, Login URL, Admin Email, and One-Time Password have been safely copied for handover.
            </span>
          </label>

          <div className="flex justify-end">
            <button
              type="button"
              disabled={!confirmedSaved}
              onClick={handleConfirmClose}
              className={`px-5 py-2.5 rounded-xl text-sm font-semibold transition-all ${
                confirmedSaved
                  ? "bg-slate-900 hover:bg-slate-800 text-white cursor-pointer"
                  : "bg-slate-200 text-slate-400 cursor-not-allowed"
              }`}
            >
              Done, Close Handover Window
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
