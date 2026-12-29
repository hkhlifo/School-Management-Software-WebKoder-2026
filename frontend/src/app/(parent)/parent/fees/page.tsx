"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  CreditCard,
  ShieldCheck,
  CheckCircle2,
  Clock,
  AlertTriangle,
  Printer,
  X,
  Receipt,
  Users,
  Building2,
  Sparkles,
  Edit3,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface PaymentConfirmation {
  id: string;
  receipt_id: string;
  message: string;
}

interface FeeLedgerSummary {
  total_annual_fee: number;
  total_paid_amount: number;
  total_pending_balance: number;
  overdue_amount: number;
}

interface Reversal {
  kind: "REFUND" | "REVERSAL";
  reversed_at: string;
}

interface LedgerReceipt {
  receipt_id: string;
  receipt_number: string;
  reversal: Reversal | null;
}

interface LedgerInstallment {
  installment_id: string;
  installment_name: string;
  due_date: string;
  amount_due: number;
  amount_paid: number;
  balance_amount: number;
  status: "PAID" | "PARTIAL" | "PENDING" | "OVERDUE";
  is_overdue: boolean;
  student_id?: string;
}

interface LedgerStudent {
  student_id: string;
  student_name: string;
  admission_number: string;
  class_name: string;
  is_financial_payer: boolean;
}

// GET /parent/fees/ledger answers for one student, or for every child of this parent.
interface StudentLedger extends LedgerStudent {
  mode: "SCOPED";
  summary: FeeLedgerSummary;
  installments: LedgerInstallment[];
  receipts: LedgerReceipt[];
}

interface FamilyLedger {
  mode: "FAMILY";
  family_summary: FeeLedgerSummary;
  wards: (LedgerStudent & { pending_balance: number })[];
  installments: LedgerInstallment[];
}

interface InstallmentItem {
  id: string;
  title: string;
  due_date: string;
  amount: number;
  paid_amount: number;
  balance: number;
  status: LedgerInstallment["status"];
  is_overdue: boolean;
}

interface WardLedger {
  student_id: string;
  admission_number: string;
  full_name: string;
  class_name: string;
  is_financial_payer: boolean;
  total_outstanding: number;
  installments: InstallmentItem[];
  receipts: LedgerReceipt[];
}

interface ReceiptDetails {
  school_profile?: SchoolProfile | null;
  school: {
    name: string;
    affiliation_number?: string | null;
    school_code?: string | null;
    address?: string | null;
  };
  receipt: {
    receipt_number: string;
    paid_at: string;
    amount_paid: number;
    payment_mode: string;
    verification_hash: string;
    reversal: Reversal | null;
  };
  student: {
    admission_number: string;
    full_name: string;
    class_name: string;
    section_name: string;
  };
  guardian: {
    guardian_name: string;
    relationship: string;
  };
}

function toWards(ledger: StudentLedger | FamilyLedger): WardLedger[] {
  const toWard = (student: LedgerStudent, outstanding: number, receipts: LedgerReceipt[]): WardLedger => ({
    student_id: student.student_id,
    admission_number: student.admission_number,
    full_name: student.student_name,
    class_name: student.class_name,
    is_financial_payer: student.is_financial_payer,
    total_outstanding: outstanding,
    installments: ledger.installments
      .filter((i) => i.amount_due > 0 && (!i.student_id || i.student_id === student.student_id))
      .map((i) => ({
        id: i.installment_id,
        title: i.installment_name,
        due_date: i.due_date,
        amount: i.amount_due,
        paid_amount: i.amount_paid,
        balance: i.balance_amount,
        status: i.status,
        is_overdue: i.is_overdue,
      })),
    receipts,
  });

  return ledger.mode === "FAMILY"
    ? ledger.wards.map((ward) => toWard(ward, ward.pending_balance, []))
    : [toWard(ledger, ledger.summary.total_pending_balance, ledger.receipts)];
}

export default function ParentFeesPage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [includeAllWards, setIncludeAllWards] = useState(false);
  const [isFinancialPayer, setIsFinancialPayer] = useState(true);
  const [summary, setSummary] = useState<FeeLedgerSummary | null>(null);
  const [wards, setWards] = useState<WardLedger[]>([]);
  const [confirmations, setConfirmations] = useState<PaymentConfirmation[]>([]);

  // Cart / Batch Selection
  const [selectedInstallmentIds, setSelectedInstallmentIds] = useState<string[]>([]);
  const [paymentMode, setPaymentMode] = useState<"ONLINE_UPI" | "NET_BANKING" | "ONLINE_CARD">("ONLINE_UPI");

  // Single Pay Modal
  const [payTarget, setPayTarget] = useState<InstallmentItem | null>(null);
  const [payAmount, setPayAmount] = useState<string>("");

  // Receipt Modal
  const [viewingReceipt, setViewingReceipt] = useState<ReceiptDetails | null>(null);

  // Correction Request Modal
  const [showCorrectionModal, setShowCorrectionModal] = useState(false);
  const [correctionStudentId, setCorrectionStudentId] = useState("");
  const [correctionField, setCorrectionField] = useState("address");
  const [currentVal, setCurrentVal] = useState("");
  const [requestedVal, setRequestedVal] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionSubmitting, setCorrectionSubmitting] = useState(false);
  const [correctionSuccess, setCorrectionSuccess] = useState<string | null>(null);
  const [correctionError, setCorrectionError] = useState<string | null>(null);

  const fetchLedger = useCallback(async (allWards: boolean) => {
    try {
      setLoading(true);
      setError(null);

      let sid = typeof window !== "undefined" ? localStorage.getItem("educore_parent_active_ward_id") : null;
      if (!sid && !allWards) {
        const ctxRes = await fetch("/api/v1/parent/context");
        if (ctxRes.ok) {
          const ctxJson = await ctxRes.json();
          sid = ctxJson.data?.active_ward_id || ctxJson.active_ward_id;
          if (sid && typeof window !== "undefined") {
            localStorage.setItem("educore_parent_active_ward_id", sid);
          }
        }
      }

      const q = new URLSearchParams();
      if (!allWards && sid) {
        q.append("student_id", sid);
      }
      if (allWards) {
        q.append("include_all_wards", "true");
      }

      const res = await fetch(`/api/v1/parent/fees/ledger?${q.toString()}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load fee ledger.");
      }

      const ledger: StudentLedger | FamilyLedger = await res.json();
      const ledgerWards = toWards(ledger);
      setIsFinancialPayer(ledgerWards.some((ward) => ward.is_financial_payer));
      setSummary(ledger.mode === "FAMILY" ? ledger.family_summary : ledger.summary);
      setWards(ledgerWards);

      if (ledgerWards.length > 0 && !correctionStudentId) {
        setCorrectionStudentId(ledgerWards[0].student_id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Error loading ledger.");
    } finally {
      setLoading(false);
    }
  }, [correctionStudentId]);

  useEffect(() => {
    fetchLedger(includeAllWards);
  }, [includeAllWards, fetchLedger]);

  useEffect(() => {
    const controller = new AbortController();
    async function loadConfirmations() {
      try {
        const response = await fetch("/api/v1/parent/fees/payment-confirmations", {
          cache: "no-store",
          signal: controller.signal,
        });
        if (response.ok) setConfirmations(await response.json());
      } catch {
        // Keep the fee ledger usable if the separate confirmation feed is unavailable.
      }
    }
    void loadConfirmations();
    return () => controller.abort();
  }, []);

  const toggleSelectInstallment = (id: string) => {
    setSelectedInstallmentIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleSelectAllUnpaid = () => {
    const allUnpaid: string[] = [];
    wards.forEach((w) => {
      w.installments.forEach((inst) => {
        if (inst.status !== "PAID") {
          allUnpaid.push(inst.id);
        }
      });
    });
    if (selectedInstallmentIds.length === allUnpaid.length) {
      setSelectedInstallmentIds([]);
    } else {
      setSelectedInstallmentIds(allUnpaid);
    }
  };

  const openReceiptModal = async (receiptId: string) => {
    try {
      const res = await fetch(`/api/v1/parent/fees/receipts/${receiptId}`);
      if (!res.ok) {
        throw new Error("Failed to load receipt details.");
      }
      const data = await res.json();
      setViewingReceipt(data);
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : "Failed to load receipt.");
    }
  };

  const showPaymentAvailability = () => {
    alert("Online checkout is unavailable. Contact the school fee office to make a payment.");
  };

  const handleCorrectionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setCorrectionSubmitting(true);
      setCorrectionError(null);
      setCorrectionSuccess(null);

      const res = await fetch("/api/v1/parent/profile/correction-request", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          student_id: correctionStudentId,
          field_name: correctionField,
          current_value: currentVal || undefined,
          requested_value: requestedVal,
          reason: correctionReason,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to submit correction request.");
      }

      setCorrectionSuccess("Correction request logged successfully for registrar review.");
      setCurrentVal("");
      setRequestedVal("");
      setCorrectionReason("");
      setTimeout(() => {
        setShowCorrectionModal(false);
        setCorrectionSuccess(null);
      }, 1500);
    } catch (err: unknown) {
      setCorrectionError(err instanceof Error ? err.message : "Submission failed.");
    } finally {
      setCorrectionSubmitting(false);
    }
  };

  const selectedTotal = wards.reduce((sum, w) => {
    return (
      sum +
      w.installments
        .filter((i) => selectedInstallmentIds.includes(i.id))
        .reduce((sub, i) => sub + i.balance, 0)
    );
  }, 0);

  return (
    <div className="space-y-6 max-w-6xl mx-auto pb-16">
      {confirmations.length > 0 && (
        <section className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950">
          <h2 className="font-semibold">Recent payment confirmations</h2>
          <ul className="mt-2 divide-y divide-emerald-200">
            {confirmations.map((confirmation) => (
              <li key={confirmation.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>{confirmation.message}</span>
                <button
                  type="button"
                  onClick={() => void openReceiptModal(confirmation.receipt_id)}
                  className="font-semibold underline"
                >
                  View receipt
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {/* Header */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-2xl bg-emerald-50 text-emerald-600 flex items-center justify-center border border-emerald-100 shadow-sm">
            <CreditCard className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold text-slate-900 tracking-tight">Fee Ledger & Settlements</h1>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                ACID ROW-LOCKED
              </span>
            </div>
            <p className="text-xs text-slate-500">
              Installments, payments and receipts
            </p>
          </div>
        </div>

        {/* View Mode & Actions */}
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowCorrectionModal(true)}
            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50 transition"
          >
            <Edit3 className="w-3.5 h-3.5 text-slate-500" />
            Profile Correction
          </button>
          <div className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200 text-xs">
            <button
              onClick={() => setIncludeAllWards(false)}
              className={`px-3 py-1 rounded-lg font-medium transition ${
                !includeAllWards
                  ? "bg-white text-slate-800 shadow-xs font-semibold"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              Active Ward
            </button>
            <button
              onClick={() => setIncludeAllWards(true)}
              className={`flex items-center gap-1 px-3 py-1 rounded-lg font-medium transition ${
                includeAllWards
                  ? "bg-white text-slate-800 shadow-xs font-semibold"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              Family Combined
            </button>
          </div>
        </div>
      </div>

      {/* Permission / Financial Payer Warning */}
      {!isFinancialPayer && (
        <div className="bg-amber-50 border border-amber-200 rounded-2xl p-4 flex items-start gap-3 text-amber-900">
          <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div className="text-xs">
            <p className="font-semibold">Restricted Financial Permissions</p>
            <p className="text-amber-700 mt-0.5">
              Your guardian profile is linked in read-only mode for academic oversight. Only the designated primary
              financial payer can process live payment transactions.
            </p>
          </div>
        </div>
      )}

      {/* KPI Cards */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
            <div className="flex items-center justify-between text-slate-500 text-xs mb-1">
              <span>Total Invoiced</span>
              <Building2 className="w-4 h-4 text-slate-400" />
            </div>
            <div className="text-xl font-bold text-slate-900">
              ₹{summary.total_annual_fee.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">Session 2026-2027</div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
            <div className="flex items-center justify-between text-slate-500 text-xs mb-1">
              <span>Total Settled</span>
              <CheckCircle2 className="w-4 h-4 text-emerald-500" />
            </div>
            <div className="text-xl font-bold text-emerald-600">
              ₹{summary.total_paid_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            </div>
            <div className="text-[11px] text-emerald-600/80 mt-0.5 font-medium">Receipts Verified</div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
            <div className="flex items-center justify-between text-slate-500 text-xs mb-1">
              <span>Outstanding Due</span>
              <Clock className="w-4 h-4 text-blue-500" />
            </div>
            <div className="text-xl font-bold text-slate-900">
              ₹{summary.total_pending_balance.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">Pending Installments</div>
          </div>

          <div
            className={`rounded-2xl border p-4 shadow-xs ${
              summary.overdue_amount > 0
                ? "bg-rose-50/50 border-rose-200"
                : "bg-white border-slate-200"
            }`}
          >
            <div className="flex items-center justify-between text-slate-500 text-xs mb-1">
              <span>Overdue Balance</span>
              <AlertTriangle
                className={`w-4 h-4 ${summary.overdue_amount > 0 ? "text-rose-500" : "text-slate-300"}`}
              />
            </div>
            <div
              className={`text-xl font-bold ${
                summary.overdue_amount > 0 ? "text-rose-600" : "text-slate-900"
              }`}
            >
              ₹{summary.overdue_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
            </div>
            <div
              className={`text-[11px] mt-0.5 ${
                summary.overdue_amount > 0 ? "text-rose-600 font-semibold" : "text-slate-400"
              }`}
            >
              {summary.overdue_amount > 0 ? "Urgent Action Required" : "No overdue items"}
            </div>
          </div>
        </div>
      )}

      {/* Cart / Batch Checkout Bar */}
      {selectedInstallmentIds.length > 0 && isFinancialPayer && (
        <div className="bg-gradient-to-r from-emerald-600 to-teal-700 text-white rounded-2xl p-4 shadow-lg flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white/20 flex items-center justify-center">
              <Sparkles className="w-5 h-5 text-white" />
            </div>
            <div>
              <p className="text-xs text-emerald-100 font-medium">Atomic Multi-Installment Cart</p>
              <h3 className="text-lg font-bold">
                {selectedInstallmentIds.length} item(s) selected • ₹
                {selectedTotal.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
              </h3>
            </div>
          </div>

          <div className="flex items-center gap-2 w-full sm:w-auto">
            <select
              value={paymentMode}
              onChange={(e) => setPaymentMode(e.target.value as any)}
              className="bg-white/10 border border-white/30 text-white rounded-xl px-3 py-2 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-white/40"
            >
              <option value="ONLINE_UPI" className="text-slate-900">
                UPI (GPay / PhonePe)
              </option>
              <option value="NET_BANKING" className="text-slate-900">
                Net Banking
              </option>
              <option value="ONLINE_CARD" className="text-slate-900">
                Credit / Debit Card
              </option>
            </select>

            <button
              onClick={showPaymentAvailability}
              className="flex-1 sm:flex-none px-5 py-2 rounded-xl bg-white text-emerald-800 text-xs font-bold hover:bg-emerald-50 transition shadow-xs flex items-center justify-center gap-1.5 disabled:opacity-50"
            >
              Payment Help
            </button>
          </div>
        </div>
      )}

      {/* Wards & Installments List */}
      {loading ? (
        <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center text-slate-500">
          <Clock className="w-8 h-8 mx-auto text-slate-300 animate-spin mb-3" />
          <p className="text-xs font-medium">Loading live fee ledgers...</p>
        </div>
      ) : error ? (
        <div className="bg-rose-50 border border-rose-200 rounded-3xl p-8 text-center text-rose-700">
          <AlertTriangle className="w-8 h-8 mx-auto text-rose-500 mb-2" />
          <p className="text-sm font-semibold">{error}</p>
        </div>
      ) : wards.length === 0 ? (
        <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center text-slate-500">
          <CreditCard className="w-10 h-10 mx-auto text-slate-300 mb-2" />
          <p className="text-sm font-medium">No fee installment schedules found for your ward(s).</p>
        </div>
      ) : (
        <div className="space-y-6">
          {wards.map((ward) => (
            <div
              key={ward.student_id}
              className="bg-white rounded-3xl border border-slate-200 shadow-xs overflow-hidden"
            >
              {/* Ward Header */}
              <div className="bg-slate-50/70 border-b border-slate-200 px-6 py-4 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="w-9 h-9 rounded-xl bg-indigo-50 text-indigo-600 font-bold flex items-center justify-center text-xs border border-indigo-100">
                    {ward.full_name.slice(0, 2).toUpperCase()}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-sm font-bold text-slate-900">{ward.full_name}</h2>
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-200/70 text-slate-700">
                        {ward.class_name}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-400">Adm No: {ward.admission_number}</p>
                  </div>
                </div>

                <div className="flex items-center gap-3 text-xs">
                  <div className="text-right">
                    <span className="text-slate-400 text-[10px] block">Ward Outstanding</span>
                    <span className="font-bold text-slate-900">
                      ₹{ward.total_outstanding.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                    </span>
                  </div>
                  {ward.installments.some((i) => i.status !== "PAID") && (
                    <button
                      onClick={handleSelectAllUnpaid}
                      className="text-[11px] font-semibold text-emerald-600 hover:text-emerald-700 underline"
                    >
                      Select Unpaid
                    </button>
                  )}
                </div>
              </div>

              {/* Installment Table */}
              <div className="divide-y divide-slate-100">
                {ward.installments.map((inst) => {
                  const isSelected = selectedInstallmentIds.includes(inst.id);
                  const isPaid = inst.status === "PAID";
                  const isOverdue = inst.is_overdue;

                  return (
                    <div
                      key={inst.id}
                      className={`p-4 sm:p-5 flex flex-col lg:flex-row items-start lg:items-center justify-between gap-4 transition ${
                        isSelected ? "bg-emerald-50/40" : "hover:bg-slate-50/50"
                      }`}
                    >
                      <div className="flex items-start gap-3 w-full lg:w-auto">
                        {!isPaid && ward.is_financial_payer && (
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleSelectInstallment(inst.id)}
                            className="mt-1 w-4 h-4 rounded text-emerald-600 focus:ring-emerald-500 border-slate-300"
                          />
                        )}

                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <h3 className="text-sm font-semibold text-slate-900">{inst.title}</h3>
                            {isPaid ? (
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 flex items-center gap-1">
                                <CheckCircle2 className="w-3 h-3" />
                                PAID
                              </span>
                            ) : isOverdue ? (
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 flex items-center gap-1">
                                <AlertTriangle className="w-3 h-3" />
                                OVERDUE
                              </span>
                            ) : inst.status === "PARTIAL" ? (
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">
                                PARTIAL
                              </span>
                            ) : (
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                                DUE
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                            <span>Due Date: {inst.due_date}</span>
                            <span>•</span>
                            <span>Amount: ₹{inst.amount.toFixed(2)}</span>
                            {inst.paid_amount > 0 && (
                              <>
                                <span>•</span>
                                <span className="text-emerald-600 font-medium">
                                  Paid: ₹{inst.paid_amount.toFixed(2)}
                                </span>
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* Right Action / Balance */}
                      <div className="flex items-center justify-between lg:justify-end gap-4 w-full lg:w-auto pt-2 lg:pt-0 border-t lg:border-t-0 border-slate-100">
                        <div className="text-left lg:text-right">
                          <span className="text-[10px] text-slate-400 block">Balance Payable</span>
                          <span className="text-sm font-bold text-slate-900">
                            ₹{inst.balance.toFixed(2)}
                          </span>
                        </div>

                        {!isPaid && ward.is_financial_payer && (
                          <button
                            onClick={() => {
                              setPayTarget(inst);
                              setPayAmount(inst.balance.toString());
                            }}
                            className="px-4 py-2 text-xs font-bold rounded-xl bg-emerald-600 text-white hover:bg-emerald-700 transition shadow-xs"
                          >
                            Payment Options
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
                {ward.installments.length === 0 && (
                  <p className="p-5 text-xs text-slate-500">No fees have been recorded for this student yet.</p>
                )}
              </div>

              {ward.receipts.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 px-6 py-4">
                  {ward.receipts.map((receipt) => (
                    <button
                      key={receipt.receipt_id}
                      onClick={() => openReceiptModal(receipt.receipt_id)}
                      className="text-[11px] font-semibold text-emerald-700 bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 px-2.5 py-1 rounded-lg flex items-center gap-1 transition shadow-2xs"
                    >
                      <Receipt className="w-3 h-3 text-emerald-600" />
                      Receipt {receipt.receipt_number}
                      {receipt.reversal && (
                        <span className="text-amber-700">({receipt.reversal.kind === "REFUND" ? "refunded" : "reversed"})</span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Pay Single Installment Modal */}
      {payTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-xs p-4">
          <div className="bg-white rounded-3xl max-w-md w-full p-6 shadow-2xl border border-slate-100 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">Fee Installment Details</h3>
                <p className="text-xs text-slate-500">{payTarget.title}</p>
              </div>
              <button
                onClick={() => setPayTarget(null)}
                className="w-8 h-8 rounded-full hover:bg-slate-100 flex items-center justify-center text-slate-400 hover:text-slate-600"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div className="bg-slate-50 rounded-2xl p-3 border border-slate-200/70 space-y-1">
                <div className="flex justify-between text-slate-600">
                  <span>Total Installment Amount:</span>
                  <span className="font-semibold text-slate-900">₹{payTarget.amount.toFixed(2)}</span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Already Paid:</span>
                  <span className="font-semibold text-emerald-600">₹{payTarget.paid_amount.toFixed(2)}</span>
                </div>
                <div className="flex justify-between text-slate-900 font-bold pt-1 border-t border-slate-200">
                  <span>Remaining Balance:</span>
                  <span>₹{payTarget.balance.toFixed(2)}</span>
                </div>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Payment Amount (₹)</label>
                <input
                  type="number"
                  step="0.01"
                  value={payAmount}
                  onChange={(e) => setPayAmount(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Payment Mode</label>
                <select
                  value={paymentMode}
                  onChange={(e) => setPaymentMode(e.target.value as any)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs font-semibold focus:outline-none focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="ONLINE_UPI">UPI (Google Pay, PhonePe, Paytm)</option>
                  <option value="NET_BANKING">Net Banking (All Indian Banks)</option>
                  <option value="ONLINE_CARD">Credit / Debit Card</option>
                </select>
              </div>

              <div className="bg-emerald-50 border border-emerald-100 rounded-xl p-3 text-[11px] text-emerald-800 flex items-start gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                <span>
                  Online checkout is unavailable. Contact the school fee office to make a payment.
                </span>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                onClick={() => setPayTarget(null)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 transition"
              >
                Cancel
              </button>
              <button
                onClick={showPaymentAvailability}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-emerald-600 text-white hover:bg-emerald-700 transition shadow-xs flex items-center gap-1.5 disabled:opacity-50"
              >
                Payment Help
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Printable SHA-256 Digital Receipt Modal */}
      {viewingReceipt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="bg-white rounded-3xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 sm:p-8 shadow-2xl border border-slate-100 space-y-6">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4 print:hidden">
              <div className="flex items-center gap-2">
                <Receipt className="w-5 h-5 text-emerald-600" />
                <h3 className="text-base font-bold text-slate-900">Official Fee Receipt</h3>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => window.print()}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 transition shadow-2xs"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Print / PDF
                </button>
                <button
                  onClick={() => setViewingReceipt(null)}
                  className="w-8 h-8 rounded-full hover:bg-slate-100 flex items-center justify-center text-slate-400 hover:text-slate-600"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Printable Receipt Paper */}
            <div className="space-y-6 border border-slate-200 rounded-2xl p-6 bg-slate-50/30">
              <div className="text-center border-b border-slate-200 pb-4 space-y-1">
                <h2 className="text-lg font-black text-slate-900 tracking-tight">
                  {viewingReceipt.school_profile?.name || viewingReceipt.school.name}
                </h2>
                <p className="text-xs text-slate-500">
                  Affiliation No:{" "}
                  {viewingReceipt.school_profile?.affiliation_number ||
                    viewingReceipt.school.affiliation_number ||
                    "—"}{" "}
                  • School Code:{" "}
                  {viewingReceipt.school_profile?.school_code ||
                    viewingReceipt.school.school_code ||
                    "—"}
                </p>
                <p className="text-[11px] text-slate-400">
                  {[
                    viewingReceipt.school_profile?.address_line,
                    viewingReceipt.school_profile?.city,
                    viewingReceipt.school_profile?.state,
                  ]
                    .filter(Boolean)
                    .join(", ") || viewingReceipt.school.address || ""}
                </p>
                {viewingReceipt.school_profile?.section_80c_registration_no && (
                  <p className="text-[11px] font-semibold text-emerald-700">
                    Section 80C Reg: {viewingReceipt.school_profile.section_80c_registration_no}
                  </p>
                )}
              </div>

              {viewingReceipt.receipt.reversal && (
                <p className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs font-semibold text-amber-900">
                  This payment was {viewingReceipt.receipt.reversal.kind === "REFUND" ? "refunded" : "reversed"} on{" "}
                  {viewingReceipt.receipt.reversal.reversed_at.slice(0, 10)}. This receipt is no longer valid.
                </p>
              )}

              <div className="grid grid-cols-2 gap-4 text-xs">
                <div>
                  <span className="text-[10px] text-slate-400 uppercase tracking-wider block">Receipt Number</span>
                  <span className="font-bold text-slate-900 font-mono text-sm">
                    {viewingReceipt.receipt.receipt_number}
                  </span>
                </div>
                <div className="text-right">
                  <span className="text-[10px] text-slate-400 uppercase tracking-wider block">Payment Date</span>
                  <span className="font-bold text-slate-900 font-mono">
                    {viewingReceipt.receipt.paid_at.slice(0, 10)}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase tracking-wider block">Student Ward</span>
                  <span className="font-bold text-slate-900">{viewingReceipt.student.full_name}</span>
                  <span className="text-slate-500 block text-[11px]">
                    Adm: {viewingReceipt.student.admission_number} ({viewingReceipt.student.class_name}-
                    {viewingReceipt.student.section_name})
                  </span>
                </div>
                <div className="text-right">
                  <span className="text-[10px] text-slate-400 uppercase tracking-wider block">Guardian</span>
                  <span className="font-bold text-slate-900">{viewingReceipt.guardian.guardian_name}</span>
                  <span className="text-slate-500 block text-[11px]">
                    Relation: {viewingReceipt.guardian.relationship}
                  </span>
                </div>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden bg-white text-xs">
                <table className="w-full text-left">
                  <thead className="bg-slate-100/70 border-b border-slate-200 text-slate-600 font-semibold text-[11px]">
                    <tr>
                      <th className="py-2 px-3">Description</th>
                      <th className="py-2 px-3 text-right">Amount (INR)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    <tr>
                      <td className="py-2.5 px-3 font-semibold text-slate-800">
                        Fee payment ({viewingReceipt.receipt.payment_mode.replace(/_/g, " ")})
                      </td>
                      <td className="py-2.5 px-3 text-right font-bold text-slate-900">
                        ₹{viewingReceipt.receipt.amount_paid.toFixed(2)}
                      </td>
                    </tr>
                  </tbody>
                  <tfoot className="bg-slate-50 font-bold border-t border-slate-200 text-slate-900">
                    <tr>
                      <td className="py-2 px-3">Net Settled</td>
                      <td className="py-2 px-3 text-right text-emerald-600 text-sm">
                        ₹{(viewingReceipt.receipt.reversal ? 0 : viewingReceipt.receipt.amount_paid).toFixed(2)}
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>

              <div className="pt-3 border-t border-slate-200 space-y-1 text-center">
                <span className="text-[10px] text-slate-400 uppercase tracking-widest font-semibold block">
                  Cryptographic Verification Seal (SHA-256)
                </span>
                <p className="font-mono text-[9px] text-slate-600 break-all select-all bg-white p-2 rounded-lg border border-slate-200">
                  {viewingReceipt.receipt.verification_hash}
                </p>
                <p className="text-[10px] text-slate-400">
                  Digitally issued by{" "}
                  {viewingReceipt.school_profile?.name || viewingReceipt.school.name}. No
                  physical signature required.
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Demographic Correction Request Modal */}
      {showCorrectionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 backdrop-blur-xs p-4">
          <div className="bg-white rounded-3xl max-w-md w-full p-6 shadow-2xl border border-slate-100 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900">Demographic Correction Request</h3>
                <p className="text-xs text-slate-500">Submit official correction for Registrar review</p>
              </div>
              <button
                onClick={() => setShowCorrectionModal(false)}
                className="w-8 h-8 rounded-full hover:bg-slate-100 flex items-center justify-center text-slate-400 hover:text-slate-600"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCorrectionSubmit} className="space-y-3 text-xs">
              {correctionError && (
                <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-[11px]">
                  {correctionError}
                </div>
              )}
              {correctionSuccess && (
                <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-[11px]">
                  {correctionSuccess}
                </div>
              )}

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Select Ward</label>
                <select
                  value={correctionStudentId}
                  onChange={(e) => setCorrectionStudentId(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 font-medium focus:ring-2 focus:ring-emerald-500"
                >
                  {wards.map((w) => (
                    <option key={w.student_id} value={w.student_id}>
                      {w.full_name} ({w.admission_number})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Field to Correct</label>
                <select
                  value={correctionField}
                  onChange={(e) => setCorrectionField(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 font-medium focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="address">Residential Address</option>
                  <option value="emergency_contact">Emergency Contact Phone</option>
                  <option value="date_of_birth">Date of Birth</option>
                  <option value="blood_group">Blood Group</option>
                  <option value="medical_notes">Medical Condition / Allergies</option>
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Current Registered Value (Optional)</label>
                <input
                  type="text"
                  value={currentVal}
                  onChange={(e) => setCurrentVal(e.target.value)}
                  placeholder="e.g. Old phone or address"
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 font-medium focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Requested Correct Value</label>
                <input
                  type="text"
                  required
                  value={requestedVal}
                  onChange={(e) => setRequestedVal(e.target.value)}
                  placeholder="e.g. +91 98765 43210 or New flat address"
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 font-medium focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Reason / Supporting Document Details</label>
                <textarea
                  required
                  rows={2}
                  value={correctionReason}
                  onChange={(e) => setCorrectionReason(e.target.value)}
                  placeholder="e.g. Family relocated; utility bill submitted to administration."
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 font-medium focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setShowCorrectionModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={correctionSubmitting}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-slate-900 text-white hover:bg-slate-800 transition shadow-xs disabled:opacity-50"
                >
                  {correctionSubmitting ? "Submitting..." : "Submit to Registrar"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
