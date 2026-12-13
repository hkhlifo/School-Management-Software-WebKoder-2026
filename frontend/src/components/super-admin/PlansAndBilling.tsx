"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  CreditCard,
  Layers,
  Loader2,
  Pencil,
  Plus,
  Receipt,
  X,
} from "lucide-react";
import {
  formatInr,
  formatShortDate,
  superAdminFetch,
  type SubscriptionPlan,
  type TenantInvoiceResponse,
  type TenantSummary,
} from "@/lib/superAdminApi";

export default function PlansAndBilling() {
  const searchParams = useSearchParams();
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [tenants, setTenants] = useState<TenantSummary[]>([]);
  const [recordedInvoices, setRecordedInvoices] = useState<TenantInvoiceResponse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Create / Edit Plan Modal
  const [showPlanModal, setShowPlanModal] = useState(false);
  const [editingPlan, setEditingPlan] = useState<SubscriptionPlan | null>(null);
  const [planCode, setPlanCode] = useState("");
  const [planName, setPlanName] = useState("");
  const [maxStudents, setMaxStudents] = useState("1000");
  const [maxStaff, setMaxStaff] = useState("100");
  const [annualPrice, setAnnualPrice] = useState("49999");
  const [featuresNote, setFeaturesNote] = useState('{"sms_alerts": true, "biometric_pos": true}');
  const [planIsActive, setPlanIsActive] = useState(true);
  const [isSavingPlan, setIsSavingPlan] = useState(false);

  // B2B Invoice Form
  const [selectedTenantId, setSelectedTenantId] = useState("");
  const [paymentMode, setPaymentMode] = useState<"UPI" | "NEFT" | "CHEQUE" | "RAZORPAY">("NEFT");
  const [baseAmount, setBaseAmount] = useState("");
  const [gstRate, setGstRate] = useState("18");
  const [extendDays, setExtendDays] = useState("365");
  const [txRef, setTxRef] = useState("");
  const [notes, setNotes] = useState("");
  const [reactivate, setReactivate] = useState(true);
  const [isSubmittingInvoice, setIsSubmittingInvoice] = useState(false);

  const loadData = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [planRows, tenantRows] = await Promise.all([
        superAdminFetch<SubscriptionPlan[]>("/plans"),
        superAdminFetch<TenantSummary[]>("/tenants"),
      ]);
      setPlans(planRows);
      const billable = tenantRows.filter((tenant) => tenant.status !== "ARCHIVED");
      setTenants(billable);

      const paramTenant = searchParams.get("tenant");
      if (paramTenant && billable.some((t) => t.id === paramTenant)) {
        setSelectedTenantId(paramTenant);
      } else if (!billable.some((t) => t.id === selectedTenantId)) {
        setSelectedTenantId(billable[0]?.id ?? "");
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load plans & tenants.");
    } finally {
      setIsLoading(false);
    }
  }, [searchParams, selectedTenantId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreatePlanModal = () => {
    setEditingPlan(null);
    setPlanCode("");
    setPlanName("");
    setMaxStudents("1000");
    setMaxStaff("100");
    setAnnualPrice("49999");
    setFeaturesNote('{"sms_alerts": true, "biometric_pos": true}');
    setPlanIsActive(true);
    setShowPlanModal(true);
  };

  const openEditPlanModal = (plan: SubscriptionPlan) => {
    setEditingPlan(plan);
    setPlanCode(plan.code);
    setPlanName(plan.name);
    setMaxStudents(String(plan.max_students));
    setMaxStaff(String(plan.max_staff));
    setAnnualPrice(String(plan.annual_price_inr));
    setFeaturesNote(JSON.stringify(plan.features_json || {}, null, 2));
    setPlanIsActive(plan.is_active);
    setShowPlanModal(true);
  };

  const handleSavePlan = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSavingPlan(true);
    try {
      let parsedFeatures: Record<string, unknown> = {};
      if (featuresNote.trim()) {
        try {
          parsedFeatures = JSON.parse(featuresNote);
        } catch {
          throw new Error("Features JSON must be a valid JSON object.");
        }
      }

      const payload = {
        code: planCode.trim().toUpperCase(),
        name: planName.trim(),
        max_students: Number(maxStudents),
        max_staff: Number(maxStaff),
        annual_price_inr: Number(annualPrice),
        features_json: parsedFeatures,
        is_active: planIsActive,
      };

      if (editingPlan) {
        await superAdminFetch<SubscriptionPlan>(`/plans/${editingPlan.id}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        });
        setSuccessMsg(`Updated subscription tier "${payload.name}" (${payload.code}).`);
      } else {
        await superAdminFetch<SubscriptionPlan>("/plans", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setSuccessMsg("New subscription tier added cleanly.");
      }

      setShowPlanModal(false);
      setEditingPlan(null);
      setPlanCode("");
      setPlanName("");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save plan.");
    } finally {
      setIsSavingPlan(false);
    }
  };

  const handleRecordInvoice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTenantId) return;
    setError(null);
    setIsSubmittingInvoice(true);
    try {
      const inv = await superAdminFetch<TenantInvoiceResponse>(
        `/tenants/${selectedTenantId}/invoices`,
        {
          method: "POST",
          body: JSON.stringify({
            payment_mode: paymentMode,
            base_amount_inr: baseAmount ? Number(baseAmount) : undefined,
            gst_rate_pct: Number(gstRate) || 18,
            extend_days: Number(extendDays) || 365,
            transaction_reference: txRef.trim() || undefined,
            notes: notes.trim() || undefined,
            reactivate,
          }),
        }
      );

      setRecordedInvoices((prev) => [inv, ...prev]);
      setSuccessMsg(
        `Invoice ${inv.invoice_number} recorded (${formatInr(inv.total_amount_inr)} incl. GST). Subscription extended through ${formatShortDate(inv.subscription_expires_at)}.`
      );
      setBaseAmount("");
      setTxRef("");
      setNotes("");
      await loadData();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to record B2B invoice payment.");
    } finally {
      setIsSubmittingInvoice(false);
    }
  };

  const selectedTenant = tenants.find((t) => t.id === selectedTenantId);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-slate-900 tracking-tight">
            Subscription Tiers & B2B Billing Ledger
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Configure SaaS tiers (Starter / Pro / Enterprise) and record GST-inclusive B2B school renewals.
          </p>
        </div>

        <button
          type="button"
          onClick={openCreatePlanModal}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold cursor-pointer self-start sm:self-auto"
        >
          <Plus className="w-4 h-4" />
          <span>Add Subscription Tier</span>
        </button>
      </div>

      {successMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{successMsg}</span>
          </div>
          <button type="button" onClick={() => setSuccessMsg(null)} className="text-emerald-700">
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

      {/* Subscription Tier Cards */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {plans.length === 0 ? (
          <div className="md:col-span-3 rounded-2xl bg-white border border-slate-200 p-8 text-center text-xs text-slate-400">
            {isLoading ? "Loading subscription tiers..." : "No subscription plans created yet."}
          </div>
        ) : (
          plans.map((p) => (
            <div
              key={p.id}
              className="rounded-2xl bg-white border border-slate-200 p-5 shadow-2xs flex flex-col justify-between space-y-4"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-mono font-bold uppercase px-2.5 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                    <Layers className="w-3 h-3" />
                    {p.code}
                  </span>
                  <div className="flex items-center gap-2">
                    <span
                      className={`text-[11px] font-semibold ${
                        p.is_active ? "text-emerald-600" : "text-slate-400"
                      }`}
                    >
                      {p.is_active ? "Active Tier" : "Inactive"}
                    </span>
                    <button
                      type="button"
                      onClick={() => openEditPlanModal(p)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-600 hover:text-slate-900 text-[11px] font-semibold transition-colors cursor-pointer"
                      title="Edit Subscription Plan"
                    >
                      <Pencil className="w-3 h-3" />
                      <span>Edit</span>
                    </button>
                  </div>
                </div>
                <h3 className="text-base font-bold text-slate-900 mt-3">{p.name}</h3>
                <div className="mt-1 text-2xl font-extrabold text-slate-900">
                  {formatInr(p.annual_price_inr)}
                  <span className="text-xs font-medium text-slate-500"> / year (excl. GST)</span>
                </div>
              </div>

              <div className="border-t border-slate-100 pt-3 space-y-1.5 text-xs text-slate-600">
                <div className="flex justify-between">
                  <span>Max Student Quota</span>
                  <span className="font-bold text-slate-900">
                    {p.max_students.toLocaleString("en-IN")}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span>Max Staff Quota</span>
                  <span className="font-bold text-slate-900">
                    {p.max_staff.toLocaleString("en-IN")}
                  </span>
                </div>
              </div>
            </div>
          ))
        )}
      </section>

      {/* Record B2B Invoice Payment Form + Session Ledger */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <section className="lg:col-span-5 rounded-2xl bg-white border border-slate-200 p-5 shadow-2xs">
          <div className="flex items-center gap-2.5 mb-4 pb-3 border-b border-slate-100">
            <div className="p-2 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200">
              <CreditCard className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Record B2B Invoice Payment</h3>
              <p className="text-[11px] text-slate-500">
                POST /api/v1/super-admin/tenants/&#123;id&#125;/invoices
              </p>
            </div>
          </div>

          <form onSubmit={handleRecordInvoice} className="space-y-3.5">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Target School Tenant *
              </label>
              <select
                required
                value={selectedTenantId}
                onChange={(e) => setSelectedTenantId(e.target.value)}
                className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
              >
                {tenants.length === 0 && <option value="">No tenants available</option>}
                {tenants.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.school_code} — {t.name} ({t.status})
                  </option>
                ))}
              </select>
              {selectedTenant && (
                <p className="mt-1 text-[11px] text-slate-500">
                  Plan: <span className="font-semibold">{selectedTenant.plan_name || "Custom"}</span> ·
                  Current Expiry: <span className="font-semibold">{formatShortDate(selectedTenant.subscription_expires_at)}</span>
                </p>
              )}
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Payment Mode *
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
                  Extend Days *
                </label>
                <input
                  type="number"
                  required
                  min={1}
                  max={3650}
                  value={extendDays}
                  onChange={(e) => setExtendDays(e.target.value)}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Base Amount (INR)
                </label>
                <input
                  type="number"
                  step="0.01"
                  min={1}
                  value={baseAmount}
                  onChange={(e) => setBaseAmount(e.target.value)}
                  placeholder="Optional if plan set"
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">GST %</label>
                <input
                  type="number"
                  step="0.5"
                  min={0}
                  max={50}
                  value={gstRate}
                  onChange={(e) => setGstRate(e.target.value)}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Transaction Reference / UTR
              </label>
              <input
                type="text"
                value={txRef}
                onChange={(e) => setTxRef(e.target.value)}
                placeholder="UTR / Cheque / Gateway Ref"
                className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 outline-none"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Notes</label>
              <input
                type="text"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Annual SaaS renewal FY 2026-27"
                className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
              />
            </div>

            <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={reactivate}
                onChange={(e) => setReactivate(e.target.checked)}
                className="rounded border-slate-300 text-indigo-600"
              />
              <span>Automatically reactivate school if suspended/grace</span>
            </label>

            <button
              type="submit"
              disabled={isSubmittingInvoice || !selectedTenantId}
              className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:bg-emerald-300 text-white text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
            >
              {isSubmittingInvoice && <Loader2 className="w-4 h-4 animate-spin" />}
              <span>Record Paid B2B Invoice</span>
            </button>
          </form>
        </section>

        {/* Recorded Invoices Display */}
        <section className="lg:col-span-7 rounded-2xl bg-white border border-slate-200 shadow-2xs overflow-hidden flex flex-col">
          <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Receipt className="w-4 h-4 text-indigo-600" />
              <h3 className="text-sm font-bold text-slate-900">Generated Billing Receipts</h3>
            </div>
            <span className="text-[11px] text-slate-500">Current session ledger</span>
          </div>

          <div className="overflow-x-auto flex-1">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-100 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <th className="py-2.5 px-4">Invoice No.</th>
                  <th className="py-2.5 px-4">Period</th>
                  <th className="py-2.5 px-4">Base</th>
                  <th className="py-2.5 px-4">GST</th>
                  <th className="py-2.5 px-4">Total</th>
                  <th className="py-2.5 px-4">Mode</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {recordedInvoices.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-12 text-center text-slate-400">
                      Submit a B2B payment on the left to generate a GST invoice record.
                    </td>
                  </tr>
                ) : (
                  recordedInvoices.map((inv) => (
                    <tr key={inv.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-4 font-mono font-bold text-indigo-700">
                        {inv.invoice_number}
                      </td>
                      <td className="py-3 px-4 text-slate-600 whitespace-nowrap">
                        {inv.billing_period_start} → {inv.billing_period_end}
                      </td>
                      <td className="py-3 px-4">{formatInr(inv.base_amount_inr)}</td>
                      <td className="py-3 px-4 text-slate-600">{formatInr(inv.gst_amount_inr)}</td>
                      <td className="py-3 px-4 font-bold text-emerald-700">
                        {formatInr(inv.total_amount_inr)}
                      </td>
                      <td className="py-3 px-4">
                        <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-semibold">
                          {inv.payment_mode}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {/* Create / Edit Plan Modal */}
      {showPlanModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">
                {editingPlan ? "Edit Subscription Plan" : "Create Subscription Plan"}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setShowPlanModal(false);
                  setEditingPlan(null);
                }}
                className="text-slate-400 hover:text-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSavePlan} className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Plan Code *
                  </label>
                  <input
                    type="text"
                    required
                    value={planCode}
                    onChange={(e) => setPlanCode(e.target.value.toUpperCase())}
                    placeholder="PRO"
                    className="w-full px-3 py-2 text-xs font-mono uppercase rounded-xl border border-slate-200 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Display Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={planName}
                    onChange={(e) => setPlanName(e.target.value)}
                    placeholder="WebKoder Pro"
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Max Students
                  </label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={maxStudents}
                    onChange={(e) => setMaxStudents(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Max Staff
                  </label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={maxStaff}
                    onChange={(e) => setMaxStaff(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Annual INR
                  </label>
                  <input
                    type="number"
                    required
                    min={0}
                    value={annualPrice}
                    onChange={(e) => setAnnualPrice(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Features JSON
                </label>
                <textarea
                  rows={2}
                  value={featuresNote}
                  onChange={(e) => setFeaturesNote(e.target.value)}
                  className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 outline-none"
                />
              </div>

              {editingPlan && (
                <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={planIsActive}
                    onChange={(e) => setPlanIsActive(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  <span>Active Tier (available for school onboarding)</span>
                </label>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowPlanModal(false);
                    setEditingPlan(null);
                  }}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSavingPlan}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                >
                  {isSavingPlan && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{editingPlan ? "Save Changes" : "Create Plan"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

