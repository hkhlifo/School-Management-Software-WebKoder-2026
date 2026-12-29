"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Calendar,
  DollarSign,
  Search,
  Filter,
  CheckCircle2,
  AlertCircle,
  X,
  Send,
  MessageSquare,
  Receipt,
  CreditCard,
  Plus,
  RefreshCw,
  Users,
  Phone,
  Clock,
  Sparkles,
  Building2,
  ChevronRight,
  ChevronDown,
  ShieldCheck,
} from "lucide-react";
import { DueDatePanel, LedgerFeeForm, ReversePayment } from "@/components/fees/LedgerCorrections";
import { parseApiResponse } from "@/lib/api";

export interface FeePayment {
  id: string;
  ledger_id: string;
  student_id: string;
  receipt_number: string;
  amount: number | string;
  payment_mode: string;
  transaction_ref?: string;
  paid_at: string;
  notes?: string;
  reversal_kind?: "REFUND" | "REVERSAL" | null;
}

export interface FeeLedger {
  id: string;
  tenant_id: string;
  student_id: string;
  student_name: string;
  admission_number: string;
  class_name: string;
  parent_name: string;
  parent_phone: string;
  academic_year_id: string;
  academic_year_name: string;
  fee_structure_id?: string;
  fee_structure_name?: string;
  total_amount: number | string;
  paid_amount: number | string;
  balance_amount: number | string;
  status: "UNPAID" | "PARTIALLY_PAID" | "PAID";
  due_date: string;
  due_date_confirmed: boolean;
  last_payment_date?: string;
  created_at: string;
  updated_at: string;
  payments: FeePayment[];
}

export interface ReminderLog {
  id: string;
  ledger_id: string;
  student_id: string;
  student_name?: string;
  recipient_phone: string;
  recipient_name: string;
  notified_balance: number | string;
  channel: string;
  message_body: string;
  delivery_status: string;
  sent_at: string;
}

export interface SchoolClass {
  id: string;
  name: string;
}

export interface StudentOption {
  id: string;
  full_name: string;
  admission_number: string;
}

export default function FeeSchedulesPage() {
  const [ledgers, setLedgers] = useState<FeeLedger[]>([]);
  const [classes, setClasses] = useState<SchoolClass[]>([]);
  const [students, setStudents] = useState<StudentOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [selectedClass, setSelectedClass] = useState("");
  const [statusFilter, setStatusFilter] = useState<"ALL" | "UNPAID" | "PARTIALLY_PAID" | "PAID">("ALL");
  const [onlyDefaulters, setOnlyDefaulters] = useState(false);

  // Step 3: Expandable Row Payment Entry & Balance Tracking
  const [expandedLedgerId, setExpandedLedgerId] = useState<string | null>(null);
  const [inlineAmount, setInlineAmount] = useState<string>("");
  const [inlineMode, setInlineMode] = useState<string>("UPI");
  const [inlineRef, setInlineRef] = useState<string>("");
  const [inlineNotes, setInlineNotes] = useState<string>("");
  const [inlineSubmitting, setInlineSubmitting] = useState<boolean>(false);

  // Step 4: One-Click Single Student SMS Reminder
  const [sendingReminderLedgerId, setSendingReminderLedgerId] = useState<string | null>(null);

  // Modals & Drawers
  const [selectedLedgerForPayment, setSelectedLedgerForPayment] = useState<FeeLedger | null>(null);
  const [paymentAmount, setPaymentAmount] = useState<string>("");
  const [paymentMode, setPaymentMode] = useState<string>("UPI");
  const [transactionRef, setTransactionRef] = useState<string>("");
  const [paymentNotes, setPaymentNotes] = useState<string>("");
  const [paymentSubmitting, setPaymentSubmitting] = useState(false);
  const [paymentSuccessReceipt, setPaymentSuccessReceipt] = useState<string | null>(null);

  // CRON & Reminder Drawer
  const [isReminderLogsOpen, setIsReminderLogsOpen] = useState(false);
  const [reminderLogs, setReminderLogs] = useState<ReminderLog[]>([]);
  const [cronRunning, setCronRunning] = useState(false);
  const [cronSuccessModal, setCronSuccessModal] = useState<{
    dispatched: number;
    skipped: number;
    reminders: ReminderLog[];
  } | null>(null);

  // Fetch Master Data
  useEffect(() => {
    async function loadMasters() {
      try {
        const [clsRes, stuRes] = await Promise.all([
          fetch("/api/v1/academic-structure/classes"),
          fetch("/api/v1/students"),
        ]);
        const clsJson = await parseApiResponse(clsRes);
        const stuJson = await parseApiResponse(stuRes);
        setClasses(clsJson.data || clsJson.items || []);
        setStudents(stuJson.data || stuJson.items || []);
      } catch (err: any) {
        console.error("Failed to load classes or students", err);
      }
    }
    loadMasters();
  }, []);

  // Fetch Fee Ledgers
  const fetchLedgers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let url = "/api/v1/fee-ledgers?";
      if (search) url += `search=${encodeURIComponent(search)}&`;
      if (selectedClass) url += `class_id=${encodeURIComponent(selectedClass)}&`;
      if (statusFilter !== "ALL") url += `status=${encodeURIComponent(statusFilter)}&`;
      if (onlyDefaulters) url += `only_defaulters=true&`;

      const res = await fetch(url);
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to load fee ledgers");
      }
      setLedgers(Array.isArray(data) ? data : data.items || []);
    } catch (err: any) {
      setError(err.message || "Failed to load fee ledgers");
    } finally {
      setLoading(false);
    }
  }, [search, selectedClass, statusFilter, onlyDefaulters]);

  useEffect(() => {
    fetchLedgers();
  }, [fetchLedgers]);

  // Load SMS Logs
  const fetchReminderLogs = async () => {
    try {
      const res = await fetch("/api/v1/fee-reminders/logs?limit=50");
      const data = await parseApiResponse(res);
      if (res.ok) {
        setReminderLogs(Array.isArray(data) ? data : []);
      }
    } catch (err) {
      console.error("Failed to fetch reminder logs", err);
    }
  };

  // Trigger Monthly Reminder CRON
  const handleTriggerCron = async () => {
    setCronRunning(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/fee-reminders/run-cron", { method: "POST" });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to trigger reminder cron");
      }
      setCronSuccessModal({
        dispatched: data.messages_dispatched,
        skipped: Math.max(0, data.total_defaulters_found - data.messages_dispatched),
        reminders: data.reminders || [],
      });
      fetchReminderLogs();
    } catch (err: any) {
      setError(err.message || "Failed to execute cron job");
    } finally {
      setCronRunning(false);
    }
  };

  // Step 3: Toggle Expandable Row & Inline Payment
  const toggleExpand = (ledger: FeeLedger) => {
    if (expandedLedgerId === ledger.id) {
      setExpandedLedgerId(null);
    } else {
      setExpandedLedgerId(ledger.id);
      setInlineAmount("");
      setInlineMode("UPI");
      setInlineRef("");
      setInlineNotes("");
    }
  };

  const handleRecordInlinePayment = async (ledger: FeeLedger) => {
    const amt = parseFloat(inlineAmount);
    if (!amt || amt <= 0) {
      setError("Please enter a valid payment amount");
      return;
    }
    if (amt > Number(ledger.balance_amount)) {
      setError(`Payment cannot exceed outstanding balance of ₹${Number(ledger.balance_amount).toLocaleString("en-IN")}`);
      return;
    }

    setInlineSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/fee-ledgers/${ledger.id}/payments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          amount: amt,
          payment_mode: inlineMode,
          transaction_ref: inlineRef.trim() || undefined,
          notes: inlineNotes.trim() || undefined,
        }),
      });

      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to record payment");
      }

      setSuccessMsg(
        `Payment of ₹${amt.toLocaleString("en-IN")} recorded! Receipt: ${data.receipt_number}. Remaining Balance: ₹${Number(data.ledger.balance_amount).toLocaleString("en-IN")}`
      );
      setTimeout(() => setSuccessMsg(null), 5000);
      setInlineAmount("");
      setInlineRef("");
      setInlineNotes("");
      await fetchLedgers();
    } catch (err: any) {
      setError(err.message || "Payment submission failed");
    } finally {
      setInlineSubmitting(false);
    }
  };

  // Step 4: One-Click Single Student SMS Reminder Handler
  const handleSendSingleReminder = async (e: React.MouseEvent, ledger: FeeLedger) => {
    e.stopPropagation();
    if (Number(ledger.balance_amount) <= 0) {
      setError("Student has zero outstanding dues.");
      return;
    }

    setSendingReminderLedgerId(ledger.id);
    setError(null);
    try {
      const res = await fetch(`/api/v1/fee-ledgers/${ledger.id}/send-reminder`, {
        method: "POST",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Could not record the fee reminder.");
      }

      setSuccessMsg(
        data.already_reminded
          ? "A reminder was already recorded for this ledger today."
          : "Simulated SMS reminder recorded."
      );
      setTimeout(() => setSuccessMsg(null), 5000);
      fetchReminderLogs();
    } catch (err: any) {
      setError(err.message || "Could not record the fee reminder.");
    } finally {
      setSendingReminderLedgerId(null);
    }
  };

  // Submit Partial Payment
  const handleRecordPayment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedLedgerForPayment) return;

    const amt = parseFloat(paymentAmount);
    if (!amt || amt <= 0) {
      setError("Please enter a valid payment amount");
      return;
    }

    setPaymentSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/fee-ledgers/${selectedLedgerForPayment.id}/payments`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          amount: amt,
          payment_mode: paymentMode,
          transaction_ref: transactionRef.trim() || undefined,
          notes: paymentNotes.trim() || undefined,
        }),
      });

      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to record payment");
      }

      setPaymentSuccessReceipt(data.receipt_number);
      setSuccessMsg(
        `Payment of ₹${amt.toLocaleString("en-IN")} received! Receipt: ${data.receipt_number}. Remaining: ₹${Number(data.ledger.balance_amount).toLocaleString("en-IN")}`
      );
      setTimeout(() => setSuccessMsg(null), 5000);

      // Refresh ledgers
      fetchLedgers();
      // Keep modal open momentarily with receipt confirmation or close
      setTimeout(() => {
        setSelectedLedgerForPayment(null);
        setPaymentSuccessReceipt(null);
        setPaymentAmount("");
        setTransactionRef("");
        setPaymentNotes("");
      }, 1500);
    } catch (err: any) {
      setError(err.message || "Payment submission failed");
    } finally {
      setPaymentSubmitting(false);
    }
  };

  const reportChange = {
    onDone: (text: string) => {
      setError(null);
      setSuccessMsg(text);
      void fetchLedgers();
    },
    onError: (text: string) => setError(text),
  };
  const ledgerYears = [...new Map(ledgers.map((l) => [l.academic_year_id, l.academic_year_name]))].map(([id, name]) => ({ id, name }));

  // Computed Totals
  const totalInvoiced = ledgers.reduce((acc, l) => acc + Number(l.total_amount || 0), 0);
  const totalCollected = ledgers.reduce((acc, l) => acc + Number(l.paid_amount || 0), 0);
  const totalOutstanding = ledgers.reduce((acc, l) => acc + Number(l.balance_amount || 0), 0);
  const collectionRate = totalInvoiced > 0 ? ((totalCollected / totalInvoiced) * 100).toFixed(1) : "0.0";

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header & Nav */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link
            href="/fees"
            className="p-2 text-slate-500 hover:text-slate-800 hover:bg-white rounded-lg border border-transparent hover:border-slate-200 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                Component 3
              </span>
              <span className="text-slate-300">•</span>
              <span className="text-xs font-medium text-slate-400">Installments & Reminders</span>
            </div>
            <h1 className="text-xl md:text-2xl font-bold text-slate-900 tracking-tight">
              Fee Ledgers & Automated SMS Reminders
            </h1>
          </div>
        </div>

        {/* Global Action Buttons */}
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => {
              fetchReminderLogs();
              setIsReminderLogsOpen(true);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 bg-white text-slate-700 text-xs font-semibold rounded-lg border border-slate-200 hover:bg-slate-50 transition-colors shadow-2xs"
          >
            <MessageSquare className="w-3.5 h-3.5 text-indigo-600" />
            SMS Dispatch Logs
          </button>

          <button
            onClick={handleTriggerCron}
            disabled={cronRunning}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 bg-indigo-600 text-white text-xs font-semibold rounded-lg hover:bg-indigo-700 transition-colors shadow-2xs disabled:opacity-50"
            title="Run an SMS reminder simulation for overdue fee ledgers"
          >
            <Send className={`w-3.5 h-3.5 ${cronRunning ? "animate-pulse" : ""}`} />
            {cronRunning ? "Checking overdue fees…" : "Simulate Overdue Reminders"}
          </button>

          <div className="inline-flex items-center gap-1.5 px-3.5 py-2 bg-emerald-50 text-emerald-800 border border-emerald-200/80 rounded-lg text-xs font-semibold">
            <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
            <span>Class Auto-Sync Active</span>
          </div>
        </div>
      </div>

      {/* Global Alerts */}
      {error && (
        <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-700 text-xs font-medium flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="p-1 hover:bg-rose-100 rounded">
            <X className="w-3 h-3" />
          </button>
        </div>
      )}

      {successMsg && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs font-medium flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
            <span>{successMsg}</span>
          </div>
          <button onClick={() => setSuccessMsg(null)} className="p-1 hover:bg-emerald-100 rounded">
            <X className="w-3 h-3" />
          </button>
        </div>
      )}

      {/* Stat Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Total Invoiced Commitment</span>
          <div className="text-xl font-bold text-slate-900 mt-1">
            ₹{totalInvoiced.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Total Realized Collection</span>
          <div className="text-xl font-bold text-emerald-600 mt-1">
            ₹{totalCollected.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Outstanding Dues (Balance)</span>
          <div className="text-xl font-bold text-rose-600 mt-1">
            ₹{totalOutstanding.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Collection Recovery Rate</span>
          <div className="text-xl font-bold text-indigo-600 mt-1">{collectionRate}%</div>
        </div>
      </div>

      <DueDatePanel
        years={ledgerYears}
        classes={classes}
        unconfirmed={ledgers.filter((l) => !l.due_date_confirmed && Number(l.balance_amount) > 0).length}
        {...reportChange}
      />

      {/* Filters Bar */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-2xs space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          {/* Search */}
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Search student or admission no..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
            />
          </div>

          {/* Class Filter */}
          <div>
            <select
              value={selectedClass}
              onChange={(e) => setSelectedClass(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg text-slate-700"
            >
              <option value="">All Classes</option>
              {classes.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>

          {/* Status Filter */}
          <div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as any)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg text-slate-700"
            >
              <option value="ALL">All Payment Statuses</option>
              <option value="UNPAID">Unpaid (Zero Collections)</option>
              <option value="PARTIALLY_PAID">Partially Paid</option>
              <option value="PAID">Fully Settled (Paid)</option>
            </select>
          </div>

          {/* Only Defaulters Toggle */}
          <div className="flex items-center justify-between px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs">
            <span className="text-slate-600 font-medium">Defaulters Only (Balance &gt; 0)</span>
            <input
              type="checkbox"
              checked={onlyDefaulters}
              onChange={(e) => setOnlyDefaulters(e.target.checked)}
              className="w-4 h-4 text-rose-600 rounded border-slate-300 focus:ring-rose-500 cursor-pointer"
            />
          </div>
        </div>
      </div>

      {/* Main Ledger Table */}
      <div className="bg-white rounded-xl border border-slate-200/80 shadow-2xs overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-slate-400">
            <RefreshCw className="w-6 h-6 animate-spin mx-auto mb-2 text-indigo-500" />
            <p className="text-xs">Loading student fee ledger accounts...</p>
          </div>
        ) : ledgers.length === 0 ? (
          <div className="p-12 text-center text-slate-400 space-y-2">
            <DollarSign className="w-8 h-8 mx-auto text-slate-300" />
            <p className="text-sm font-semibold text-slate-600">No student fee ledgers found</p>
            <p className="text-xs text-slate-400">
              Create student fee ledgers or click &quot;New Ledger Entry&quot; to initialize a ₹50,000 commitment.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50/70 border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                  <th className="py-3 px-3 w-8"></th>
                  <th className="py-3 px-4">Student & Admission</th>
                  <th className="py-3 px-4">Class</th>
                  <th className="py-3 px-4">Parent / Contact Phone</th>
                  <th className="py-3 px-4">Total Fee</th>
                  <th className="py-3 px-4">Paid Amount</th>
                  <th className="py-3 px-4">Remaining Balance</th>
                  <th className="py-3 px-4 text-center">Status</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {ledgers.map((l) => {
                  const isExpanded = expandedLedgerId === l.id;
                  const entered = parseFloat(inlineAmount) || 0;
                  const currentBal = Number(l.balance_amount);
                  const remainingDues = Math.max(0, currentBal - (isExpanded ? entered : 0));
                  const isFullyPaid = isExpanded && entered > 0 && remainingDues === 0;
                  const isPartiallyPaid = isExpanded && entered > 0 && remainingDues > 0;
                  const projectedStatus = isFullyPaid
                    ? "Fully Paid"
                    : isPartiallyPaid
                    ? "Partially Paid"
                    : l.status === "PAID"
                    ? "Fully Paid"
                    : l.status === "PARTIALLY_PAID"
                    ? "Partially Paid"
                    : "Unpaid";

                  return (
                    <React.Fragment key={l.id}>
                      <tr
                        onClick={() => toggleExpand(l)}
                        className={`cursor-pointer transition-colors ${
                          isExpanded ? "bg-indigo-50/40" : "hover:bg-slate-50/60"
                        }`}
                      >
                        {/* Expand Toggle */}
                        <td className="py-3 px-3 text-center">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleExpand(l);
                            }}
                            className={`p-1 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-transform ${
                              isExpanded ? "rotate-180 text-indigo-600 bg-indigo-50" : ""
                            }`}
                            title={isExpanded ? "Collapse payment entry" : "Expand to log payment"}
                          >
                            <ChevronDown className="w-4 h-4" />
                          </button>
                        </td>

                        {/* Student Name */}
                        <td className="py-3 px-4">
                          <div className="font-semibold text-slate-900">{l.student_name}</div>
                          <div className="font-mono text-[11px] text-indigo-600 font-medium">
                            {l.admission_number}
                          </div>
                        </td>

                        {/* Class */}
                        <td className="py-3 px-4">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 text-slate-700">
                            <Building2 className="w-3 h-3 text-slate-500" />
                            {l.class_name}
                          </span>
                        </td>

                        {/* Parent Phone */}
                        <td className="py-3 px-4">
                          <div className="text-slate-800 font-medium">{l.parent_name}</div>
                          <div className="text-slate-400 font-mono text-[11px] flex items-center gap-1">
                            <Phone className="w-3 h-3 text-slate-400" />
                            {l.parent_phone}
                          </div>
                        </td>

                        {/* Total Fee */}
                        <td className="py-3 px-4 font-bold text-slate-900">
                          ₹{Number(l.total_amount).toLocaleString("en-IN")}
                        </td>

                        {/* Paid Amount */}
                        <td className="py-3 px-4 font-bold text-emerald-600">
                          ₹{Number(l.paid_amount).toLocaleString("en-IN")}
                          {l.payments.length > 0 && (
                            <div className="text-[10px] text-slate-400 font-normal">
                              {l.payments.length} receipt(s)
                            </div>
                          )}
                        </td>

                        {/* Remaining Balance */}
                        <td className="py-3 px-4">
                          <div
                            className={`font-extrabold ${
                              Number(l.balance_amount) > 0 ? "text-rose-600" : "text-emerald-700"
                            }`}
                          >
                            ₹{Number(l.balance_amount).toLocaleString("en-IN")}
                          </div>
                          <div className="text-[10px] text-slate-400">
                            Due: {l.due_date}
                            {!l.due_date_confirmed && <span className="font-semibold text-amber-700"> (not confirmed)</span>}
                          </div>
                        </td>

                        {/* Status */}
                        <td className="py-3 px-4 text-center">
                          {l.status === "PAID" && (
                            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                              <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                              Fully Paid
                            </span>
                          )}
                          {l.status === "PARTIALLY_PAID" && (
                            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                              <Clock className="w-3 h-3 text-amber-500" />
                              Partial
                            </span>
                          )}
                          {l.status === "UNPAID" && (
                            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-rose-50 text-rose-700 border border-rose-200">
                              <AlertCircle className="w-3 h-3 text-rose-500" />
                              Unpaid
                            </span>
                          )}
                        </td>

                        {/* Actions */}
                        <td className="py-3 px-4 text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            {Number(l.balance_amount) > 0 ? (
                              <button
                                type="button"
                                disabled={sendingReminderLedgerId === l.id}
                                onClick={(e) => handleSendSingleReminder(e, l)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 hover:bg-indigo-100 transition-colors disabled:opacity-50"
                                title={`Simulate an SMS reminder for ₹${Number(l.balance_amount).toLocaleString("en-IN")} outstanding`}
                              >
                                <Send className={`w-3.5 h-3.5 ${sendingReminderLedgerId === l.id ? "animate-pulse" : ""}`} />
                                <span>{sendingReminderLedgerId === l.id ? "Sending..." : "Send Reminder"}</span>
                              </button>
                            ) : null}

                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                toggleExpand(l);
                              }}
                              className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                                isExpanded
                                  ? "bg-indigo-600 text-white"
                                  : Number(l.balance_amount) > 0
                                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100"
                                  : "bg-slate-100 text-slate-700 border border-slate-200 hover:bg-slate-200"
                              }`}
                            >
                              <CreditCard className="w-3.5 h-3.5" />
                              <span>{isExpanded ? "Close" : "Record Payment"}</span>
                            </button>
                          </div>
                        </td>
                      </tr>

                      {/* Step 3: Expandable Payment Entry & Balance Tracking Panel */}
                      {isExpanded && (
                        <tr className="bg-slate-50/90 border-b border-slate-200">
                          <td colSpan={9} className="p-4 md:p-6">
                            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-5">
                              <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-3 border-b border-slate-100">
                                <div>
                                  <div className="flex items-center gap-2">
                                    <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                                      Step 3 • Expandable Payment Entry
                                    </span>
                                    <span className="text-slate-300">•</span>
                                    <span className="text-xs font-medium text-slate-500">
                                      {l.student_name} ({l.admission_number})
                                    </span>
                                  </div>
                                  <h4 className="text-sm font-bold text-slate-900 mt-0.5">
                                    Log Payment & Instant Balance Tracking
                                  </h4>
                                </div>

                                {/* Dynamic Live Status Badge */}
                                <div className="flex items-center gap-2">
                                  <span className="text-xs text-slate-400 font-medium">Status:</span>
                                  <span
                                    className={`inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-bold transition-all ${
                                      projectedStatus === "Fully Paid"
                                        ? "bg-emerald-50 text-emerald-700 border border-emerald-300 ring-2 ring-emerald-100"
                                        : projectedStatus === "Partially Paid"
                                        ? "bg-amber-50 text-amber-700 border border-amber-300 ring-2 ring-amber-100"
                                        : "bg-rose-50 text-rose-700 border border-rose-300 ring-2 ring-rose-100"
                                    }`}
                                  >
                                    {projectedStatus === "Fully Paid" ? (
                                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                                    ) : (
                                      <Clock className="w-3.5 h-3.5 text-amber-500" />
                                    )}
                                    {projectedStatus}
                                  </span>
                                </div>
                              </div>

                              <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
                                {/* Payment Entry Form */}
                                <div className="lg:col-span-7 space-y-4">
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    <div>
                                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                                        Payment Amount (₹) <span className="text-rose-500">*</span>
                                      </label>
                                      <div className="relative">
                                        <span className="absolute left-3 top-2.5 text-slate-400 font-semibold text-xs">
                                          ₹
                                        </span>
                                        <input
                                          type="number"
                                          step="0.01"
                                          min="1"
                                          max={currentBal}
                                          placeholder={`e.g. 30000 (Max: ₹${currentBal})`}
                                          value={inlineAmount}
                                          onChange={(e) => setInlineAmount(e.target.value)}
                                          className="w-full pl-7 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 font-bold text-slate-900"
                                        />
                                      </div>
                                    </div>

                                    <div>
                                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                                        Payment Mode <span className="text-rose-500">*</span>
                                      </label>
                                      <select
                                        value={inlineMode}
                                        onChange={(e) => setInlineMode(e.target.value)}
                                        className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 font-medium text-slate-700"
                                      >
                                        <option value="UPI">UPI (GPay / PhonePe / Paytm)</option>
                                        <option value="CASH">Cash Counter</option>
                                        <option value="BANK_TRANSFER">Bank NEFT / RTGS / IMPS</option>
                                        <option value="CHEQUE">Cheque / Demand Draft</option>
                                        <option value="CARD">Debit / Credit Card (POS)</option>
                                      </select>
                                    </div>
                                  </div>

                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    <div>
                                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                                        Transaction Reference # (Optional)
                                      </label>
                                      <input
                                        type="text"
                                        placeholder="e.g. UPI-9283749823 or CHQ-00124"
                                        value={inlineRef}
                                        onChange={(e) => setInlineRef(e.target.value)}
                                        className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
                                      />
                                    </div>
                                    <div>
                                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                                        Notes / Remarks (Optional)
                                      </label>
                                      <input
                                        type="text"
                                        placeholder="e.g. Paid by father in school office"
                                        value={inlineNotes}
                                        onChange={(e) => setInlineNotes(e.target.value)}
                                        className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
                                      />
                                    </div>
                                  </div>

                                  {/* Quick Fill Buttons */}
                                  {currentBal > 0 && (
                                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 pt-1">
                                      <span className="font-medium text-[11px]">Quick Amount:</span>
                                      <button
                                        type="button"
                                        onClick={() => setInlineAmount(String(currentBal))}
                                        className="px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 transition-colors"
                                      >
                                        Full Balance (₹{currentBal.toLocaleString("en-IN")})
                                      </button>
                                      {currentBal > 10000 && (
                                        <button
                                          type="button"
                                          onClick={() => setInlineAmount(String(Math.floor(currentBal / 2)))}
                                          className="px-2 py-0.5 rounded text-[11px] font-semibold bg-slate-100 text-slate-700 border border-slate-200 hover:bg-slate-200 transition-colors"
                                        >
                                          Half (₹{Math.floor(currentBal / 2).toLocaleString("en-IN")})
                                        </button>
                                      )}
                                    </div>
                                  )}

                                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-2 border-t border-slate-100">
                                    {currentBal > 0 ? (
                                      <button
                                        type="button"
                                        disabled={sendingReminderLedgerId === l.id}
                                        onClick={(e) => handleSendSingleReminder(e, l)}
                                        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition-colors border border-indigo-200 disabled:opacity-50"
                                      >
                                        <Send className={`w-3.5 h-3.5 ${sendingReminderLedgerId === l.id ? "animate-pulse" : ""}`} />
                                        <span>{sendingReminderLedgerId === l.id ? "Dispatching SMS..." : "Send Reminder SMS"}</span>
                                      </button>
                                    ) : (
                                      <div />
                                    )}
                                    <div className="flex items-center gap-2 ml-auto">
                                      <button
                                        type="button"
                                        onClick={() => setExpandedLedgerId(null)}
                                        className="px-3.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 rounded-lg transition-colors border border-slate-200"
                                      >
                                        Cancel
                                      </button>
                                      <button
                                        type="button"
                                        disabled={
                                          inlineSubmitting ||
                                          currentBal <= 0 ||
                                          !inlineAmount ||
                                          entered <= 0
                                        }
                                        onClick={() => handleRecordInlinePayment(l)}
                                        className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-lg bg-emerald-600 text-white hover:bg-emerald-700 transition-colors shadow-2xs disabled:opacity-50"
                                      >
                                        <CreditCard className="w-3.5 h-3.5" />
                                        <span>
                                          {inlineSubmitting
                                            ? "Logging Payment..."
                                            : `Record Payment of ₹${entered.toLocaleString("en-IN")}`}
                                        </span>
                                      </button>
                                    </div>
                                  </div>
                                </div>

                                {/* Dynamic Real-Time Balance Tracker & History */}
                                <div className="lg:col-span-5 bg-slate-50/80 rounded-xl p-4 border border-slate-200 space-y-3">
                                  <div className="flex items-center justify-between pb-2 border-b border-slate-200 text-xs">
                                    <span className="font-bold text-slate-800">
                                      Dynamic Balance Calculation
                                    </span>
                                    <span className="text-[11px] text-emerald-700 font-semibold px-2 py-0.5 bg-emerald-50 rounded-full border border-emerald-200">
                                      Live Recalculation
                                    </span>
                                  </div>

                                  <div className="space-y-1.5 text-xs">
                                    <div className="flex items-center justify-between text-slate-600">
                                      <span>Total Assigned Fee:</span>
                                      <span className="font-semibold text-slate-900">
                                        ₹{Number(l.total_amount).toLocaleString("en-IN")}
                                      </span>
                                    </div>
                                    <div className="flex items-center justify-between text-slate-600">
                                      <span>Current Realized Collection:</span>
                                      <span className="font-semibold text-emerald-600">
                                        ₹{Number(l.paid_amount).toLocaleString("en-IN")}
                                      </span>
                                    </div>
                                    <div className="flex items-center justify-between text-slate-600">
                                      <span>Current Outstanding Dues:</span>
                                      <span className="font-bold text-rose-600">
                                        ₹{currentBal.toLocaleString("en-IN")}
                                      </span>
                                    </div>
                                    {entered > 0 && (
                                      <div className="flex items-center justify-between text-emerald-700 font-semibold pt-1 border-t border-slate-200">
                                        <span>New Payment Logging:</span>
                                        <span>- ₹{entered.toLocaleString("en-IN")}</span>
                                      </div>
                                    )}
                                    <div className="flex items-center justify-between pt-1.5 border-t border-slate-200 font-bold text-sm">
                                      <span className="text-slate-900">Calculated Remaining Dues:</span>
                                      <span
                                        className={
                                          remainingDues > 0 ? "text-rose-600" : "text-emerald-600"
                                        }
                                      >
                                        ₹{remainingDues.toLocaleString("en-IN")}
                                      </span>
                                    </div>
                                  </div>

                                  {/* Payment Receipts History */}
                                  <div className="pt-2 border-t border-slate-200">
                                    <div className="text-[11px] font-bold text-slate-700 mb-1.5 flex items-center justify-between">
                                      <span>Payment History & Receipts</span>
                                      <span className="text-slate-400 font-normal">
                                        {l.payments.length} receipt(s)
                                      </span>
                                    </div>
                                    {l.payments.length === 0 ? (
                                      <div className="text-[11px] text-slate-400 py-2.5 text-center bg-white rounded border border-dashed border-slate-200">
                                        No receipts recorded yet for this student
                                      </div>
                                    ) : (
                                      <div className="max-h-64 overflow-y-auto space-y-1.5 pr-1">
                                        {l.payments.map((p) => (
                                          <div
                                            key={p.id}
                                            className="flex flex-wrap items-center justify-between bg-white px-2.5 py-1.5 rounded border border-slate-200 text-[11px]"
                                          >
                                            <div>
                                              <span className="font-mono font-semibold text-indigo-700">
                                                {p.receipt_number}
                                              </span>
                                              <span className="text-slate-400 text-[10px] ml-1.5">
                                                ({p.payment_mode})
                                              </span>
                                            </div>
                                            <div className={`font-bold ${p.reversal_kind ? "text-slate-400 line-through" : "text-emerald-600"}`}>
                                              ₹{Number(p.amount).toLocaleString("en-IN")}
                                            </div>
                                            {p.reversal_kind ? (
                                              <span className="w-full text-[10px] font-semibold text-amber-700">
                                                {p.reversal_kind === "REFUND" ? "Refunded" : "Reversed"}
                                              </span>
                                            ) : (
                                              <ReversePayment payment={p} {...reportChange} />
                                            )}
                                          </div>
                                        ))}
                                      </div>
                                    )}
                                    <LedgerFeeForm key={`${l.total_amount}-${l.due_date}`} ledger={l} {...reportChange} />
                                  </div>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* --- Modal: Collect Partial / Full Payment --- */}
      {selectedLedgerForPayment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="p-3 bg-emerald-50 text-emerald-600 rounded-xl border border-emerald-100">
                  <Receipt className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">Record Fee Collection</h3>
                  <p className="text-xs text-slate-400">
                    Instant partial ledger deduction & receipt generation
                  </p>
                </div>
              </div>
              <button
                onClick={() => setSelectedLedgerForPayment(null)}
                className="p-1 text-slate-400 hover:text-slate-600 rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Account Summary Snapshot */}
            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1.5">
              <div className="flex justify-between">
                <span className="text-slate-500">Student:</span>
                <span className="font-bold text-slate-900">
                  {selectedLedgerForPayment.student_name} ({selectedLedgerForPayment.admission_number})
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Total Commitment:</span>
                <span className="font-bold text-slate-800">
                  ₹{Number(selectedLedgerForPayment.total_amount).toLocaleString("en-IN")}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Already Paid:</span>
                <span className="font-semibold text-emerald-600">
                  ₹{Number(selectedLedgerForPayment.paid_amount).toLocaleString("en-IN")}
                </span>
              </div>
              <div className="flex justify-between pt-1 border-t border-slate-200">
                <span className="text-slate-700 font-bold">Remaining Balance Due:</span>
                <span className="font-extrabold text-rose-600 text-sm">
                  ₹{Number(selectedLedgerForPayment.balance_amount).toLocaleString("en-IN")}
                </span>
              </div>
            </div>

            {paymentSuccessReceipt && (
              <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-800 text-xs font-semibold flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                <span>Payment recorded! Receipt: {paymentSuccessReceipt}</span>
              </div>
            )}

            <form onSubmit={handleRecordPayment} className="space-y-3 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Payment Amount (₹) <span className="text-rose-500">*</span>
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="1"
                  max={Number(selectedLedgerForPayment.balance_amount)}
                  required
                  placeholder="e.g. 30000 or 10000"
                  value={paymentAmount}
                  onChange={(e) => setPaymentAmount(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-900 font-bold text-base focus:bg-white"
                />
                {/* Quick Fill Buttons */}
                <div className="flex gap-2 mt-1.5">
                  <button
                    type="button"
                    onClick={() => setPaymentAmount("10000")}
                    className="px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700 text-[10px] font-medium"
                  >
                    + ₹10,000
                  </button>
                  <button
                    type="button"
                    onClick={() => setPaymentAmount("30000")}
                    className="px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700 text-[10px] font-medium"
                  >
                    + ₹30,000
                  </button>
                  <button
                    type="button"
                    onClick={() => setPaymentAmount(String(selectedLedgerForPayment.balance_amount))}
                    className="px-2 py-0.5 rounded bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-[10px] font-bold"
                  >
                    Pay Full Balance
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Payment Mode</label>
                  <select
                    value={paymentMode}
                    onChange={(e) => setPaymentMode(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  >
                    <option value="UPI">UPI / QR</option>
                    <option value="CASH">Cash POS</option>
                    <option value="CARD">Credit / Debit Card</option>
                    <option value="ONLINE">Net Banking / NEFT</option>
                    <option value="CHEQUE">Cheque / DD</option>
                  </select>
                </div>

                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Transaction Ref / UTR</label>
                  <input
                    type="text"
                    placeholder="e.g. UPI-20261104"
                    value={transactionRef}
                    onChange={(e) => setTransactionRef(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  />
                </div>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Notes / Remarks</label>
                <input
                  type="text"
                  placeholder="e.g. December partial installment"
                  value={paymentNotes}
                  onChange={(e) => setPaymentNotes(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setSelectedLedgerForPayment(null)}
                  disabled={paymentSubmitting}
                  className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={paymentSubmitting}
                  className="px-5 py-2 rounded-lg bg-emerald-600 text-white font-semibold hover:bg-emerald-700 transition-colors disabled:opacity-50"
                >
                  {paymentSubmitting ? "Recording..." : "Record Payment"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* --- Modal: CRON Execution Results --- */}
      {cronSuccessModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-indigo-50 text-indigo-600 rounded-xl border border-indigo-100">
                <Sparkles className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Overdue Reminder Results</h3>
                <p className="text-xs text-slate-400">
                  SMS simulation for overdue fee ledgers
                </p>
              </div>
            </div>

            <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs font-medium flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>
                Recorded <strong>{cronSuccessModal.dispatched}</strong> simulated reminders.
                {" "}<strong>{cronSuccessModal.skipped}</strong> ledgers skipped.
              </span>
            </div>

            <div className="max-h-60 overflow-y-auto space-y-2 pr-1">
              {cronSuccessModal.reminders.map((r) => (
                <div
                  key={r.id}
                  className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-900">{r.student_name}</span>
                    <span className="font-extrabold text-rose-600">
                      ₹{Number(r.notified_balance).toLocaleString("en-IN")} Dues
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-500 font-mono">To: {r.recipient_phone}</div>
                  <p className="text-[11px] text-slate-700 bg-white p-2 rounded border border-slate-100 italic">
                    &quot;{r.message_body}&quot;
                  </p>
                </div>
              ))}
            </div>

            <div className="flex items-center justify-end pt-2 border-t border-slate-100 text-xs">
              <button
                type="button"
                onClick={() => setCronSuccessModal(null)}
                className="px-5 py-2 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- Drawer: All SMS Dispatch Logs --- */}
      {isReminderLogsOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-end bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white w-full max-w-md h-full shadow-2xl p-6 flex flex-col space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <MessageSquare className="w-5 h-5 text-indigo-600" />
                <h3 className="text-base font-bold text-slate-900">SMS Reminder Audit Logs</h3>
              </div>
              <button
                onClick={() => setIsReminderLogsOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto space-y-3 pr-1">
              {reminderLogs.length === 0 ? (
                <div className="text-center py-12 text-slate-400 text-xs">
                  No fee reminder records found.
                </div>
              ) : (
                reminderLogs.map((log) => (
                  <div
                    key={log.id}
                    className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900">{log.student_name}</span>
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {log.delivery_status}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-slate-500">
                      <span>Phone: {log.recipient_phone}</span>
                      <span className="font-bold text-rose-600">
                        ₹{Number(log.notified_balance).toLocaleString("en-IN")}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-600 bg-white p-2 rounded border border-slate-100 leading-relaxed font-sans">
                      {log.message_body}
                    </p>
                    <div className="text-[10px] text-slate-400">
                      Dispatched: {new Date(log.sent_at).toLocaleString()}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
