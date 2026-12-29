"use client";

import React, { useEffect, useState } from "react";
import {
  CreditCard,
  Receipt,
  CheckCircle2,
  AlertCircle,
  Clock,
  Printer,
  X,
  RefreshCw,
  ShieldCheck,
  Building,
  School,
  Wallet,
  Calendar,
  Layers,
  ChevronRight,
  Lock,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface FeeSummary {
  total_annual_fee: number;
  total_paid_amount: number;
  total_pending_balance: number;
  overdue_amount: number;
  installments_total_count: number;
  installments_paid_count: number;
  installments_overdue_count: number;
}

interface FeeInstallment {
  installment_id: string;
  installment_name: string;
  fee_head_name: string | null;
  due_date: string;
  amount_due: number;
  amount_paid: number;
  balance_amount: number;
  status: "PAID" | "PARTIAL" | "PENDING" | "OVERDUE";
  is_overdue: boolean;
  last_payment_date: string | null;
  receipt_number: string | null;
  transaction_id: string | null;
}

interface Reversal {
  kind: "REFUND" | "REVERSAL";
  reversed_at: string;
}

interface DigitalReceipt {
  receipt_id: string;
  receipt_number: string;
  installment_id: string;
  installment_name: string;
  amount_paid: number;
  payment_mode: string;
  transaction_reference: string | null;
  paid_at: string;
  reversal: Reversal | null;
}

interface FeeLedgerData {
  student_id: string;
  admission_number: string;
  full_name: string;
  class_name: string;
  section_name: string;
  session_name: string;
  summary: FeeSummary;
  installments: FeeInstallment[];
  receipts: DigitalReceipt[];
}

interface ReceiptDetailPayload {
  school_profile?: SchoolProfile | null;
  school: {
    name: string;
    affiliation_number: string;
    school_code: string;
    address: string;
    contact_phone: string;
    contact_email: string;
  };
  receipt: {
    receipt_id: string;
    receipt_number: string;
    paid_at: string;
    amount_paid: number;
    payment_mode: string;
    transaction_reference: string | null;
    notes: string | null;
    verification_hash: string;
    reversal: Reversal | null;
  };
  student: {
    student_id: string;
    full_name: string;
    admission_number: string;
    class_name: string;
    section_name: string;
    academic_year: string;
  };
}

export default function StudentFeesPage() {
  const [data, setData] = useState<FeeLedgerData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Payment Modal State
  const [isPayModalOpen, setIsPayModalOpen] = useState<boolean>(false);
  const [selectedInstallment, setSelectedInstallment] = useState<FeeInstallment | null>(null);
  const [payAmount, setPayAmount] = useState<number>(0);
  const [payMode, setPayMode] = useState<string>("ONLINE_UPI");
  const [paymentError, setPaymentError] = useState<string | null>(null);

  // Printable Receipt Modal State
  const [isReceiptModalOpen, setIsReceiptModalOpen] = useState<boolean>(false);
  const [receiptDetail, setReceiptDetail] = useState<ReceiptDetailPayload | null>(null);
  const [receiptLoading, setReceiptLoading] = useState<boolean>(false);

  // Active Tab: Installment Schedule vs Receipts History
  const [activeTab, setActiveTab] = useState<"INSTALLMENTS" | "RECEIPTS">("INSTALLMENTS");

  const fetchLedger = async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await fetch("/api/v1/student/fees/ledger");
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load fee ledger.");
      }
      const json: FeeLedgerData = await res.json();
      setData(json);
    } catch (err: any) {
      setError(err.message || "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchLedger();
  }, []);

  // Open Payment Modal
  const handleOpenPayModal = (inst: FeeInstallment) => {
    setSelectedInstallment(inst);
    setPayAmount(inst.balance_amount);
    setPayMode("ONLINE_UPI");
    setPaymentError(null);
    setIsPayModalOpen(true);
  };

  const showPaymentAvailability = () => {
    setPaymentError("Online checkout is unavailable. Contact the school fee office to make a payment.");
  };

  // Open & Fetch Digital Receipt
  const handleOpenReceipt = async (receiptId: string) => {
    setIsReceiptModalOpen(true);
    try {
      setReceiptLoading(true);
      const res = await fetch(`/api/v1/student/fees/receipts/${encodeURIComponent(receiptId)}`);
      if (!res.ok) {
        throw new Error("Unable to load receipt details.");
      }
      const json = await res.json();
      setReceiptDetail(json);
    } catch (err: any) {
      alert(err.message || "Failed to fetch receipt.");
      setIsReceiptModalOpen(false);
    } finally {
      setReceiptLoading(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-28 bg-slate-100 rounded-3xl" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="h-32 bg-slate-100 rounded-2xl" />
          <div className="h-32 bg-slate-100 rounded-2xl" />
          <div className="h-32 bg-slate-100 rounded-2xl" />
          <div className="h-32 bg-slate-100 rounded-2xl" />
        </div>
        <div className="h-96 bg-slate-100 rounded-2xl" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="bg-red-50 border border-red-200 rounded-2xl p-8 text-center space-y-4">
        <AlertCircle className="w-10 h-10 text-red-500 mx-auto" />
        <h3 className="text-lg font-bold text-red-900">Failed to Load Fee Ledger</h3>
        <p className="text-sm text-red-600 max-w-md mx-auto">{error}</p>
        <button
          onClick={fetchLedger}
          className="inline-flex items-center gap-2 px-4 py-2 bg-red-600 text-white rounded-xl text-xs font-semibold hover:bg-red-700 transition"
        >
          <RefreshCw className="w-4 h-4" /> Try Again
        </button>
      </div>
    );
  }

  const { summary } = data;
  const validReceipt = data.receipts.find((receipt) => !receipt.reversal);

  return (
    <div className="space-y-6">
      {/* 1. Page Header */}
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200/90 shadow-2xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-50 border border-emerald-100/80 text-emerald-700 text-xs font-semibold mb-3">
              <ShieldCheck className="w-3.5 h-3.5" />
              Verified Institutional Fee Ledger
            </div>
            <h1 className="text-2xl sm:text-3xl font-black text-slate-900 tracking-tight">
              Fee Installments &amp; Digital Receipts
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Class {data.class_name} • Section {data.section_name} • Adm No: {data.admission_number} • Session: {data.session_name}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setActiveTab("INSTALLMENTS")}
              className={`px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                activeTab === "INSTALLMENTS"
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:text-slate-900"
              }`}
            >
              Installment Schedule
            </button>
            <button
              onClick={() => setActiveTab("RECEIPTS")}
              className={`px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer ${
                activeTab === "RECEIPTS"
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:text-slate-900"
              }`}
            >
              Receipts ({data.receipts.length})
            </button>
          </div>
        </div>
      </div>

      {/* 2. Fee Summary KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Total Annual Fee */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Total Annual Fee
            </span>
            <div className="p-2 rounded-xl bg-slate-100 text-slate-700">
              <Building className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 text-2xl sm:text-3xl font-black text-slate-900">
            ₹{summary.total_annual_fee.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
          </div>
          <p className="mt-2 text-xs text-slate-400">
            {summary.installments_total_count} scheduled {summary.installments_total_count === 1 ? "installment" : "installments"}
          </p>
        </div>

        {/* Total Paid Amount */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Total Paid
            </span>
            <div className="p-2 rounded-xl bg-emerald-50 text-emerald-600">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 text-2xl sm:text-3xl font-black text-emerald-600">
            ₹{summary.total_paid_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
          </div>
          <p className="mt-2 text-xs text-slate-400">
            {summary.installments_paid_count} installments settled
          </p>
        </div>

        {/* Pending Balance */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Pending Balance
            </span>
            <div className="p-2 rounded-xl bg-blue-50 text-blue-600">
              <Wallet className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 text-2xl sm:text-3xl font-black text-slate-900">
            ₹{summary.total_pending_balance.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
          </div>
          <p className="mt-2 text-xs text-slate-400">
            {summary.total_pending_balance <= 0 ? "All dues cleared" : "Payable across sessions"}
          </p>
        </div>

        {/* Overdue Amount */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Overdue Amount
            </span>
            <div
              className={`p-2 rounded-xl ${
                summary.overdue_amount > 0
                  ? "bg-rose-50 text-rose-600"
                  : "bg-emerald-50 text-emerald-600"
              }`}
            >
              {summary.overdue_amount > 0 ? (
                <AlertCircle className="w-4 h-4" />
              ) : (
                <CheckCircle2 className="w-4 h-4" />
              )}
            </div>
          </div>
          <div
            className={`mt-3 text-2xl sm:text-3xl font-black ${
              summary.overdue_amount > 0 ? "text-rose-600" : "text-slate-900"
            }`}
          >
            ₹{summary.overdue_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
          </div>
          <p className="mt-2 text-xs text-slate-400">
            {summary.installments_overdue_count} overdue installment(s)
          </p>
        </div>
      </div>

      {/* 3. Main Content: Installments Schedule vs Receipts Ledger */}
      {activeTab === "INSTALLMENTS" ? (
        <div className="bg-white rounded-3xl border border-slate-200/90 shadow-2xs overflow-hidden">
          <div className="p-6 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-lg font-black text-slate-900 tracking-tight">
                Fee Installment Schedule
              </h2>
              <p className="text-xs text-slate-500">
                Official scheduled installments with verified UPI &amp; card payment clearance
              </p>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-black uppercase tracking-wider text-slate-500">
                  <th className="py-3.5 px-6">Installment</th>
                  <th className="py-3.5 px-4 text-center">Due Date</th>
                  <th className="py-3.5 px-4 text-right">Amount Due</th>
                  <th className="py-3.5 px-4 text-right">Amount Paid</th>
                  <th className="py-3.5 px-4 text-right">Balance</th>
                  <th className="py-3.5 px-4 text-center">Status</th>
                  <th className="py-3.5 px-6 text-center">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {data.installments.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-16 text-center font-semibold text-slate-400">
                      No fees have been recorded for you yet.
                    </td>
                  </tr>
                )}
                {data.installments.map((inst, idx) => {
                  return (
                    <tr key={idx} className="hover:bg-slate-50/50 transition-colors">
                      <td className="py-4 px-6">
                        <div className="font-bold text-slate-900">{inst.installment_name}</div>
                        <div className="text-[11px] text-slate-400">
                          {inst.fee_head_name || "Institutional Fee"}
                        </div>
                      </td>

                      {/* Due Date */}
                      <td className="py-4 px-4 text-center font-semibold text-slate-700">
                        {inst.due_date}
                      </td>

                      {/* Amount Due */}
                      <td className="py-4 px-4 text-right font-bold text-slate-800">
                        ₹{inst.amount_due.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                      </td>

                      {/* Amount Paid */}
                      <td className="py-4 px-4 text-right font-bold text-emerald-600">
                        ₹{inst.amount_paid.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                      </td>

                      {/* Balance */}
                      <td className="py-4 px-4 text-right font-black text-slate-900">
                        ₹{inst.balance_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                      </td>

                      {/* Status */}
                      <td className="py-4 px-4 text-center">
                        <span
                          className={`inline-block px-2.5 py-0.5 rounded-full text-[10px] font-black ${
                            inst.status === "PAID"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                              : inst.status === "PARTIAL"
                              ? "bg-blue-50 text-blue-700 border border-blue-100"
                              : inst.status === "OVERDUE"
                              ? "bg-rose-50 text-rose-700 border border-rose-100"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {inst.status}
                        </span>
                      </td>

                      {/* Action */}
                      <td className="py-4 px-6 text-center">
                        <div className="flex items-center justify-center gap-2">
                          {inst.balance_amount > 0 ? (
                            <button
                              onClick={() => handleOpenPayModal(inst)}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold shadow-xs hover:shadow-md transition active:scale-95 cursor-pointer"
                            >
                              <CreditCard className="w-3.5 h-3.5" />
                              <span>Payment Options</span>
                            </button>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-emerald-600 font-bold text-xs">
                              <CheckCircle2 className="w-4 h-4" /> Settled
                            </span>
                          )}

                          {validReceipt && inst.amount_paid > 0 && (
                            <button
                              onClick={() => handleOpenReceipt(validReceipt.receipt_id)}
                              className="p-1.5 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition"
                              title="View Payment Receipt"
                            >
                              <Receipt className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* Receipts Ledger Tab */
        <div className="bg-white rounded-3xl border border-slate-200/90 shadow-2xs overflow-hidden">
          <div className="p-6 border-b border-slate-100">
            <h2 className="text-lg font-black text-slate-900 tracking-tight">
              Payment Receipts History
            </h2>
            <p className="text-xs text-slate-500">
              Official digital receipts recorded across Online Portal and Admin Counter POS
            </p>
          </div>

          {data.receipts.length === 0 ? (
            <div className="py-16 text-center text-slate-400 space-y-2">
              <Receipt className="w-8 h-8 text-slate-300 mx-auto" />
              <p className="text-xs font-semibold">No payment receipts issued yet.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-black uppercase tracking-wider text-slate-500">
                    <th className="py-3.5 px-6">Receipt Number</th>
                    <th className="py-3.5 px-4">Paid Date</th>
                    <th className="py-3.5 px-4">Payment Mode</th>
                    <th className="py-3.5 px-4">Transaction Ref</th>
                    <th className="py-3.5 px-4 text-right">Amount Paid</th>
                    <th className="py-3.5 px-6 text-center">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {data.receipts.map((r) => (
                    <tr key={r.receipt_id} className="hover:bg-slate-50/50 transition-colors">
                      <td className="py-4 px-6 font-mono font-bold text-blue-700">
                        {r.receipt_number}
                        {r.reversal && (
                          <span className="ml-2 font-sans text-[10px] font-bold text-amber-700">
                            {r.reversal.kind === "REFUND" ? "Refunded" : "Reversed"}
                          </span>
                        )}
                      </td>
                      <td className="py-4 px-4 font-semibold text-slate-700">
                        {new Date(r.paid_at).toLocaleDateString("en-IN", {
                          day: "2-digit",
                          month: "short",
                          year: "numeric",
                        })}
                      </td>
                      <td className="py-4 px-4">
                        <span className="inline-block px-2.5 py-0.5 rounded-lg bg-slate-100 text-slate-700 font-bold text-[10px]">
                          {r.payment_mode}
                        </span>
                      </td>
                      <td className="py-4 px-4 font-mono text-[11px] text-slate-500">
                        {r.transaction_reference || "—"}
                      </td>
                      <td className="py-4 px-4 text-right font-black text-slate-900">
                        ₹{r.amount_paid.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                      </td>
                      <td className="py-4 px-6 text-center">
                        <button
                          onClick={() => handleOpenReceipt(r.receipt_id)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 rounded-xl text-xs font-bold transition cursor-pointer"
                        >
                          <Printer className="w-3.5 h-3.5" /> View Receipt
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* 4. Student Online Fee Payment Modal */}
      {isPayModalOpen && selectedInstallment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white rounded-3xl w-full max-w-lg p-6 sm:p-8 shadow-2xl relative border border-slate-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <div className="p-2 bg-blue-50 text-blue-600 rounded-xl">
                  <CreditCard className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-slate-900 text-sm">Online Fee Settlement</h3>
                  <p className="text-xs text-slate-500">{selectedInstallment.installment_name}</p>
                </div>
              </div>
              <button
                onClick={() => setIsPayModalOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="py-6 space-y-5">
              {paymentError && (
                <div className="p-3 bg-red-50 border border-red-200 text-red-700 text-xs rounded-xl flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{paymentError}</span>
                </div>
              )}

              {/* Outstanding Balance Banner */}
              <div className="p-4 bg-slate-50 rounded-2xl border border-slate-200 flex items-center justify-between text-xs">
                <span className="font-bold text-slate-600">Outstanding Balance:</span>
                <span className="text-base font-black text-slate-900">
                  ₹{selectedInstallment.balance_amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                </span>
              </div>

              {/* Amount Input */}
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-700">Amount to Settle (₹)</label>
                <input
                  type="number"
                  min={1}
                  max={selectedInstallment.balance_amount}
                  value={payAmount}
                  onChange={(e) => setPayAmount(Number(e.target.value))}
                  className="w-full px-4 py-3 bg-slate-50 border border-slate-200 rounded-xl font-black text-slate-900 text-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <p className="text-[11px] text-slate-400">
                  You can make a full or partial installment payment.
                </p>
              </div>

              {/* Payment Mode Selector */}
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-700">Payment Channel</label>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { id: "ONLINE_UPI", label: "Instant UPI" },
                    { id: "ONLINE_CARD", label: "Credit/Debit Card" },
                    { id: "NET_BANKING", label: "Net Banking" },
                  ].map((mode) => (
                    <button
                      key={mode.id}
                      type="button"
                      onClick={() => setPayMode(mode.id)}
                      className={`py-2.5 px-3 rounded-xl text-xs font-bold border transition cursor-pointer text-center ${
                        payMode === mode.id
                          ? "bg-blue-50 border-blue-600 text-blue-700 shadow-xs"
                          : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                      }`}
                    >
                      {mode.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="p-3 bg-amber-50/70 border border-amber-200/80 rounded-xl text-[11px] text-amber-800 flex items-start gap-2">
                <Lock className="w-4 h-4 shrink-0 text-amber-600 mt-0.5" />
                <span>
                  Online checkout is unavailable. Contact the school fee office to make a payment.
                </span>
              </div>
            </div>

            <div className="pt-2 flex items-center justify-end gap-3 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setIsPayModalOpen(false)}
                className="px-4 py-2.5 text-xs font-bold text-slate-600 hover:bg-slate-100 rounded-xl transition cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={showPaymentAvailability}
                className="inline-flex items-center gap-2 px-5 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-bold rounded-xl shadow-xs transition active:scale-95 cursor-pointer"
              >
                Payment Help
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 5. Printable Official Digital Fee Receipt Modal */}
      {isReceiptModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs overflow-y-auto">
          <div className="bg-white rounded-3xl w-full max-w-2xl p-6 sm:p-10 shadow-2xl relative my-8 border border-slate-200 print:border-none print:shadow-none print:p-0">
            {/* Modal Actions */}
            <div className="flex items-center justify-between pb-4 border-b border-slate-100 print:hidden">
              <div className="flex items-center gap-2">
                <Receipt className="w-5 h-5 text-blue-600" />
                <span className="font-bold text-slate-800 text-sm">Official Fee Receipt</span>
              </div>
              <div className="flex items-center gap-3">
                <button
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold shadow-xs transition cursor-pointer"
                >
                  <Printer className="w-4 h-4" /> Print / Save PDF
                </button>
                <button
                  onClick={() => setIsReceiptModalOpen(false)}
                  className="p-2 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition cursor-pointer"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {receiptLoading || !receiptDetail ? (
              <div className="py-20 text-center space-y-3">
                <RefreshCw className="w-8 h-8 text-blue-600 animate-spin mx-auto" />
                <p className="text-xs text-slate-500 font-semibold">
                  Compiling verifiable digital receipt...
                </p>
              </div>
            ) : (
              <div className="pt-6 space-y-6 print:pt-0">
                {/* Institutional Header */}
                <div className="text-center pb-6 border-b-2 border-slate-900 space-y-1">
                  <h2 className="text-xl font-black text-slate-900 uppercase tracking-wide">
                    {receiptDetail.school_profile?.name || receiptDetail.school.name}
                  </h2>
                  <p className="text-xs text-slate-600 font-medium">
                    {[
                      receiptDetail.school_profile?.address_line,
                      receiptDetail.school_profile?.city,
                      receiptDetail.school_profile?.state,
                    ]
                      .filter(Boolean)
                      .join(", ") || receiptDetail.school.address}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Affiliation No:{" "}
                    {receiptDetail.school_profile?.affiliation_number ||
                      receiptDetail.school.affiliation_number}{" "}
                    • School Code:{" "}
                    {receiptDetail.school_profile?.school_code || receiptDetail.school.school_code}{" "}
                    • Phone:{" "}
                    {receiptDetail.school_profile?.contact_phone || receiptDetail.school.contact_phone}
                  </p>
                  {receiptDetail.school_profile?.section_80c_registration_no && (
                    <p className="text-[11px] font-semibold text-emerald-700">
                      Section 80C Reg: {receiptDetail.school_profile.section_80c_registration_no}
                    </p>
                  )}
                  <div className="pt-2">
                    <span className="inline-block px-3 py-1 bg-slate-900 text-white rounded-md text-[11px] font-bold uppercase tracking-wider">
                      Official Payment Receipt
                    </span>
                  </div>
                </div>

                {receiptDetail.receipt.reversal && (
                  <p className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-xs font-bold text-amber-900">
                    This payment was {receiptDetail.receipt.reversal.kind === "REFUND" ? "refunded" : "reversed"} on{" "}
                    {receiptDetail.receipt.reversal.reversed_at.slice(0, 10)}. This receipt is no longer valid.
                  </p>
                )}

                {/* Receipt Metadata Grid */}
                <div className="grid grid-cols-2 gap-4 bg-slate-50 p-4 rounded-2xl border border-slate-200 text-xs">
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Receipt Number
                    </span>
                    <span className="font-mono font-bold text-blue-700">
                      {receiptDetail.receipt.receipt_number}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Payment Date
                    </span>
                    <span className="font-bold text-slate-900">
                      {new Date(receiptDetail.receipt.paid_at).toLocaleString("en-IN", {
                        day: "2-digit",
                        month: "short",
                        year: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Student Name
                    </span>
                    <span className="font-bold text-slate-900">
                      {receiptDetail.student.full_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Admission Number
                    </span>
                    <span className="font-bold text-slate-900">
                      {receiptDetail.student.admission_number}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Class &amp; Section
                    </span>
                    <span className="font-bold text-slate-900">
                      Class {receiptDetail.student.class_name} - {receiptDetail.student.section_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Academic Year
                    </span>
                    <span className="font-bold text-slate-900">
                      {receiptDetail.student.academic_year}
                    </span>
                  </div>
                </div>

                {/* Amount Ledger Breakdown */}
                <div className="border border-slate-300 rounded-xl overflow-hidden">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-100 border-b border-slate-300 text-[11px] font-black uppercase text-slate-700">
                        <th className="py-2.5 px-4">Description</th>
                        <th className="py-2.5 px-4 text-center">Payment Mode</th>
                        <th className="py-2.5 px-4 text-right">Amount (₹)</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td className="py-3 px-4 font-bold text-slate-900">
                          Academic Session Fee Installment
                          {receiptDetail.receipt.notes && (
                            <span className="block text-[11px] font-normal text-slate-500">
                              {receiptDetail.receipt.notes}
                            </span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-center font-bold text-slate-700">
                          {receiptDetail.receipt.payment_mode}
                        </td>
                        <td className="py-3 px-4 text-right font-black text-slate-900 text-sm">
                          ₹
                          {receiptDetail.receipt.amount_paid.toLocaleString("en-IN", {
                            minimumFractionDigits: 2,
                          })}
                        </td>
                      </tr>
                    </tbody>
                    <tfoot>
                      <tr className="bg-slate-100 border-t-2 border-slate-300 font-black text-xs text-slate-900">
                        <td colSpan={2} className="py-3 px-4 uppercase text-right">
                          Total Received
                        </td>
                        <td className="py-3 px-4 text-right text-emerald-700 text-base">
                          ₹
                          {(receiptDetail.receipt.reversal ? 0 : receiptDetail.receipt.amount_paid).toLocaleString("en-IN", {
                            minimumFractionDigits: 2,
                          })}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>

                {/* Cryptographic Verification Hash & Signatures */}
                <div className="pt-4 space-y-4">
                  <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-[10px] font-mono text-slate-500 flex items-center justify-between">
                    <span>SECURITY-HASH: {receiptDetail.receipt.verification_hash}</span>
                    <span className="text-emerald-700 font-bold uppercase">DIGITALLY VERIFIED</span>
                  </div>

                  <div className="grid grid-cols-2 gap-8 pt-8 text-center text-xs">
                    <div className="border-t border-slate-400 pt-2">
                      <p className="font-bold text-slate-800">Accounts &amp; Cashier Office</p>
                      <p className="text-[10px] text-slate-500">Digital Authentication</p>
                    </div>
                    <div className="border-t border-slate-400 pt-2">
                      <p className="font-bold text-slate-800">Bursar / Principal</p>
                      <p className="text-[10px] text-slate-500">Institutional Seal</p>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
