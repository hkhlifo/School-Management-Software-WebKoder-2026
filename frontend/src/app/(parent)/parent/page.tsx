"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  Users,
  GraduationCap,
  CalendarCheck,
  CreditCard,
  Clock,
  BookOpen,
  Award,
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  TrendingUp,
  ShieldCheck,
  ShieldAlert,
  ArrowRight,
  Layers,
  Sparkles,
  RefreshCw,
  QrCode,
} from "lucide-react";
import { ParentContextData } from "@/components/parent/ParentTopContextBar";
import ParentPickupQrModal from "@/components/parent/ParentPickupQrModal";

interface UrgentActionItem {
  item_id: string;
  item_type: string;
  student_id: string;
  student_name: string;
  title: string;
  subtitle: string;
  due_date: string | null;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  action_label: string;
  action_url: string;
  amount?: number;
}

interface TelemetryData {
  mode: "SCOPED" | "FAMILY";
  student_id?: string;
  student_name?: string;
  attendance_percentage: number;
  is_chronic_absentee: boolean;
  pending_assignments_count: number;
  overdue_assignments_count: number;
  term_gpa?: number | null;
  competition_rank?: number | null;
  outstanding_fee_balance: number;
  urgent_action_queue: UrgentActionItem[];
  wards?: any[];
}

export default function ParentOverviewPage() {
  const [context, setContext] = useState<ParentContextData | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [viewMode, setViewMode] = useState<"SCOPED" | "FAMILY">("SCOPED");
  const [loading, setLoading] = useState(true);
  const [qrModalOpen, setQrModalOpen] = useState(false);

  const loadData = useCallback(async (mode: "SCOPED" | "FAMILY") => {
    try {
      setLoading(true);
      const storedSid =
        typeof window !== "undefined"
          ? localStorage.getItem("educore_parent_active_ward_id")
          : null;

      // 1. Context
      const ctxUrl = storedSid
        ? `/api/v1/parent/context?student_id=${encodeURIComponent(storedSid)}`
        : "/api/v1/parent/context";
      const resCtx = await fetch(ctxUrl);
      if (resCtx.ok) {
        const jsonCtx = await resCtx.json();
        setContext(jsonCtx.data || jsonCtx);
      }

      // 2. Telemetry
      const telUrl =
        mode === "FAMILY"
          ? "/api/v1/parent/dashboard/telemetry?mode=FAMILY"
          : storedSid
          ? `/api/v1/parent/dashboard/telemetry?mode=SCOPED&student_id=${encodeURIComponent(
              storedSid
            )}`
          : "/api/v1/parent/dashboard/telemetry?mode=SCOPED";

      const resTel = await fetch(telUrl);
      if (resTel.ok) {
        const jsonTel = await resTel.json();
        setTelemetry(jsonTel.data || jsonTel);
      }
    } catch (err) {
      console.error("Failed to load parent dashboard data", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData(viewMode);
  }, [viewMode, loadData]);

  const activeWard = context?.active_ward;
  const wards = context?.wards || [];
  const hasMultipleWards = wards.length > 1;

  const urgentQueue = telemetry?.urgent_action_queue || [];

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Top Banner & Family Toggle */}
      <div className="bg-gradient-to-r from-emerald-600 via-teal-600 to-cyan-700 rounded-3xl p-6 sm:p-8 text-white shadow-xl shadow-emerald-950/10 relative overflow-hidden">
        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider bg-white/20 backdrop-blur-md px-3 py-1 rounded-full text-emerald-100">
                Family Pulse Center
              </span>
              <span className="text-xs bg-emerald-900/40 text-emerald-200 px-2.5 py-1 rounded-full font-medium">
                Academic Session 2026-2027
              </span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
              {viewMode === "FAMILY"
                ? `Unified Family Pulse (${wards.length} Children)`
                : `Ward Pulse: ${activeWard?.full_name || "Active Ward"}`}
            </h1>
            <p className="text-xs sm:text-sm text-emerald-100 max-w-xl">
              {viewMode === "FAMILY"
                ? "Unified overview aggregating attendance, homework deadlines, and fee obligations across all linked siblings."
                : `Monitoring attendance, academic standing, and pickup authorization for ${
                    activeWard?.full_name || "child"
                  } in ${activeWard?.class_name || "Class"} ${activeWard?.section_name || ""}.`}
            </p>
          </div>

          {/* Family Mode Toggle (if multiple children) */}
          {hasMultipleWards && (
            <div className="bg-emerald-900/50 backdrop-blur-md p-1.5 rounded-2xl flex items-center border border-white/10 shrink-0 self-start md:self-auto">
              <button
                type="button"
                onClick={() => setViewMode("SCOPED")}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold transition flex items-center gap-1.5 cursor-pointer ${
                  viewMode === "SCOPED"
                    ? "bg-white text-emerald-900 shadow-md"
                    : "text-emerald-100 hover:text-white"
                }`}
              >
                <span>Scoped Ward</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode("FAMILY")}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold transition flex items-center gap-1.5 cursor-pointer ${
                  viewMode === "FAMILY"
                    ? "bg-white text-emerald-900 shadow-md"
                    : "text-emerald-100 hover:text-white"
                }`}
              >
                <Layers className="w-3.5 h-3.5" />
                <span>Family Unified</span>
                <span className="w-2 h-2 rounded-full bg-emerald-400"></span>
              </button>
            </div>
          )}
        </div>

        {/* Decorative background blur */}
        <div className="absolute right-0 top-0 translate-x-12 -translate-y-12 w-64 h-64 rounded-full bg-white/10 blur-2xl pointer-events-none"></div>
      </div>

      {/* Real-time KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {/* KPI 1: Attendance */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-2">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold">Attendance Health</span>
            <CalendarCheck className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {telemetry ? `${telemetry.attendance_percentage}%` : "—"}
            </span>
            {telemetry?.is_chronic_absentee ? (
              <span className="text-[10px] font-bold text-red-700 bg-red-50 border border-red-200 px-2 py-0.5 rounded-md flex items-center gap-1">
                <AlertTriangle className="w-3 h-3" />
                <span>&lt;75% Warning</span>
              </span>
            ) : (
              <span className="text-[10px] font-bold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-md">
                Good
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">
            {viewMode === "FAMILY" ? "Family aggregate attendance" : "Minimum 75% mandatory threshold"}
          </p>
        </div>

        {/* KPI 2: Homework & Assignments */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-2">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold">Pending Homework</span>
            <BookOpen className="w-4 h-4 text-blue-600" />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {telemetry?.pending_assignments_count ?? "0"}
            </span>
            {telemetry && telemetry.overdue_assignments_count > 0 && (
              <span className="text-[10px] font-bold text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-md">
                {telemetry.overdue_assignments_count} Overdue
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">Active coursework submissions</p>
        </div>

        {/* KPI 3: GPA & Rank (or Family Wards) */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-2">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold">
              {viewMode === "FAMILY" ? "Wards Monitored" : "Academic Standing"}
            </span>
            <Award className="w-4 h-4 text-purple-600" />
          </div>
          <div className="flex items-baseline gap-2">
            {viewMode === "FAMILY" ? (
              <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
                {wards.length} Children
              </span>
            ) : (
              <>
                <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
                  {telemetry?.term_gpa !== null && telemetry?.term_gpa !== undefined
                    ? `GPA ${telemetry.term_gpa}`
                    : "Grading"}
                </span>
                {telemetry?.competition_rank && (
                  <span className="text-[10px] font-bold text-purple-700 bg-purple-50 border border-purple-200 px-2 py-0.5 rounded-md">
                    Rank #{telemetry.competition_rank}
                  </span>
                )}
              </>
            )}
          </div>
          <p className="text-[11px] text-slate-400">
            {viewMode === "FAMILY" ? "Active school enrollments" : "Term assessment performance"}
          </p>
        </div>

        {/* KPI 4: Outstanding Fees */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-2">
          <div className="flex items-center justify-between text-slate-500">
            <span className="text-xs font-semibold">Outstanding Fees</span>
            <CreditCard className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="flex items-baseline gap-1">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              ₹{telemetry ? telemetry.outstanding_fee_balance.toLocaleString("en-IN") : "0"}
            </span>
          </div>
          <p className="text-[11px] text-slate-400">
            {telemetry && telemetry.outstanding_fee_balance > 0
              ? "Unpaid installments pending"
              : "All term installments cleared"}
          </p>
        </div>
      </div>

      {/* 48-Hour Urgent Action Queue */}
      <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-amber-500/10 text-amber-600 flex items-center justify-center font-bold">
              <Clock className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900">48-Hour Urgent Action Queue</h2>
              <p className="text-xs text-slate-400">
                Items requiring parental attention or action within the next 48 hours
              </p>
            </div>
          </div>
          <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-slate-100 text-slate-600">
            {urgentQueue.length} Pending
          </span>
        </div>

        {urgentQueue.length > 0 ? (
          <div className="divide-y divide-slate-100">
            {urgentQueue.map((item) => {
              const isCritical = item.severity === "CRITICAL";
              return (
                <div
                  key={item.item_id}
                  className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-50/60 p-2 rounded-2xl transition"
                >
                  <div className="flex items-start gap-3">
                    <div
                      className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 mt-0.5 ${
                        isCritical
                          ? "bg-red-100 text-red-600"
                          : "bg-amber-100 text-amber-700"
                      }`}
                    >
                      {item.item_type.includes("FEE") ? (
                        <CreditCard className="w-4 h-4" />
                      ) : item.item_type.includes("ATTENDANCE") ? (
                        <AlertTriangle className="w-4 h-4" />
                      ) : (
                        <BookOpen className="w-4 h-4" />
                      )}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <h4 className="text-xs font-bold text-slate-900">{item.title}</h4>
                        {viewMode === "FAMILY" && (
                          <span className="text-[10px] font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded-md">
                            {item.student_name}
                          </span>
                        )}
                        <span
                          className={`text-[9px] font-extrabold px-1.5 py-0.5 rounded-sm uppercase tracking-wider ${
                            isCritical
                              ? "bg-red-50 text-red-700 border border-red-200"
                              : "bg-amber-50 text-amber-700 border border-amber-200"
                          }`}
                        >
                          {item.severity}
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-500 mt-0.5">{item.subtitle}</p>
                    </div>
                  </div>

                  <Link
                    href={item.action_url}
                    className="self-end sm:self-auto px-3.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-white rounded-xl text-xs font-semibold transition flex items-center gap-1.5 shadow-xs shrink-0"
                  >
                    <span>{item.action_label}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="py-8 text-center space-y-2">
            <div className="w-12 h-12 bg-emerald-50 text-emerald-600 rounded-full flex items-center justify-center mx-auto">
              <CheckCircle2 className="w-6 h-6" />
            </div>
            <h4 className="text-sm font-bold text-slate-800">All Clear! Zero Urgent Actions</h4>
            <p className="text-xs text-slate-400 max-w-sm mx-auto">
              No homework due within 48 hours, attendance is in good standing, and fee installments are up to date.
            </p>
          </div>
        )}
      </div>

      {/* Ward Spotlight & Quick Actions Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Column 1 & 2: Active Ward Details & Quick Modules */}
        <div className="lg:col-span-2 space-y-6">
          {activeWard && (
            <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs space-y-4">
              <div className="flex items-center justify-between pb-3 border-b border-slate-100">
                <div className="flex items-center gap-3">
                  <div className="w-12 h-12 rounded-2xl bg-emerald-600 text-white flex items-center justify-center font-bold text-lg shadow-md shadow-emerald-500/20">
                    {activeWard.full_name?.charAt(0)}
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-slate-900">{activeWard.full_name}</h3>
                    <p className="text-xs text-slate-500">
                      {activeWard.class_name} • Section {activeWard.section_name} • Roll #{activeWard.roll_number || "—"}
                    </p>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => setQrModalOpen(true)}
                  className="px-3.5 py-2 bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-800 rounded-xl text-xs font-bold transition flex items-center gap-1.5 cursor-pointer"
                >
                  <QrCode className="w-4 h-4" />
                  <span>Gate Pass QR</span>
                </button>
              </div>

              {/* Roster & Teacher Info */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                <div className="p-3.5 bg-slate-50 rounded-2xl border border-slate-100 space-y-1">
                  <span className="text-slate-400 block font-medium">Assigned Class Teacher</span>
                  <p className="text-sm font-bold text-slate-800">
                    {activeWard.class_teacher?.name || "Not Assigned"}
                  </p>
                  <p className="text-slate-500 text-[11px]">
                    {activeWard.class_teacher?.email || "—"}
                  </p>
                </div>

                <div className="p-3.5 bg-slate-50 rounded-2xl border border-slate-100 space-y-1">
                  <span className="text-slate-400 block font-medium">Gate Authorization</span>
                  <div className="flex items-center gap-1.5">
                    {activeWard.has_pickup_permission ? (
                      <>
                        <ShieldCheck className="w-4 h-4 text-emerald-600" />
                        <span className="font-bold text-emerald-800">Authorized Pickup Guardian</span>
                      </>
                    ) : (
                      <>
                        <ShieldAlert className="w-4 h-4 text-amber-600" />
                        <span className="font-bold text-amber-800">Custody Restricted</span>
                      </>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-500">Verified by Administration</p>
                </div>
              </div>
            </div>
          )}

          {/* Quick Module Shortcuts */}
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {[
              { label: "Ward Timetable", href: "/parent/timetable", icon: Clock, desc: "6-day class schedule" },
              { label: "Attendance Log", href: "/parent/attendance", icon: CalendarCheck, desc: "Presence register" },
              { label: "Homework Hub", href: "/parent/assignments", icon: BookOpen, desc: "Coursework tasks" },
              { label: "Syllabus Tracker", href: "/parent/syllabus", icon: GraduationCap, desc: "Lesson logs" },
              { label: "Scorecards", href: "/parent/results", icon: Award, desc: "Term results" },
              { label: "Fee Invoices", href: "/parent/fees", icon: CreditCard, desc: "Pay installments" },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <Link
                  key={item.label}
                  href={item.href}
                  className="bg-white p-4 rounded-2xl border border-slate-200 hover:border-emerald-300 hover:shadow-xs transition group block"
                >
                  <div className="w-9 h-9 rounded-xl bg-slate-100 group-hover:bg-emerald-50 text-slate-600 group-hover:text-emerald-600 flex items-center justify-center transition mb-2">
                    <Icon className="w-4 h-4" />
                  </div>
                  <h4 className="text-xs font-bold text-slate-900 group-hover:text-emerald-700 transition">
                    {item.label}
                  </h4>
                  <p className="text-[10px] text-slate-400 mt-0.5">{item.desc}</p>
                </Link>
              );
            })}
          </div>
        </div>

        {/* Column 3: Sibling Switcher Cards (when multiple wards) */}
        <div className="space-y-4">
          <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <Users className="w-4 h-4 text-emerald-600" />
                <span>Family Wards ({wards.length})</span>
              </h3>
            </div>

            <div className="space-y-2.5">
              {wards.map((w) => {
                const isCurrent = w.student_id === context?.active_ward_id;
                return (
                  <button
                    key={w.student_id}
                    type="button"
                    onClick={() => {
                      if (typeof window !== "undefined") {
                        localStorage.setItem("educore_parent_active_ward_id", w.student_id);
                      }
                      window.location.reload();
                    }}
                    className={`w-full text-left p-3.5 rounded-2xl border transition cursor-pointer flex items-center justify-between ${
                      isCurrent
                        ? "bg-emerald-50/80 border-emerald-300 ring-1 ring-emerald-500/20"
                        : "bg-slate-50 hover:bg-white border-slate-200"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <div
                        className={`w-9 h-9 rounded-xl flex items-center justify-center font-bold text-xs ${
                          isCurrent
                            ? "bg-emerald-600 text-white"
                            : "bg-white text-slate-700 border border-slate-200"
                        }`}
                      >
                        {w.full_name?.charAt(0)}
                      </div>
                      <div>
                        <p className="text-xs font-bold text-slate-900">{w.full_name}</p>
                        <p className="text-[11px] text-slate-500">
                          {w.class_name} - {w.section_name} • Roll #{w.roll_number || "—"}
                        </p>
                      </div>
                    </div>
                    {isCurrent ? (
                      <span className="text-[10px] font-bold text-emerald-700 bg-emerald-100 px-2 py-0.5 rounded-full">
                        Active
                      </span>
                    ) : (
                      <ChevronRight className="w-4 h-4 text-slate-400" />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* QR Modal */}
      <ParentPickupQrModal
        isOpen={qrModalOpen}
        onClose={() => setQrModalOpen(false)}
        ward={activeWard || null}
        guardianName={context?.guardian?.name || "Guardian"}
        pickupQrPayload={context?.pickup_qr_payload || null}
      />
    </div>
  );
}
