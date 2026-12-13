"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, Building2, CreditCard, LogOut, ShieldAlert } from "lucide-react";

export const TENANT_SUSPENDED_EVENT = "educore:tenant-suspended";

export interface TenantSuspendedDetail {
  detail?: string;
}

export function triggerTenantSuspendedLock(detail?: string) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<TenantSuspendedDetail>(TENANT_SUSPENDED_EVENT, {
      detail: { detail },
    })
  );
}

export default function TenantSuspensionGate({
  children,
}: {
  children: React.ReactNode;
}) {
  const [suspendedDetail, setSuspendedDetail] = useState<string | null>(null);

  useEffect(() => {
    const handler = (event: Event) => {
      const custom = event as CustomEvent<TenantSuspendedDetail>;
      setSuspendedDetail(
        custom.detail?.detail ||
          "Your institution's active subscription is currently paused or suspended."
      );
    };
    window.addEventListener(TENANT_SUSPENDED_EVENT, handler);

    // Wrap global window.fetch so every API call returning HTTP 402 activates lock screen
    const originalFetch = window.fetch.bind(window);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const response = await originalFetch(input, init);
      if (response.status === 402) {
        let message: string | undefined;
        try {
          const clone = response.clone();
          const body = await clone.json().catch(() => null);
          if (typeof body?.detail === "string") {
            message = body.detail;
          } else if (typeof body?.message === "string") {
            message = body.message;
          }
        } catch {
          // Ignore parse failure
        }
        triggerTenantSuspendedLock(message);
      }
      return response;
    };

    return () => {
      window.removeEventListener(TENANT_SUSPENDED_EVENT, handler);
      window.fetch = originalFetch;
    };
  }, []);

  const handleSignOutAndReturn = async () => {
    try {
      await fetch("/api/v1/admin/auth/logout", { method: "POST" });
    } catch {
      // Ignore logout network failure when locked
    }
    if (typeof window !== "undefined") {
      localStorage.removeItem("user_role");
      localStorage.removeItem("user_name");
      localStorage.removeItem("must_change_password");
      localStorage.removeItem("sa_access_token");
      setSuspendedDetail(null);
      window.location.href = "/login";
    }
  };

  if (suspendedDetail) {
    return (
      <div
        className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="tenant-paused-title"
      >
        <div className="max-w-lg w-full rounded-3xl bg-slate-900 border-2 border-rose-500/40 shadow-2xl p-8 text-center space-y-6">
          <div className="mx-auto w-16 h-16 rounded-2xl bg-rose-500/15 border border-rose-500/30 flex items-center justify-center text-rose-400">
            <ShieldAlert className="w-8 h-8" />
          </div>

          <div className="space-y-2">
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-rose-500/15 border border-rose-500/30 text-[11px] font-bold uppercase tracking-wider text-rose-300">
              <AlertTriangle className="w-3.5 h-3.5" />
              HTTP 402 Payment Required
            </span>
            <h1 id="tenant-paused-title" className="text-2xl font-extrabold text-white tracking-tight">
              Institutional Access Paused — Please Contact Administration / WebKoder Billing
            </h1>
            <p className="text-sm text-slate-300 leading-relaxed pt-1">{suspendedDetail}</p>
          </div>

          <div className="rounded-2xl bg-slate-950/90 border border-slate-800 p-4 text-left text-xs text-slate-300 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-white">
              <Building2 className="w-4 h-4 text-indigo-400 shrink-0" />
              <span>For Students, Parents &amp; Teachers:</span>
            </div>
            <p className="text-slate-400 pl-6">
              Please reach out to your school&apos;s Registrar or Administration Office. All institutional records remain safely preserved.
            </p>
            <div className="flex items-center gap-2 font-semibold text-white pt-1">
              <CreditCard className="w-4 h-4 text-emerald-400 shrink-0" />
              <span>For School Administrators:</span>
            </div>
            <p className="text-slate-400 pl-6">
              Contact WebKoder Billing / Platform Support (webkoder.in) to settle overdue SaaS subscription invoices and restore tenant access immediately.
            </p>
          </div>

          <div className="flex flex-col sm:flex-row gap-3 pt-2">
            <button
              type="button"
              onClick={handleSignOutAndReturn}
              className="flex-1 py-2.5 px-4 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-white text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
            >
              <LogOut className="w-4 h-4" />
              <span>Switch School / Sign Out</span>
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="flex-1 py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer"
            >
              Retry Connection
            </button>
          </div>
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
