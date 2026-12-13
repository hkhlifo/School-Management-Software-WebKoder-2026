"use client";

import React, { useEffect, useState, useMemo } from "react";
import Link from "next/link";
import {
  Wallet,
  Banknote,
  Coins,
  CheckCircle2,
  AlertCircle,
  Printer,
  ArrowLeft,
  RefreshCw,
  History,
  FileText,
  ShieldCheck,
  UserCheck,
  X,
  Search,
  Plus,
  Minus,
  Sparkles,
  ArrowRight,
  Receipt,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface CashierSession {
  id: string;
  tenant_id: string;
  cashier_user_id: string;
  cashier_name: string;
  status: "OPEN" | "CLOSED";
  opening_float: number | string;
  total_cash_collected: number | string;
  expected_cash: number | string;
  closing_cash?: number | string;
  cash_difference?: number | string;
  opened_at: string;
  closed_at?: string;
  cashier_signature?: string;
  cashier_notes?: string;
  supervisor_name?: string;
  supervisor_signature?: string;
  supervisor_notes?: string;
  closing_denominations?: Record<string, number>;
}

interface FeeLedger {
  id: string;
  student_id: string;
  student_name: string;
  admission_number: string;
  class_name: string;
  balance_amount: number | string;
  total_amount: number | string;
  paid_amount: number | string;
  status: string;
}

interface PosReceipt {
  success: boolean;
  school_profile?: SchoolProfile | null;
  receipt_number: string;
  amount_paid: number;
  amount_tendered: number;
  change_returned: number;
  paid_at: string;
  student_name: string;
  admission_number: string;
  remaining_balance: number;
  denominations: Record<string, number>;
  session_id: string;
  drawer_expected_cash?: number;
}

const DENOMS = [
  { key: "500", label: "₹500 Note", value: 500, color: "border-slate-300 bg-amber-50/40 text-amber-900" },
  { key: "200", label: "₹200 Note", value: 200, color: "border-slate-300 bg-orange-50/40 text-orange-900" },
  { key: "100", label: "₹100 Note", value: 100, color: "border-slate-300 bg-violet-50/40 text-violet-900" },
  { key: "50", label: "₹50 Note", value: 50, color: "border-slate-300 bg-cyan-50/40 text-cyan-900" },
  { key: "20", label: "₹20 Note", value: 20, color: "border-slate-300 bg-lime-50/40 text-lime-900" },
  { key: "10", label: "₹10 Note", value: 10, color: "border-slate-300 bg-emerald-50/40 text-emerald-900" },
  { key: "coins", label: "Coins / ₹1/2/5", value: 1, color: "border-slate-300 bg-slate-50 text-slate-800" },
];

export default function CounterPosPage() {
  const [session, setSession] = useState<CashierSession | null>(null);
  const [sessionList, setSessionList] = useState<CashierSession[]>([]);
  const [ledgers, setLedgers] = useState<FeeLedger[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Search & Student Selection
  const [searchStudent, setSearchStudent] = useState("");
  const [selectedLedger, setSelectedLedger] = useState<FeeLedger | null>(null);
  const [collectAmount, setCollectAmount] = useState<string>("");
  const [notes, setNotes] = useState("");

  // Physical Tendered Denominations
  const [denominations, setDenominations] = useState<Record<string, number>>({
    "500": 0,
    "200": 0,
    "100": 0,
    "50": 0,
    "20": 0,
    "10": 0,
    coins: 0,
  });

  // Modals
  const [showOpenModal, setShowOpenModal] = useState(false);
  const [openFloatInput, setOpenFloatInput] = useState("0");
  const [openCashierName, setOpenCashierName] = useState("Admin Cashier");

  const [showHandoverModal, setShowHandoverModal] = useState(false);
  const [handoverDenoms, setHandoverDenoms] = useState<Record<string, number>>({
    "500": 0,
    "200": 0,
    "100": 0,
    "50": 0,
    "20": 0,
    "10": 0,
    coins: 0,
  });
  const [cashierSignature, setCashierSignature] = useState("");
  const [cashierNotes, setCashierNotes] = useState("");
  const [supervisorName, setSupervisorName] = useState("Administrator");
  const [supervisorSignature, setSupervisorSignature] = useState("");
  const [supervisorNotes, setSupervisorNotes] = useState("");
  const [handoverSubmitting, setHandoverSubmitting] = useState(false);

  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [activeReceipt, setActiveReceipt] = useState<PosReceipt | null>(null);
  const [collecting, setCollecting] = useState(false);

  // Fetch active drawer session and ledgers
  const loadData = async () => {
    try {
      setLoading(true);
      const [sessRes, ledgRes] = await Promise.all([
        fetch("/api/v1/fees/pos/session/active"),
        fetch("/api/v1/fee-ledgers"),
      ]);

      if (sessRes.ok) {
        const sessData = await sessRes.json();
        setSession(sessData);
      } else {
        setSession(null);
      }

      if (ledgRes.ok) {
        const ledgData = await ledgRes.json();
        setLedgers(Array.isArray(ledgData) ? ledgData : []);
      }
    } catch (err: any) {
      setError(err.message || "Failed loading POS data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  // Compute Tendered Amount from Denominations
  const totalTendered = useMemo(() => {
    let sum = 0;
    for (const d of DENOMS) {
      const count = Number(denominations[d.key]) || 0;
      sum += count * d.value;
    }
    return sum;
  }, [denominations]);

  const numCollectAmount = Number(collectAmount) || 0;
  const changeReturned = totalTendered >= numCollectAmount ? totalTendered - numCollectAmount : 0;
  const isShortage = totalTendered > 0 && totalTendered < numCollectAmount;

  // Filtered student ledgers
  const filteredLedgers = useMemo(() => {
    if (!searchStudent.trim()) return [];
    const q = searchStudent.toLowerCase();
    return ledgers
      .filter(
        (l) =>
          l.student_name?.toLowerCase().includes(q) ||
          l.admission_number?.toLowerCase().includes(q) ||
          l.class_name?.toLowerCase().includes(q)
      )
      .slice(0, 8);
  }, [ledgers, searchStudent]);

  // Denomination input handler
  const updateDenom = (key: string, delta: number) => {
    setDenominations((prev) => {
      const current = Number(prev[key]) || 0;
      const next = Math.max(0, current + delta);
      return { ...prev, [key]: next };
    });
  };

  const setDenomDirect = (key: string, val: string) => {
    const num = Math.max(0, parseInt(val, 10) || 0);
    setDenominations((prev) => ({ ...prev, [key]: num }));
  };

  // Quick fill exact denominations
  const quickFillExact = () => {
    if (numCollectAmount <= 0) return;
    let rem = numCollectAmount;
    const newD: Record<string, number> = {
      "500": 0,
      "200": 0,
      "100": 0,
      "50": 0,
      "20": 0,
      "10": 0,
      coins: 0,
    };
    for (const d of [500, 200, 100, 50, 20, 10]) {
      if (rem >= d) {
        newD[String(d)] = Math.floor(rem / d);
        rem %= d;
      }
    }
    if (rem > 0) newD.coins = rem;
    setDenominations(newD);
  };

  // Handle open drawer
  const handleOpenDrawer = async () => {
    try {
      setError(null);
      const res = await fetch("/api/v1/fees/pos/session/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          opening_float: parseFloat(openFloatInput) || 0,
          cashier_name: openCashierName.trim() || "Admin Cashier",
        }),
      });
      if (!res.ok) {
        const errJson = await res.json();
        throw new Error(errJson.detail || "Failed opening drawer");
      }
      const data = await res.json();
      setSession(data);
      setShowOpenModal(false);
      setSuccessMsg(`Cashier drawer opened with ₹${openFloatInput} float.`);
    } catch (err: any) {
      setError(err.message);
    }
  };

  // Handle collect cash fee
  const handleCollectCash = async () => {
    if (!selectedLedger) {
      setError("Please search and select a student ledger first.");
      return;
    }
    if (numCollectAmount <= 0) {
      setError("Please enter a valid collection amount.");
      return;
    }
    if (totalTendered < numCollectAmount) {
      setError(
        `Tendered physical cash (₹${totalTendered}) is less than collection amount (₹${numCollectAmount}).`
      );
      return;
    }

    try {
      setCollecting(true);
      setError(null);
      const res = await fetch("/api/v1/fees/pos/collect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          student_id: selectedLedger.student_id,
          ledger_id: selectedLedger.id,
          amount: numCollectAmount,
          amount_tendered: totalTendered,
          denominations: denominations,
          notes: notes.trim() || undefined,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json();
        throw new Error(errJson.detail || "Failed collecting cash payment");
      }

      const receiptData: PosReceipt = await res.json();
      setActiveReceipt(receiptData);
      setSuccessMsg(`Payment of ₹${numCollectAmount} collected successfully. Receipt: ${receiptData.receipt_number}`);

      // Reset collection state
      setSelectedLedger(null);
      setCollectAmount("");
      setNotes("");
      setDenominations({
        "500": 0,
        "200": 0,
        "100": 0,
        "50": 0,
        "20": 0,
        "10": 0,
        coins: 0,
      });

      // Reload drawer state
      loadData();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setCollecting(false);
    }
  };

  // Handover closing cash calculation
  const handoverCountedTotal = useMemo(() => {
    let sum = 0;
    for (const d of DENOMS) {
      const count = Number(handoverDenoms[d.key]) || 0;
      sum += count * d.value;
    }
    return sum;
  }, [handoverDenoms]);

  const expectedCashNum = session ? Number(session.expected_cash) : 0;
  const cashVariance = handoverCountedTotal - expectedCashNum;

  // Handle Dual Signoff Handover
  const handleDualSignoffHandover = async () => {
    if (!session) return;
    if (!cashierSignature.trim()) {
      setError("Cashier signature / confirmation is required.");
      return;
    }
    if (!supervisorSignature.trim()) {
      setError("Supervisor counter-signature is required for dual signoff.");
      return;
    }

    try {
      setHandoverSubmitting(true);
      setError(null);
      const res = await fetch(`/api/v1/fees/pos/session/${session.id}/close-handover`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          closing_denominations: handoverDenoms,
          closing_cash: handoverCountedTotal,
          cashier_signature: cashierSignature.trim(),
          cashier_notes: cashierNotes.trim() || undefined,
          supervisor_name: supervisorName.trim() || "Administrator",
          supervisor_signature: supervisorSignature.trim(),
          supervisor_notes: supervisorNotes.trim() || undefined,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json();
        throw new Error(errJson.detail || "Failed dual-signoff handover");
      }

      const closedData = await res.json();
      setSession(null);
      setShowHandoverModal(false);
      setSuccessMsg(
        `Shift closed & handed over. Counted ₹${closedData.closing_cash} (${
          closedData.cash_difference === 0 ? "Balanced" : `Variance: ₹${closedData.cash_difference}`
        }).`
      );
      loadData();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setHandoverSubmitting(false);
    }
  };

  // Load audit history
  const loadHistory = async () => {
    try {
      const res = await fetch("/api/v1/fees/pos/sessions?limit=25");
      if (res.ok) {
        const data = await res.json();
        setSessionList(data);
      }
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-16">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <div className="flex items-center gap-2">
            <Link
              href="/fees"
              className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600 transition"
            >
              <ArrowLeft className="w-4 h-4" />
            </Link>
            <div className="flex items-center gap-2">
              <span className="p-1.5 bg-indigo-50 text-indigo-600 rounded-lg">
                <Wallet className="w-5 h-5" />
              </span>
              <h1 className="text-xl font-bold text-slate-900">Counter Cash POS & Cashier Wallets</h1>
            </div>
          </div>
          <p className="text-xs text-slate-500 mt-1 pl-9">
            Physical cash collection, note denominations, cashier drawer floats, and dual-signoff handover.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            onClick={() => {
              loadHistory();
              setShowHistoryModal(true);
            }}
            className="px-3 py-1.5 border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition"
          >
            <History className="w-3.5 h-3.5 text-slate-500" />
            <span>Shift History</span>
          </button>

          {session ? (
            <button
              onClick={() => {
                setCashierSignature(session.cashier_name);
                setShowHandoverModal(true);
              }}
              className="px-3.5 py-1.5 bg-amber-600 hover:bg-amber-700 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5 shadow-xs transition"
            >
              <UserCheck className="w-3.5 h-3.5" />
              <span>Dual-Signoff Handover</span>
            </button>
          ) : (
            <button
              onClick={() => setShowOpenModal(true)}
              className="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg text-xs font-semibold flex items-center gap-1.5 shadow-xs transition"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Open Cashier Drawer</span>
            </button>
          )}
        </div>
      </div>

      {/* Notifications */}
      {error && (
        <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)}>
            <X className="w-4 h-4 text-rose-500" />
          </button>
        </div>
      )}

      {successMsg && (
        <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl text-xs flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{successMsg}</span>
          </div>
          <button onClick={() => setSuccessMsg(null)}>
            <X className="w-4 h-4 text-emerald-500" />
          </button>
        </div>
      )}

      {/* Active Drawer Status Bar */}
      <div className="p-4 bg-white border border-slate-200 rounded-xl shadow-xs grid grid-cols-1 md:grid-cols-4 gap-4">
        <div>
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Drawer Status</div>
          <div className="flex items-center gap-2 mt-1">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-bold ${
                session?.status === "OPEN"
                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                  : "bg-slate-100 text-slate-600 border border-slate-200"
              }`}
            >
              <span className={`w-2 h-2 rounded-full ${session?.status === "OPEN" ? "bg-emerald-500 animate-pulse" : "bg-slate-400"}`} />
              {session?.status === "OPEN" ? "DRAWER OPEN" : "DRAWER CLOSED"}
            </span>
            <span className="text-xs text-slate-600 font-medium">{session?.cashier_name || "No Active Shift"}</span>
          </div>
        </div>

        <div>
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Opening Float</div>
          <div className="text-lg font-bold text-slate-800 mt-0.5 font-mono">
            ₹{session ? Number(session.opening_float).toLocaleString("en-IN") : "0"}
          </div>
        </div>

        <div>
          <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">Total Cash Collected</div>
          <div className="text-lg font-bold text-emerald-600 mt-0.5 font-mono">
            ₹{session ? Number(session.total_cash_collected).toLocaleString("en-IN") : "0"}
          </div>
        </div>

        <div className="bg-indigo-50/60 border border-indigo-100 p-2.5 rounded-lg">
          <div className="text-[11px] font-semibold text-indigo-700 uppercase tracking-wider">Expected in Drawer</div>
          <div className="text-xl font-bold text-indigo-900 mt-0.5 font-mono">
            ₹{session ? Number(session.expected_cash).toLocaleString("en-IN") : "0"}
          </div>
        </div>
      </div>

      {/* Main POS Interface Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: Student & Payment Input */}
        <div className="lg:col-span-5 space-y-5">
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <h2 className="text-sm font-bold text-slate-800 flex items-center gap-2">
                <Receipt className="w-4 h-4 text-indigo-600" />
                <span>1. Select Student & Fee Balance</span>
              </h2>
              {selectedLedger && (
                <button
                  onClick={() => {
                    setSelectedLedger(null);
                    setCollectAmount("");
                  }}
                  className="text-xs text-rose-600 hover:underline"
                >
                  Clear
                </button>
              )}
            </div>

            {/* Student Search */}
            {!selectedLedger ? (
              <div className="space-y-2">
                <label className="text-xs font-semibold text-slate-700">Search Student / Admission #</label>
                <div className="relative">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                  <input
                    type="text"
                    placeholder="Type student name or SCH/..."
                    value={searchStudent}
                    onChange={(e) => setSearchStudent(e.target.value)}
                    className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs text-slate-800 focus:bg-white focus:outline-indigo-500"
                  />
                </div>

                {filteredLedgers.length > 0 && (
                  <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 max-h-48 overflow-y-auto bg-white shadow-xs">
                    {filteredLedgers.map((l) => (
                      <button
                        key={l.id}
                        type="button"
                        onClick={() => {
                          setSelectedLedger(l);
                          setCollectAmount(String(l.balance_amount));
                          setSearchStudent("");
                        }}
                        className="w-full p-2.5 text-left hover:bg-slate-50 flex items-center justify-between text-xs transition"
                      >
                        <div>
                          <div className="font-bold text-slate-800">{l.student_name}</div>
                          <div className="text-[11px] text-slate-400">
                            {l.admission_number} • {l.class_name || "Class"}
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="font-mono font-bold text-indigo-600">
                            ₹{Number(l.balance_amount).toLocaleString("en-IN")}
                          </div>
                          <div className="text-[10px] text-slate-400">Pending Balance</div>
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-lg space-y-2">
                <div className="flex items-center justify-between">
                  <div>
                    <span className="text-xs font-bold text-slate-900">{selectedLedger.student_name}</span>
                    <span className="text-[11px] text-slate-500 block">
                      {selectedLedger.admission_number} • {selectedLedger.class_name}
                    </span>
                  </div>
                  <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold">
                    {selectedLedger.status}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-200/80 text-xs font-mono">
                  <div>
                    <span className="text-[10px] text-slate-500 font-sans block">Total Assigned:</span>
                    <span className="font-semibold text-slate-700">
                      ₹{Number(selectedLedger.total_amount).toLocaleString("en-IN")}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-500 font-sans block">Remaining Balance:</span>
                    <span className="font-bold text-rose-600">
                      ₹{Number(selectedLedger.balance_amount).toLocaleString("en-IN")}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {/* Collection Amount Field */}
            <div className="space-y-1.5 pt-2">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-700">Amount to Collect (₹)</label>
                {selectedLedger && (
                  <button
                    type="button"
                    onClick={() => setCollectAmount(String(selectedLedger.balance_amount))}
                    className="text-[11px] text-indigo-600 font-semibold hover:underline"
                  >
                    Full Due: ₹{Number(selectedLedger.balance_amount).toLocaleString("en-IN")}
                  </button>
                )}
              </div>
              <input
                type="number"
                min="1"
                placeholder="0.00"
                value={collectAmount}
                onChange={(e) => setCollectAmount(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono text-base font-bold text-slate-800 focus:bg-white focus:outline-indigo-500"
              />
            </div>

            {/* Remarks */}
            <div className="space-y-1">
              <label className="text-xs font-semibold text-slate-700">Counter Remarks / Notes</label>
              <input
                type="text"
                placeholder="Optional receipt notes (e.g. Term 1 partial cash)"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs text-slate-800 focus:bg-white focus:outline-indigo-500"
              />
            </div>
          </div>
        </div>

        {/* Right Column: Physical Note Denomination Register */}
        <div className="lg:col-span-7 space-y-5">
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-slate-100">
              <h2 className="text-sm font-bold text-slate-800 flex items-center gap-2">
                <Banknote className="w-4 h-4 text-emerald-600" />
                <span>2. Note Denominations (Physical Cash Counter)</span>
              </h2>
              {numCollectAmount > 0 && (
                <button
                  type="button"
                  onClick={quickFillExact}
                  className="px-2.5 py-1 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded text-[11px] font-semibold flex items-center gap-1 transition"
                >
                  <Sparkles className="w-3 h-3 text-indigo-600" />
                  <span>Exact Notes</span>
                </button>
              )}
            </div>

            {/* Denomination Grid */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {DENOMS.map((d) => {
                const count = Number(denominations[d.key]) || 0;
                const subtotal = count * d.value;
                return (
                  <div
                    key={d.key}
                    className={`p-3 border rounded-xl flex items-center justify-between gap-3 ${d.color}`}
                  >
                    <div>
                      <div className="text-xs font-bold">{d.label}</div>
                      <div className="text-[11px] font-mono opacity-80">
                        ₹{d.value} × {count} = <span className="font-bold">₹{subtotal.toLocaleString("en-IN")}</span>
                      </div>
                    </div>

                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => updateDenom(d.key, -1)}
                        className="w-6 h-6 rounded bg-white/80 border border-slate-300 hover:bg-white flex items-center justify-center text-slate-700 transition"
                      >
                        <Minus className="w-3 h-3" />
                      </button>
                      <input
                        type="number"
                        min="0"
                        value={count === 0 ? "" : count}
                        placeholder="0"
                        onChange={(e) => setDenomDirect(d.key, e.target.value)}
                        className="w-12 h-6 px-1 text-center font-mono text-xs font-bold bg-white border border-slate-300 rounded focus:outline-indigo-500"
                      />
                      <button
                        type="button"
                        onClick={() => updateDenom(d.key, 1)}
                        className="w-6 h-6 rounded bg-white/80 border border-slate-300 hover:bg-white flex items-center justify-center text-slate-700 transition"
                      >
                        <Plus className="w-3 h-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Live Calculation Banner */}
            <div className="p-4 bg-slate-900 text-white rounded-xl grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <div className="text-[10px] text-slate-400 uppercase tracking-wider font-semibold">
                  Required Fee
                </div>
                <div className="text-lg font-bold font-mono">
                  ₹{numCollectAmount.toLocaleString("en-IN")}
                </div>
              </div>

              <div>
                <div className="text-[10px] text-slate-400 uppercase tracking-wider font-semibold">
                  Tendered Cash (Sum)
                </div>
                <div className="text-lg font-bold font-mono text-amber-300">
                  ₹{totalTendered.toLocaleString("en-IN")}
                </div>
              </div>

              <div>
                <div className="text-[10px] text-slate-400 uppercase tracking-wider font-semibold">
                  {isShortage ? "Cash Shortage" : "Change to Return"}
                </div>
                <div
                  className={`text-lg font-bold font-mono ${
                    isShortage ? "text-rose-400" : "text-emerald-400"
                  }`}
                >
                  ₹{isShortage ? (numCollectAmount - totalTendered).toLocaleString("en-IN") : changeReturned.toLocaleString("en-IN")}
                </div>
              </div>
            </div>

            {/* Collect Button */}
            <button
              type="button"
              onClick={handleCollectCash}
              disabled={collecting || !selectedLedger || numCollectAmount <= 0 || totalTendered < numCollectAmount}
              className="w-full py-3 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white rounded-xl font-bold text-sm flex items-center justify-center gap-2 shadow-sm transition"
            >
              <CheckCircle2 className="w-4 h-4" />
              <span>
                {collecting
                  ? "Recording POS Payment..."
                  : `Collect ₹${numCollectAmount.toLocaleString("en-IN")} & Issue Receipt`}
              </span>
            </button>
          </div>
        </div>
      </div>

      {/* POS Receipt Modal */}
      {activeReceipt && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-100 space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <span className="p-1.5 bg-emerald-50 text-emerald-600 rounded-lg">
                  <Printer className="w-5 h-5" />
                </span>
                <div>
                  <h3 className="text-base font-bold text-slate-900">Counter POS Receipt</h3>
                  <div className="text-xs font-mono text-slate-500">{activeReceipt.receipt_number}</div>
                </div>
              </div>
              <button
                onClick={() => setActiveReceipt(null)}
                className="p-1 rounded-lg hover:bg-slate-100 text-slate-400"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {activeReceipt.school_profile && (
              <div className="text-center pb-2.5 border-b border-slate-200 space-y-0.5">
                <div className="text-sm font-black text-slate-900 uppercase tracking-wide">
                  {activeReceipt.school_profile.name}
                </div>
                <div className="text-[11px] text-slate-500">
                  {[
                    activeReceipt.school_profile.school_code &&
                      `Code: ${activeReceipt.school_profile.school_code}`,
                    activeReceipt.school_profile.affiliation_number &&
                      `Aff: ${activeReceipt.school_profile.affiliation_number}`,
                    activeReceipt.school_profile.section_80c_registration_no &&
                      `80C: ${activeReceipt.school_profile.section_80c_registration_no}`,
                  ]
                    .filter(Boolean)
                    .join(" • ")}
                </div>
              </div>
            )}

            <div className="p-4 bg-slate-50 rounded-xl space-y-2.5 text-xs font-mono">
              <div className="flex justify-between">
                <span className="text-slate-500 font-sans">Student:</span>
                <span className="font-bold text-slate-800">{activeReceipt.student_name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 font-sans">Admission #:</span>
                <span className="text-slate-800">{activeReceipt.admission_number}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 font-sans">Payment Date:</span>
                <span className="text-slate-800">{new Date(activeReceipt.paid_at).toLocaleString()}</span>
              </div>
              <div className="flex justify-between pt-2 border-t border-slate-200">
                <span className="text-slate-500 font-sans">Amount Credited:</span>
                <span className="font-bold text-emerald-700 text-sm">
                  ₹{activeReceipt.amount_paid.toLocaleString("en-IN")}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 font-sans">Tendered Cash:</span>
                <span className="text-slate-800">₹{activeReceipt.amount_tendered.toLocaleString("en-IN")}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500 font-sans">Change Returned:</span>
                <span className="font-bold text-indigo-700">
                  ₹{activeReceipt.change_returned.toLocaleString("en-IN")}
                </span>
              </div>
              <div className="flex justify-between pt-2 border-t border-slate-200">
                <span className="text-slate-500 font-sans">Remaining Fee Balance:</span>
                <span className="font-bold text-slate-800">
                  ₹{activeReceipt.remaining_balance.toLocaleString("en-IN")}
                </span>
              </div>
            </div>

            {/* Note breakdown in receipt */}
            <div className="text-[11px] text-slate-500 space-y-1">
              <div className="font-semibold text-slate-700">Denomination Tally:</div>
              <div className="flex flex-wrap gap-1.5 font-mono">
                {Object.entries(activeReceipt.denominations)
                  .filter(([_, count]) => Number(count) > 0)
                  .map(([note, count]) => (
                    <span key={note} className="px-2 py-0.5 bg-slate-100 rounded text-slate-700">
                      ₹{note} × {count}
                    </span>
                  ))}
              </div>
            </div>

            <div className="flex items-center gap-2 pt-2">
              <button
                onClick={() => window.print()}
                className="flex-1 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5"
              >
                <Printer className="w-4 h-4" />
                <span>Print Receipt</span>
              </button>
              <button
                onClick={() => setActiveReceipt(null)}
                className="px-4 py-2.5 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-600"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Open Drawer Modal */}
      {showOpenModal && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-sm w-full p-5 shadow-2xl border border-slate-100 space-y-4">
            <div className="flex items-center justify-between pb-2 border-b border-slate-100">
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <Plus className="w-4 h-4 text-emerald-600" />
                <span>Open Cashier Drawer</span>
              </h3>
              <button onClick={() => setShowOpenModal(false)} className="text-slate-400">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-700">Cashier / Staff Name</label>
                <input
                  type="text"
                  value={openCashierName}
                  onChange={(e) => setOpenCashierName(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs"
                />
              </div>

              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-700">Starting Cash Float (₹)</label>
                <input
                  type="number"
                  min="0"
                  value={openFloatInput}
                  onChange={(e) => setOpenFloatInput(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono text-base font-bold text-slate-800"
                />
                <span className="text-[10px] text-slate-400">Starting cash balance in physical drawer drawer.</span>
              </div>
            </div>

            <div className="flex items-center gap-2 pt-2">
              <button
                type="button"
                onClick={handleOpenDrawer}
                className="flex-1 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg text-xs font-semibold"
              >
                Open Drawer Session
              </button>
              <button
                type="button"
                onClick={() => setShowOpenModal(false)}
                className="px-3 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Dual-Signoff Handover Modal */}
      {showHandoverModal && session && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full p-6 shadow-2xl border border-slate-100 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <span className="p-1.5 bg-amber-50 text-amber-700 rounded-lg">
                  <ShieldCheck className="w-5 h-5" />
                </span>
                <div>
                  <h3 className="text-base font-bold text-slate-900">Dual-Signoff Handover & Drawer Close</h3>
                  <div className="text-xs text-slate-500">Session ID: {session.id}</div>
                </div>
              </div>
              <button onClick={() => setShowHandoverModal(false)} className="text-slate-400">
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Expected vs Counted Summary */}
            <div className="p-3.5 bg-slate-900 text-white rounded-xl grid grid-cols-3 gap-2 text-center">
              <div>
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Expected Cash</div>
                <div className="text-base font-bold font-mono">₹{expectedCashNum.toLocaleString("en-IN")}</div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Physical Counted</div>
                <div className="text-base font-bold font-mono text-amber-300">
                  ₹{handoverCountedTotal.toLocaleString("en-IN")}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-slate-400 uppercase font-semibold">Reconciliation</div>
                <div
                  className={`text-base font-bold font-mono ${
                    cashVariance === 0 ? "text-emerald-400" : cashVariance > 0 ? "text-cyan-400" : "text-rose-400"
                  }`}
                >
                  {cashVariance === 0
                    ? "BALANCED"
                    : cashVariance > 0
                    ? `+₹${cashVariance}`
                    : `-₹${Math.abs(cashVariance)}`}
                </div>
              </div>
            </div>

            {/* Physical Note Count Inputs */}
            <div className="space-y-2">
              <label className="text-xs font-bold text-slate-800">1. Physical Notes Counted in Drawer</label>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {DENOMS.map((d) => (
                  <div key={d.key} className="p-2 border border-slate-200 rounded-lg bg-slate-50 space-y-1">
                    <div className="text-[11px] font-bold text-slate-700">{d.label}</div>
                    <input
                      type="number"
                      min="0"
                      placeholder="0"
                      value={handoverDenoms[d.key] || ""}
                      onChange={(e) => {
                        const val = Math.max(0, parseInt(e.target.value, 10) || 0);
                        setHandoverDenoms((prev) => ({ ...prev, [d.key]: val }));
                      }}
                      className="w-full px-2 py-1 bg-white border border-slate-300 rounded text-xs font-mono font-bold text-center"
                    />
                  </div>
                ))}
              </div>
            </div>

            {/* Dual Signatures */}
            <div className="space-y-3 pt-2 border-t border-slate-100">
              <div className="text-xs font-bold text-slate-800">2. Dual-Signoff Signatures</div>

              {/* Cashier Signoff */}
              <div className="p-3 bg-amber-50/50 border border-amber-200/60 rounded-xl space-y-2">
                <div className="flex items-center justify-between text-xs font-semibold text-amber-900">
                  <span>Cashier Signoff</span>
                  <span>{session.cashier_name}</span>
                </div>
                <input
                  type="text"
                  placeholder="Type cashier full name as signature (e.g. Ravi Kumar)"
                  value={cashierSignature}
                  onChange={(e) => setCashierSignature(e.target.value)}
                  className="w-full px-3 py-1.5 bg-white border border-amber-300 rounded-lg text-xs text-slate-800"
                />
                <input
                  type="text"
                  placeholder="Optional closeout notes / comments"
                  value={cashierNotes}
                  onChange={(e) => setCashierNotes(e.target.value)}
                  className="w-full px-3 py-1.5 bg-white border border-amber-200 rounded-lg text-xs text-slate-600"
                />
              </div>

              {/* Supervisor Signoff */}
              <div className="p-3 bg-indigo-50/50 border border-indigo-200/60 rounded-xl space-y-2">
                <div className="flex items-center justify-between text-xs font-semibold text-indigo-900">
                  <span>Supervisor / Admin Receiver</span>
                  <input
                    type="text"
                    value={supervisorName}
                    onChange={(e) => setSupervisorName(e.target.value)}
                    className="px-2 py-0.5 bg-white border border-indigo-200 rounded text-xs text-indigo-900"
                  />
                </div>
                <input
                  type="text"
                  placeholder="Type supervisor signature (e.g. Sharma Supervisor)"
                  value={supervisorSignature}
                  onChange={(e) => setSupervisorSignature(e.target.value)}
                  className="w-full px-3 py-1.5 bg-white border border-indigo-300 rounded-lg text-xs text-slate-800"
                />
                <input
                  type="text"
                  placeholder="Optional verification remarks / vault deposit ref"
                  value={supervisorNotes}
                  onChange={(e) => setSupervisorNotes(e.target.value)}
                  className="w-full px-3 py-1.5 bg-white border border-indigo-200 rounded-lg text-xs text-slate-600"
                />
              </div>
            </div>

            {/* Handover Action Buttons */}
            <div className="flex items-center gap-2 pt-3">
              <button
                type="button"
                onClick={handleDualSignoffHandover}
                disabled={handoverSubmitting || !cashierSignature.trim() || !supervisorSignature.trim()}
                className="flex-1 py-2.5 bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white rounded-xl text-xs font-bold flex items-center justify-center gap-1.5"
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>{handoverSubmitting ? "Locking & Handing Over..." : "Confirm Dual-Signoff Handover"}</span>
              </button>
              <button
                type="button"
                onClick={() => setShowHandoverModal(false)}
                className="px-4 py-2.5 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-600"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {/* History Modal */}
      {showHistoryModal && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full p-6 shadow-2xl border border-slate-100 space-y-4 max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <span className="p-1.5 bg-slate-100 text-slate-700 rounded-lg">
                  <History className="w-5 h-5" />
                </span>
                <h3 className="text-base font-bold text-slate-900">Cashier Drawer Shift & Handover History</h3>
              </div>
              <button onClick={() => setShowHistoryModal(false)} className="text-slate-400">
                <X className="w-5 h-5" />
              </button>
            </div>

            {sessionList.length === 0 ? (
              <div className="py-8 text-center text-xs text-slate-400">No previous shifts recorded yet.</div>
            ) : (
              <div className="border border-slate-200 rounded-xl divide-y divide-slate-100 overflow-hidden">
                {sessionList.map((s) => (
                  <div key={s.id} className="p-3.5 hover:bg-slate-50/60 text-xs space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                            s.status === "OPEN"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-slate-100 text-slate-700"
                          }`}
                        >
                          {s.status}
                        </span>
                        <span className="font-bold text-slate-800">{s.cashier_name}</span>
                        <span className="text-slate-400">•</span>
                        <span className="font-mono text-[11px] text-slate-500">{s.id}</span>
                      </div>
                      <span className="text-[11px] text-slate-400">
                        {new Date(s.opened_at).toLocaleDateString()}
                      </span>
                    </div>

                    <div className="grid grid-cols-4 gap-2 font-mono text-[11px] bg-slate-50 p-2 rounded">
                      <div>Float: ₹{Number(s.opening_float).toLocaleString("en-IN")}</div>
                      <div>Collected: ₹{Number(s.total_cash_collected).toLocaleString("en-IN")}</div>
                      <div>Expected: ₹{Number(s.expected_cash).toLocaleString("en-IN")}</div>
                      <div>
                        Closed: {s.closing_cash ? `₹${Number(s.closing_cash).toLocaleString("en-IN")}` : "—"}
                      </div>
                    </div>

                    {s.supervisor_signature && (
                      <div className="text-[11px] text-slate-600 flex items-center justify-between pt-1">
                        <div>
                          <span className="font-semibold text-slate-700">Dual Signoff:</span>{" "}
                          {s.cashier_signature} & {s.supervisor_signature}
                        </div>
                        {s.cash_difference !== undefined && (
                          <span
                            className={`font-mono font-bold ${
                              Number(s.cash_difference) === 0 ? "text-emerald-600" : "text-rose-600"
                            }`}
                          >
                            Variance: ₹{Number(s.cash_difference).toLocaleString("en-IN")}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
