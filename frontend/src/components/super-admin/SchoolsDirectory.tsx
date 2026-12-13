"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Activity,
  AlertTriangle,
  Building2,
  CheckCircle2,
  CreditCard,
  KeyRound,
  Loader2,
  Power,
  RefreshCw,
  Search,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import CredentialHandoverModal from "@/components/super-admin/CredentialHandoverModal";
import OnboardSchoolDrawer from "@/components/super-admin/OnboardSchoolDrawer";
import {
  formatInr,
  formatShortDate,
  superAdminFetch,
  type ProvisionedAdminCredentials,
  type AuditLogItem,
  type SubscriptionPlan,
  type TenantInvoiceResponse,
  type TenantOnboardResponse,
  type TenantSummary,
  type TelemetryResponse,
  formatDateTime,
} from "@/lib/superAdminApi";

function statusBadge(status: string) {
  switch (status) {
    case "ACTIVE":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "GRACE_PERIOD":
      return "bg-amber-50 text-amber-700 border-amber-200";
    case "SUSPENDED":
    case "ARCHIVED":
      return "bg-rose-50 text-rose-700 border-rose-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
}

export default function SchoolsDirectory() {
  const searchParams = useSearchParams();
  const [telemetry, setTelemetry] = useState<TelemetryResponse | null>(null);
  const [recentAudits, setRecentAudits] = useState<AuditLogItem[]>([]);
  const [overviewError, setOverviewError] = useState<string | null>(null);
  const expiringSubscriptions = useRef<HTMLDetailsElement>(null);
  const [tenants, setTenants] = useState<TenantSummary[]>([]);
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [bannerMsg, setBannerMsg] = useState<string | null>(null);

  // Onboarding Drawer + One-Time Handover Modal
  const [isOnboardOpen, setIsOnboardOpen] = useState(false);
  const [handoverCreds, setHandoverCreds] = useState<ProvisionedAdminCredentials | null>(null);
  const [handoverSchoolName, setHandoverSchoolName] = useState<string>("");
  const [handoverSeededCount, setHandoverSeededCount] = useState<number | undefined>(undefined);
  const [handoverTitle, setHandoverTitle] = useState<string>(
    "One-Time School Admin Credential Handover"
  );

  // Kill-Switch / Status Modal
  const [statusTarget, setStatusTarget] = useState<TenantSummary | null>(null);
  const [nextStatus, setNextStatus] = useState<"ACTIVE" | "GRACE_PERIOD" | "SUSPENDED" | "ARCHIVED">("SUSPENDED");
  const [suspensionReason, setSuspensionReason] = useState("");
  const [isUpdatingStatus, setIsUpdatingStatus] = useState(false);

  // Reset Password Confirm Modal
  const [resetTarget, setResetTarget] = useState<TenantSummary | null>(null);
  const [isResettingPw, setIsResettingPw] = useState(false);

  // Delete School Confirm Modal
  const [deleteTarget, setDeleteTarget] = useState<TenantSummary | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [confirmationCode, setConfirmationCode] = useState("");
  const [ownerPassword, setOwnerPassword] = useState("");
  const [deleteError, setDeleteError] = useState("");
  const purgeReady = statusTarget?.status === "ARCHIVED" && statusTarget.purge_available_at
    && Date.parse(statusTarget.purge_available_at) <= Date.now();

  function closeDeleteDialog() {
    setDeleteTarget(null);
    setConfirmationCode("");
    setOwnerPassword("");
    setDeleteError("");
  }

  // Quick Billing / Subscription Extend Modal
  const [billingTarget, setBillingTarget] = useState<TenantSummary | null>(null);
  const [paymentMode, setPaymentMode] = useState<"UPI" | "NEFT" | "CHEQUE" | "RAZORPAY">("NEFT");
  const [extendDays, setExtendDays] = useState("365");
  const [baseAmount, setBaseAmount] = useState("");
  const [txRef, setTxRef] = useState("");
  const [isRecordingInvoice, setIsRecordingInvoice] = useState(false);

  const loadDirectory = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (statusFilter !== "ALL") qs.set("status", statusFilter);
      if (searchQuery.trim()) qs.set("search", searchQuery.trim());
      const queryStr = qs.toString() ? `?${qs.toString()}` : "";

      const [tenantRows, planRows] = await Promise.all([
        superAdminFetch<TenantSummary[]>(`/tenants${queryStr}`),
        superAdminFetch<SubscriptionPlan[]>("/plans"),
      ]);
      setTenants(tenantRows);
      setPlans(planRows);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load schools directory.");
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter, searchQuery]);

  useEffect(() => {
    loadDirectory();
  }, [loadDirectory]);

  const loadOverview = useCallback(async () => {
    setOverviewError(null);
    try {
      const [stats, events] = await Promise.all([
        superAdminFetch<TelemetryResponse>("/dashboard/telemetry?expiring_within_days=30"),
        superAdminFetch<AuditLogItem[]>("/audit-logs?limit=10"),
      ]);
      setTelemetry(stats);
      setRecentAudits(events);
    } catch (err: unknown) {
      setOverviewError(err instanceof Error ? err.message : "Failed to load platform telemetry.");
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    if (searchParams.get("action") === "onboard") {
      setIsOnboardOpen(true);
      window.history.replaceState(null, "", "/super-admin");
    }
  }, [searchParams]);

  const refreshDashboard = () => Promise.all([loadDirectory(), loadOverview()]);

  const handleOnboardSuccess = (result: TenantOnboardResponse) => {
    setIsOnboardOpen(false);
    setHandoverTitle("One-Time School Admin Credential Handover");
    setHandoverSchoolName(result.tenant.name);
    setHandoverSeededCount(result.seeded_subjects_count);
    setHandoverCreds(result.credentials);
    void refreshDashboard();
  };

  const openKillSwitchModal = (tenant: TenantSummary) => {
    setError(null);
    setBannerMsg(null);
    setStatusTarget(tenant);
    const defaultNext = ["SUSPENDED", "ARCHIVED"].includes(tenant.status) ? "ACTIVE" : "SUSPENDED";
    setNextStatus(defaultNext);
    setSuspensionReason(tenant.suspension_reason || "");
  };

  const submitStatusUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!statusTarget) return;
    setIsUpdatingStatus(true);
    setError(null);
    try {
      await superAdminFetch<TenantSummary>(`/tenants/${statusTarget.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({
          status: nextStatus,
          suspension_reason: nextStatus === "ACTIVE" ? undefined : suspensionReason.trim() || undefined,
        }),
      });
      setBannerMsg(`${statusTarget.name} (${statusTarget.school_code}) updated to ${nextStatus}.`);
      setStatusTarget(null);
      await refreshDashboard();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Status update failed.");
    } finally {
      setIsUpdatingStatus(false);
    }
  };

  const confirmResetPassword = async () => {
    if (!resetTarget) return;
    setIsResettingPw(true);
    setError(null);
    try {
      const creds = await superAdminFetch<ProvisionedAdminCredentials>(
        `/tenants/${resetTarget.id}/reset-admin-password`,
        { method: "POST" }
      );
      setHandoverTitle("School Admin Temporary Password Reset");
      setHandoverSchoolName(resetTarget.name);
      setHandoverSeededCount(undefined);
      setHandoverCreds(creds);
      setResetTarget(null);
      void loadOverview();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to reset admin password.");
    } finally {
      setIsResettingPw(false);
    }
  };

  const confirmDeleteTenant = async () => {
    if (!deleteTarget || isDeleting || confirmationCode !== deleteTarget.school_code || !ownerPassword) return;
    setIsDeleting(true);
    setError(null);
    try {
      await superAdminFetch<{ deleted: boolean }>(`/tenants/${deleteTarget.id}`, {
        method: "DELETE",
        body: JSON.stringify({ school_code: confirmationCode, password: ownerPassword }),
      });
      setBannerMsg(
        `Deleted ${deleteTarget.name} (${deleteTarget.school_code}) permanently.`
      );
      closeDeleteDialog();
      await refreshDashboard();
    } catch (err: unknown) {
      setOwnerPassword("");
      setDeleteError(err instanceof Error ? err.message : "Failed to delete school.");
    } finally {
      setIsDeleting(false);
    }
  };

  const submitBillingExtend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!billingTarget) return;
    setIsRecordingInvoice(true);
    setError(null);
    try {
      const inv = await superAdminFetch<TenantInvoiceResponse>(
        `/tenants/${billingTarget.id}/invoices`,
        {
          method: "POST",
          body: JSON.stringify({
            payment_mode: paymentMode,
            extend_days: Number(extendDays) || 365,
            base_amount_inr: baseAmount ? Number(baseAmount) : undefined,
            transaction_reference: txRef.trim() || undefined,
            reactivate: true,
          }),
        }
      );
      setBannerMsg(
        `Recorded invoice ${inv.invoice_number} (${formatInr(inv.total_amount_inr)}) for ${billingTarget.school_code}. Extended to ${formatShortDate(inv.subscription_expires_at)}.`
      );
      setBillingTarget(null);
      setBaseAmount("");
      setTxRef("");
      await refreshDashboard();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to record billing payment.");
    } finally {
      setIsRecordingInvoice(false);
    }
  };

  return (
    <div className="space-y-6">
      <section aria-label="Platform overview" className="space-y-3">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-600">
              <h2>Total Schools</h2>
              <Building2 className="size-4 text-indigo-700" />
            </div>
            <p className="mt-2 text-2xl font-bold">{telemetry?.total_schools ?? "—"}</p>
            <p className="mt-1.5 text-xs text-slate-600">
              <span className="text-emerald-700">{telemetry?.active_schools ?? "—"} Active</span>
              {" • "}{telemetry?.grace_period_schools ?? "—"} In Grace Period
            </p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <h2 className="text-xs font-medium text-slate-600">Enrolled Students</h2>
            <p className="mt-2 text-2xl font-bold">{telemetry?.total_students ?? "—"}</p>
            <p className="mt-1.5 text-xs text-slate-500">{telemetry?.total_faculty ?? "—"} faculty and staff</p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <h2 className="text-xs font-medium text-slate-600">Platform Revenue</h2>
            <p className="mt-2 text-2xl font-bold text-emerald-700">{telemetry ? formatInr(telemetry.total_revenue_inr) : "—"}</p>
            <p className="mt-1.5 text-xs text-slate-500">Paid ERP subscription invoices</p>
          </div>
          <div className="rounded-2xl border border-amber-500/40 bg-gradient-to-br from-amber-500/10 to-rose-500/10 p-4">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-amber-700">Suspended / Expiring</h2>
            <p className="mt-2 text-2xl font-bold text-amber-700">
              {telemetry ? telemetry.suspended_schools + telemetry.expiring_soon_count : "—"}
            </p>
            <p className="mt-1.5 text-xs text-rose-700/80">
              {telemetry?.suspended_schools ?? "—"} suspended • {telemetry?.expiring_soon_count ?? "—"} expiring in 30 days
            </p>
          </div>
        </div>
        <nav aria-label="Super Admin tools" className="flex flex-wrap gap-2.5 text-xs font-medium">
          <Link href="/super-admin?view=plans" className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-indigo-700 hover:bg-indigo-100">
            <CreditCard className="size-3.5" /> Plans &amp; Billing
          </Link>
          <Link href="/super-admin?view=audit" className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-slate-700 hover:bg-slate-100">
            <Activity className="size-3.5" /> Global Audit Trail
          </Link>
          {!!telemetry?.expiring_soon.length && (
            <button type="button" onClick={() => {
              const list = expiringSubscriptions.current;
              if (list) {
                list.open = true;
                list.scrollIntoView();
                list.querySelector("summary")?.focus({ preventScroll: true });
              }
            }} className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1 text-amber-700 hover:bg-amber-100">
              <AlertTriangle className="size-3.5" /> Expiring Subscriptions
            </button>
          )}
        </nav>
        {overviewError && <p role="alert" className="text-sm text-rose-700">{overviewError}</p>}
      </section>

      {bannerMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{bannerMsg}</span>
          </div>
          <button type="button" onClick={() => setBannerMsg(null)} className="text-emerald-700">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start gap-2.5">
          <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {/* Search & Status Filters */}
      <div className="rounded-2xl bg-white border border-slate-200 p-4 flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            aria-label="Search schools"
            placeholder="Search by School Name, School ID (e.g. EDU-001), or City..."
            className="w-full rounded-lg border border-slate-300 bg-slate-50 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <select
          aria-label="Account status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="ALL">All Account Statuses</option>
          <option value="ACTIVE">Active</option>
          <option value="GRACE_PERIOD">Grace Period</option>
          <option value="SUSPENDED">Suspended</option>
          <option value="ARCHIVED">Archived</option>
        </select>
        <button
          type="button"
          onClick={() => void refreshDashboard()}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-100"
        >
          <RefreshCw className={`size-4 ${isLoading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>

      {/* Schools Directory Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-2xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/60 text-xs font-semibold uppercase text-slate-600">
                <th className="py-3.5 px-4">School ID</th>
                <th className="py-3.5 px-4">School Name &amp; City</th>
                <th className="py-3 px-4">Active Plan</th>
                <th className="py-3 px-4">Student Quota</th>
                <th className="py-3 px-4">Expiry</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3.5 px-4 text-right">Quick Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {tenants.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-slate-400">
                    {isLoading ? "Loading tenants..." : "No matching school tenants found."}
                  </td>
                </tr>
              ) : (
                tenants.map((t) => {
                  const maxQuota = t.max_students || 0;
                  const pct =
                    maxQuota > 0
                      ? Math.min(100, Math.round((t.current_student_count / maxQuota) * 100))
                      : 0;
                  const barColor =
                    pct >= 90 ? "bg-rose-500" : pct >= 75 ? "bg-amber-500" : "bg-indigo-600";

                  return (
                    <tr key={t.id} className="hover:bg-slate-50/70">
                      <td className="py-3.5 px-4 font-mono font-bold text-indigo-700 whitespace-nowrap">
                        {t.school_code}
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="font-semibold text-slate-900">{t.name}</div>
                        <div className="text-[11px] text-slate-500">
                          {[t.city, t.affiliation_board].filter(Boolean).join(" • ") || t.slug}
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <span className="font-medium text-slate-800">
                          {t.plan_name || t.plan_code || "Unassigned"}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 min-w-[160px]">
                        <div className="flex items-center justify-between text-[11px] font-medium text-slate-600 mb-1">
                          <span>
                            {t.current_student_count} / {maxQuota > 0 ? maxQuota : "∞"}
                          </span>
                          <span>{maxQuota > 0 ? `${pct}%` : ""}</span>
                        </div>
                        <div className="w-full h-1.5 rounded-full bg-slate-100 overflow-hidden">
                          <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
                        </div>
                      </td>
                      <td className="py-3.5 px-4 whitespace-nowrap text-slate-600">
                        {formatShortDate(t.subscription_expires_at)}
                      </td>
                      <td className="py-3.5 px-4 whitespace-nowrap">
                        <span
                          className={`inline-flex px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${statusBadge(
                            t.status
                          )}`}
                        >
                          {t.status}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={t.status === "ARCHIVED"}
                            onClick={() => {
                              setBillingTarget(t);
                              setExtendDays("365");
                            }}
                            className="px-2.5 py-1.5 rounded-lg border border-emerald-500/30 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-700 text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                            title="Extend Subscription / Record Invoice"
                          >
                            <CreditCard className="w-3.5 h-3.5 text-emerald-600" />
                            <span>Billing</span>
                          </button>

                          <button
                            type="button"
                            disabled={t.status === "ARCHIVED"}
                            onClick={() => setResetTarget(t)}
                            className="px-2.5 py-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 hover:bg-amber-500/20 text-amber-700 text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                            title="Reset Admin Password"
                          >
                            <KeyRound className="w-3.5 h-3.5 text-amber-600" />
                            <span>Rescue</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => openKillSwitchModal(t)}
                            className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-medium inline-flex items-center gap-1 cursor-pointer"
                            title="Manage Tenant Status"
                          >
                            <Power className="w-3.5 h-3.5" />
                            <span>Manage</span>
                          </button>

                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {!!telemetry?.expiring_soon.length && (
        <details ref={expiringSubscriptions} className="scroll-mt-24 rounded-2xl border border-amber-200 bg-white px-4 py-3">
          <summary className="cursor-pointer text-sm font-semibold text-amber-800">
            Subscriptions expiring within 30 days ({telemetry.expiring_soon.length})
          </summary>
          <ul className="mt-2 divide-y divide-slate-100">
            {telemetry.expiring_soon.map((tenant) => (
              <li key={tenant.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>{tenant.name} · {tenant.school_code} · {formatShortDate(tenant.subscription_expires_at)}</span>
                <Link href={`/super-admin?view=plans&tenant=${encodeURIComponent(tenant.id)}`} className="font-medium text-indigo-700 hover:underline">
                  Record renewal
                </Link>
              </li>
            ))}
          </ul>
        </details>
      )}

      <details className="rounded-2xl border border-slate-200 bg-white px-4 py-3">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">Recent Platform Audit Events</summary>
        {recentAudits.length ? (
          <ul className="mt-2 divide-y divide-slate-100">
            {recentAudits.map((event) => (
              <li key={event.id} className="flex flex-wrap justify-between gap-2 py-2 text-xs">
                <span className="font-medium">{event.action} · {event.school_id || "Global"}</span>
                <time dateTime={event.created_at} className="text-slate-500">{formatDateTime(event.created_at)}</time>
              </li>
            ))}
          </ul>
        ) : <p className="mt-2 text-sm text-slate-500">{overviewError ? "Audit events unavailable." : "No recent events."}</p>}
        <Link href="/super-admin?view=audit" className="mt-2 inline-block text-sm font-medium text-indigo-700 hover:underline">Open full audit trail</Link>
      </details>

      {/* Onboarding Drawer */}
      <OnboardSchoolDrawer
        isOpen={isOnboardOpen}
        plans={plans}
        onClose={() => setIsOnboardOpen(false)}
        onOnboarded={handleOnboardSuccess}
      />

      {/* Unclosable One-Time CSPRNG Credential Handover */}
      <CredentialHandoverModal
        isOpen={Boolean(handoverCreds)}
        title={handoverTitle}
        schoolName={handoverSchoolName}
        credentials={handoverCreds}
        seededSubjectsCount={handoverSeededCount}
        onAcknowledgeClose={() => {
          setHandoverCreds(null);
          setHandoverSeededCount(undefined);
        }}
      />

      {/* Kill-Switch Status Toggle Modal */}
      {statusTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-6 space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-rose-50 text-rose-600 border border-rose-200">
                  <ShieldAlert className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Manage School Status</h3>
                  <p className="text-xs text-slate-500">
                    {statusTarget.name} ({statusTarget.school_code})
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setStatusTarget(null)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={submitStatusUpdate} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Target Operational Status
                </label>
                <select
                  value={nextStatus}
                  onChange={(e) =>
                    setNextStatus(e.target.value as "ACTIVE" | "GRACE_PERIOD" | "SUSPENDED" | "ARCHIVED")
                  }
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
                >
                  <option value="ACTIVE">ACTIVE (Full Access Restored)</option>
                  {statusTarget.status !== "ARCHIVED" && (
                    <>
                      <option value="GRACE_PERIOD">GRACE_PERIOD (Billing Warning Banner)</option>
                      <option value="SUSPENDED">SUSPENDED (Immediate Login & API Block)</option>
                      <option value="ARCHIVED">Archive school and preserve records</option>
                    </>
                  )}
                </select>
              </div>

              {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
              {nextStatus === "ARCHIVED" && (
                <p className="text-sm text-slate-600">
                  Archiving blocks school access and keeps the records. You can restore access at any time.
                  Permanent deletion requires a separate confirmation after 30 days.
                </p>
              )}
              {statusTarget.status === "ARCHIVED" && (
                <p className="text-sm text-slate-600">
                  {statusTarget.purge_available_at
                    ? `Permanent deletion is eligible for review from ${formatDateTime(statusTarget.purge_available_at)}.`
                    : "The recovery date needs verification."}
                </p>
              )}
              {nextStatus !== "ACTIVE" && (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Reason / Audit Note
                  </label>
                  <textarea
                    rows={3}
                    value={suspensionReason}
                    onChange={(e) => setSuspensionReason(e.target.value)}
                    placeholder="e.g., Subscription overdue by 15 days or compliance hold"
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none focus:border-indigo-500"
                  />
                </div>
              )}

              <div className="flex flex-wrap justify-end gap-2 pt-2">
                {purgeReady && (<button
                  type="button"
                  onClick={() => {
                    setDeleteTarget(statusTarget);
                    setStatusTarget(null);
                  }}
                  className="mr-auto inline-flex items-center gap-1.5 rounded-xl border border-rose-200 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                >
                  <Trash2 className="size-3.5" /> Delete permanently
                </button>)}
                <button
                  type="button"
                  onClick={() => setStatusTarget(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isUpdatingStatus}
                  className={`px-4 py-2 rounded-xl text-xs font-semibold text-white cursor-pointer flex items-center gap-1.5 ${
                    nextStatus === "ACTIVE"
                      ? "bg-emerald-600 hover:bg-emerald-700"
                      : "bg-rose-600 hover:bg-rose-700"
                  }`}
                >
                  {isUpdatingStatus && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{statusTarget.status === "ARCHIVED" ? "Restore school" : nextStatus === "ARCHIVED" ? "Archive school" : `Apply Status (${nextStatus})`}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Reset Admin Password Confirm Modal */}
      {resetTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-6 space-y-4">
            <h3 className="text-base font-bold text-slate-900">
              Reset School Admin Password?
            </h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              This generates a fresh one-time CSPRNG password for{" "}
              <span className="font-semibold text-slate-900">{resetTarget.name}</span> (
              <span className="font-mono">{resetTarget.school_code}</span>) and enforces{" "}
              <code>must_change_password=true</code> on next login.
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setResetTarget(null)}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isResettingPw}
                onClick={confirmResetPassword}
                className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                {isResettingPw && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>Generate One-Time Password</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete School Confirm Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-6 space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-rose-50 text-rose-600 border border-rose-200">
                  <Trash2 className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Delete School Permanently?</h3>
                  <p className="text-xs text-slate-500">
                    {deleteTarget.name} ({deleteTarget.school_code})
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={isDeleting} onClick={closeDeleteDialog}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              This will permanently remove{" "}
              <span className="font-semibold text-slate-900">{deleteTarget.name}</span> (
              <span className="font-mono">{deleteTarget.school_code}</span>) and its associated records.
              A verified backup is required. Retained financial or audit records can block deletion.
              This action cannot be undone from the console.
            </p>
            <label className="block text-sm font-medium text-slate-800">
              Type the exact school code
              <input value={confirmationCode} autoComplete="off" disabled={isDeleting}
                onChange={(e) => setConfirmationCode(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-2" />
            </label>
            <label className="block text-sm font-medium text-slate-800">
              Current Super Admin password
              <input type="password" autoComplete="current-password" value={ownerPassword} disabled={isDeleting}
                onChange={(e) => setOwnerPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-2" />
            </label>
            {deleteError && <p role="alert" className="text-sm text-rose-700">{deleteError}</p>}
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={isDeleting} onClick={closeDeleteDialog}
                className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isDeleting || confirmationCode !== deleteTarget.school_code || !ownerPassword}
                onClick={confirmDeleteTenant}
                className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer disabled:opacity-60"
              >
                {isDeleting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>Delete School</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Quick Extend Subscription / Record Payment Modal */}
      {billingTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-6 space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Record Payment & Extend</h3>
                <p className="text-xs text-slate-500">
                  {billingTarget.name} ({billingTarget.school_code})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setBillingTarget(null)}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={submitBillingExtend} className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Payment Mode
                  </label>
                  <select
                    value={paymentMode}
                    onChange={(e) =>
                      setPaymentMode(e.target.value as "UPI" | "NEFT" | "CHEQUE" | "RAZORPAY")
                    }
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none"
                  >
                    <option value="NEFT">NEFT / RTGS</option>
                    <option value="UPI">UPI</option>
                    <option value="RAZORPAY">Razorpay</option>
                    <option value="CHEQUE">Cheque</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Extend Days
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={3650}
                    required
                    value={extendDays}
                    onChange={(e) => setExtendDays(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Base Amount (INR, optional — defaults to Plan price)
                </label>
                <input
                  type="number"
                  min={1}
                  step="0.01"
                  value={baseAmount}
                  onChange={(e) => setBaseAmount(e.target.value)}
                  placeholder="Leave blank to use active plan annual price"
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  UTR / Reference No.
                </label>
                <input
                  type="text"
                  value={txRef}
                  onChange={(e) => setTxRef(e.target.value)}
                  placeholder="UTR-HDFC-20261111"
                  className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 outline-none"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setBillingTarget(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isRecordingInvoice}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  {isRecordingInvoice && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>Record Paid & Reactivate</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

