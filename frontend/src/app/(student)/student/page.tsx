"use client";

import React, { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import {
  CalendarCheck,
  Clock,
  BookOpen,
  Award,
  ChevronRight,
  Sparkles,
  AlertTriangle,
  CheckCircle2,
  AlertCircle,
  CreditCard,
  GraduationCap,
  Bell,
  ArrowRight,
  Flame,
  ShieldCheck,
  Calendar,
} from "lucide-react";

interface TodaySlot {
  slot_id: string | null;
  period_number: number;
  start_time: string;
  end_time: string;
  subject_id: string | null;
  subject_name: string | null;
  subject_code: string | null;
  teacher_id: string | null;
  teacher_name: string | null;
}

interface DashboardStats {
  server_timestamp_iso: string;
  attendance_health: {
    total_sessions: number;
    present_count: number;
    absent_count: number;
    late_count: number;
    excused_count: number;
    attendance_percentage: number;
    is_chronic_absentee: boolean;
    safe_buffer_days: number;
    recovery_days_needed: number;
    today_status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED" | "NOT_MARKED_YET";
  };
  academic_pulse: {
    inherited_subjects_count: number;
    completed_syllabus_topics: number;
    total_syllabus_topics: number;
    syllabus_completion_percentage: number;
    latest_assessment: {
      subject_name: string;
      exam_title: string;
      marks_obtained: number;
      max_marks: number;
      percentage: number;
      grade: string | null;
    } | null;
  };
  homework_summary: {
    total_active_assignments: number;
    due_within_48h_count: number;
    past_due_count: number;
  };
  fee_summary: {
    total_due_amount: number;
    total_paid_amount: number;
    pending_balance: number;
    next_due_date: string | null;
    overdue_installments_count: number;
  };
  urgent_action_queue: Array<{
    item_id: string;
    item_type: "HOMEWORK_DUE" | "FEE_INSTALLMENT_DUE" | "ATTENDANCE_WATCHLIST";
    title: string;
    subtitle: string;
    due_date: string | null;
    severity: "CRITICAL" | "HIGH" | "MEDIUM";
    target_route: string;
  }>;
  today_schedule: TodaySlot[];
}

export default function StudentDashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeQueueFilter, setActiveQueueFilter] = useState<"ALL" | "ACADEMIC" | "FEES">("ALL");

  useEffect(() => {
    async function fetchStats() {
      try {
        const res = await fetch("/api/v1/student/dashboard/stats");
        if (res.ok) {
          const data = await res.json();
          setStats(data);
        }
      } catch (err) {
        console.error("Failed to load dashboard stats", err);
      } finally {
        setLoading(false);
      }
    }
    fetchStats();
  }, []);

  // Compute Live Period (Now & Next)
  const periodState = useMemo(() => {
    if (!stats || !stats.today_schedule || stats.today_schedule.length === 0) {
      return { now: null, next: null, status: "NO_SCHEDULE" };
    }

    // Parse current IST time
    const serverDate = new Date(stats.server_timestamp_iso || Date.now());
    const currentMinutes = serverDate.getHours() * 60 + serverDate.getMinutes();

    const parseMinutes = (timeStr: string) => {
      if (!timeStr) return 0;
      const [h, m] = timeStr.split(":").map(Number);
      return h * 60 + m;
    };

    let activeSlot: TodaySlot | null = null;
    let nextSlot: TodaySlot | null = null;

    for (let i = 0; i < stats.today_schedule.length; i++) {
      const slot = stats.today_schedule[i];
      const startMin = parseMinutes(slot.start_time);
      const endMin = parseMinutes(slot.end_time);

      if (currentMinutes >= startMin && currentMinutes < endMin) {
        activeSlot = slot;
        nextSlot = stats.today_schedule[i + 1] || null;
        break;
      } else if (currentMinutes < startMin && !nextSlot) {
        nextSlot = slot;
        break;
      }
    }

    const firstStart = parseMinutes(stats.today_schedule[0]?.start_time || "08:30");
    const lastEnd = parseMinutes(stats.today_schedule[stats.today_schedule.length - 1]?.end_time || "16:00");

    let status = "IN_SESSION";
    if (currentMinutes < firstStart) {
      status = "BEFORE_CLASSES";
    } else if (currentMinutes >= lastEnd) {
      status = "CONCLUDED";
    }

    return { now: activeSlot, next: nextSlot, status };
  }, [stats]);

  // Filter urgent queue
  const filteredQueue = useMemo(() => {
    if (!stats) return [];
    if (activeQueueFilter === "ALL") return stats.urgent_action_queue;
    if (activeQueueFilter === "ACADEMIC") {
      return stats.urgent_action_queue.filter(
        (q) => q.item_type === "HOMEWORK_DUE" || q.item_type === "ATTENDANCE_WATCHLIST"
      );
    }
    if (activeQueueFilter === "FEES") {
      return stats.urgent_action_queue.filter((q) => q.item_type === "FEE_INSTALLMENT_DUE");
    }
    return stats.urgent_action_queue;
  }, [stats, activeQueueFilter]);

  if (loading) {
    return (
      <div className="py-20 flex flex-col items-center justify-center space-y-3 text-slate-400">
        <div className="w-8 h-8 border-3 border-blue-600 border-t-transparent rounded-full animate-spin" />
        <p className="text-xs font-semibold tracking-wider uppercase text-slate-500">
          Loading Student Command Center Telemetry...
        </p>
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="p-8 bg-white rounded-2xl border border-red-200 text-center text-red-600">
        <AlertTriangle className="w-8 h-8 mx-auto mb-2 text-red-500" />
        <h3 className="font-bold text-base">Unable to connect to student telemetry</h3>
        <p className="text-xs text-slate-500 mt-1">Please ensure your enrollment record is active.</p>
      </div>
    );
  }

  const { attendance_health, academic_pulse, homework_summary, fee_summary } = stats;

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* 1. Live Period "Now & Next" Strip */}
      <div className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 rounded-2xl p-5 text-white shadow-md border border-indigo-900/60 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-start md:items-center gap-3.5">
          <div className="relative mt-0.5 md:mt-0">
            <div className="p-3 bg-indigo-800/60 rounded-xl border border-indigo-700/80">
              <Clock className="w-6 h-6 text-indigo-300" />
            </div>
            {periodState.status === "IN_SESSION" && periodState.now && (
              <span className="absolute -top-1 -right-1 flex h-3.5 w-3.5">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex rounded-full h-3.5 w-3.5 bg-emerald-500 border-2 border-slate-900"></span>
              </span>
            )}
          </div>

          <div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] tracking-wider uppercase font-extrabold px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/30">
                Live Timetable Telemetry
              </span>
              {periodState.status === "IN_SESSION" && periodState.now && (
                <span className="text-[10px] tracking-wider uppercase font-bold text-emerald-400 flex items-center gap-1">
                  ● Period {periodState.now.period_number} Live
                </span>
              )}
            </div>

            <div className="mt-1">
              {periodState.status === "CONCLUDED" ? (
                <div className="text-base font-semibold text-slate-200">
                  Classes Concluded for Today • Well Done!
                </div>
              ) : periodState.status === "BEFORE_CLASSES" ? (
                <div className="text-base font-semibold text-slate-200">
                  Morning Assembly & Classes Starting Shortly
                </div>
              ) : periodState.now ? (
                <div className="text-base font-bold text-white flex items-center gap-2">
                  <span>{periodState.now.subject_name || "Self-Study / Library Period"}</span>
                  <span className="text-xs font-normal text-indigo-300">
                    ({periodState.now.start_time} - {periodState.now.end_time})
                  </span>
                  {periodState.now.teacher_name && (
                    <span className="text-xs text-indigo-200/80 bg-indigo-900/50 px-2 py-0.5 rounded-md">
                      {periodState.now.teacher_name}
                    </span>
                  )}
                </div>
              ) : (
                <div className="text-base font-semibold text-slate-200">
                  Break / Free Period in Progress
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Next Period Pill */}
        <div className="flex items-center gap-3 bg-white/5 border border-white/10 px-4 py-2.5 rounded-xl self-start md:self-auto">
          <div className="text-right">
            <span className="text-[10px] uppercase tracking-wider text-slate-400 block font-semibold">
              Next Up
            </span>
            <span className="text-xs font-bold text-slate-200">
              {periodState.next
                ? `P${periodState.next.period_number}: ${periodState.next.subject_name || "Free Period"}`
                : "No further periods scheduled"}
            </span>
          </div>
          <Link
            href="/student/timetable"
            className="p-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white transition-colors"
            title="View Full Timetable"
          >
            <ChevronRight className="w-4 h-4" />
          </Link>
        </div>
      </div>

      {/* 2. Primary KPI Grid (Attendance Health & Urgent Action Queue) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Attendance Health Gauge Card (5 cols) */}
        <div className="lg:col-span-5 bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-2.5">
                <div
                  className={`p-2.5 rounded-xl ${
                    attendance_health.is_chronic_absentee
                      ? "bg-rose-50 text-rose-600"
                      : "bg-emerald-50 text-emerald-600"
                  }`}
                >
                  <CalendarCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">Attendance Health</h3>
                  <p className="text-xs text-slate-500">Live statutory compliance metric</p>
                </div>
              </div>

              {/* Today's Marking Status Badge */}
              <span
                className={`text-[11px] font-bold px-2.5 py-1 rounded-full border ${
                  attendance_health.today_status === "PRESENT"
                    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                    : attendance_health.today_status === "ABSENT"
                    ? "bg-rose-50 text-rose-700 border-rose-200"
                    : attendance_health.today_status === "LATE"
                    ? "bg-amber-50 text-amber-700 border-amber-200"
                    : attendance_health.today_status === "EXCUSED"
                    ? "bg-blue-50 text-blue-700 border-blue-200"
                    : "bg-slate-100 text-slate-600 border-slate-200"
                }`}
              >
                Today: {attendance_health.today_status.replace("_", " ")}
              </span>
            </div>

            {/* Percentage Bar & Large Figure */}
            <div className="mt-4 p-4 rounded-xl bg-slate-50 border border-slate-100 flex items-center justify-between">
              <div>
                <span className="text-3xl font-extrabold text-slate-900 tracking-tight">
                  {attendance_health.attendance_percentage}%
                </span>
                <span className="text-xs text-slate-500 block font-medium mt-0.5">
                  Statutory Threshold: 75.0%
                </span>
              </div>

              <div className="text-right">
                {attendance_health.is_chronic_absentee ? (
                  <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-rose-100/80 text-rose-800 text-xs font-bold border border-rose-200">
                    <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
                    Chronic Absentee
                  </div>
                ) : (
                  <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-100/80 text-emerald-800 text-xs font-bold border border-emerald-200">
                    <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                    Good Standing
                  </div>
                )}
              </div>
            </div>

            {/* Progress Track */}
            <div className="w-full bg-slate-100 rounded-full h-3 mt-3 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ${
                  attendance_health.is_chronic_absentee ? "bg-rose-500" : "bg-emerald-500"
                }`}
                style={{ width: `${Math.min(100, attendance_health.attendance_percentage)}%` }}
              />
            </div>

            {/* Dynamic Watchlist / Buffer Banner */}
            <div className="mt-4">
              {attendance_health.is_chronic_absentee ? (
                <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200/80 text-xs text-rose-900 flex items-start gap-2.5">
                  <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                  <div>
                    <span className="font-bold block">Academic Watchlist Alert</span>
                    <span>
                      You need{" "}
                      <strong>
                        {attendance_health.recovery_days_needed} consecutive present days
                      </strong>{" "}
                      to restore attendance above the 75% examination threshold.
                    </span>
                  </div>
                </div>
              ) : (
                <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200/80 text-xs text-emerald-900 flex items-start gap-2.5">
                  <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                  <div>
                    <span className="font-bold block">Safe Absence Buffer</span>
                    <span>
                      You can take up to <strong>{attendance_health.safe_buffer_days} day(s)</strong>{" "}
                      of leave without dropping below the 75% attendance threshold.
                    </span>
                  </div>
                </div>
              )}
            </div>

            {/* Session Breakdown Mini Grid */}
            <div className="grid grid-cols-4 gap-2 mt-4 text-center">
              <div className="p-2.5 bg-slate-50 rounded-xl border border-slate-100">
                <span className="text-xs text-slate-500 block">Total</span>
                <span className="text-sm font-bold text-slate-800">
                  {attendance_health.total_sessions}
                </span>
              </div>
              <div className="p-2.5 bg-emerald-50/60 rounded-xl border border-emerald-100">
                <span className="text-xs text-emerald-700 block">Present</span>
                <span className="text-sm font-bold text-emerald-900">
                  {attendance_health.present_count}
                </span>
              </div>
              <div className="p-2.5 bg-rose-50/60 rounded-xl border border-rose-100">
                <span className="text-xs text-rose-700 block">Absent</span>
                <span className="text-sm font-bold text-rose-900">
                  {attendance_health.absent_count}
                </span>
              </div>
              <div className="p-2.5 bg-amber-50/60 rounded-xl border border-amber-100">
                <span className="text-xs text-amber-700 block">Late/Exc</span>
                <span className="text-sm font-bold text-amber-900">
                  {attendance_health.late_count + attendance_health.excused_count}
                </span>
              </div>
            </div>
          </div>

          <div className="mt-5 pt-4 border-t border-slate-100 flex justify-end">
            <Link
              href="/student/attendance"
              className="text-xs font-bold text-blue-600 hover:text-blue-700 flex items-center gap-1 group"
            >
              <span>View Full Attendance Register</span>
              <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
            </Link>
          </div>
        </div>

        {/* 48-Hour Urgent Action Queue (7 cols) */}
        <div className="lg:col-span-7 bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs flex flex-col justify-between">
          <div>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 bg-amber-50 text-amber-600 rounded-xl">
                  <Flame className="w-5 h-5 text-amber-500" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    Urgent Action Queue
                  </h3>
                  <p className="text-xs text-slate-500">
                    Time-sensitive deadlines within 48 hours & alerts
                  </p>
                </div>
              </div>

              {/* Queue Filter Tabs */}
              <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-xl self-start sm:self-auto text-xs font-semibold">
                {(["ALL", "ACADEMIC", "FEES"] as const).map((tab) => (
                  <button
                    key={tab}
                    onClick={() => setActiveQueueFilter(tab)}
                    className={`px-3 py-1 rounded-lg transition-all ${
                      activeQueueFilter === tab
                        ? "bg-white text-slate-900 shadow-2xs font-bold"
                        : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    {tab === "ALL" ? `All (${stats.urgent_action_queue.length})` : tab}
                  </button>
                ))}
              </div>
            </div>

            {/* Queue Item List */}
            <div className="space-y-3 mt-4">
              {filteredQueue.length === 0 ? (
                <div className="py-12 px-4 rounded-xl border border-dashed border-emerald-200 bg-emerald-50/50 text-center flex flex-col items-center justify-center">
                  <div className="w-10 h-10 rounded-full bg-emerald-100 flex items-center justify-center text-emerald-600 mb-2">
                    <CheckCircle2 className="w-6 h-6" />
                  </div>
                  <h4 className="text-sm font-bold text-emerald-900">All caught up!</h4>
                  <p className="text-xs text-emerald-700 mt-0.5">
                    No urgent homework assignments, fee deadlines, or attendance alerts.
                  </p>
                </div>
              ) : (
                filteredQueue.map((item) => (
                  <div
                    key={item.item_id}
                    className={`p-4 rounded-xl border transition-all flex items-start justify-between gap-4 ${
                      item.severity === "CRITICAL"
                        ? "bg-rose-50/70 border-rose-200 text-rose-950"
                        : item.severity === "HIGH"
                        ? "bg-amber-50/70 border-amber-200 text-amber-950"
                        : "bg-blue-50/70 border-blue-200 text-blue-950"
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <div className="mt-0.5">
                        {item.item_type === "HOMEWORK_DUE" && (
                          <div className="p-2 rounded-lg bg-amber-500/10 text-amber-700">
                            <BookOpen className="w-4 h-4" />
                          </div>
                        )}
                        {item.item_type === "FEE_INSTALLMENT_DUE" && (
                          <div className="p-2 rounded-lg bg-rose-500/10 text-rose-700">
                            <CreditCard className="w-4 h-4" />
                          </div>
                        )}
                        {item.item_type === "ATTENDANCE_WATCHLIST" && (
                          <div className="p-2 rounded-lg bg-rose-500/10 text-rose-700">
                            <AlertTriangle className="w-4 h-4" />
                          </div>
                        )}
                      </div>

                      <div>
                        <div className="flex items-center gap-2">
                          <span
                            className={`text-[10px] uppercase tracking-wider font-extrabold px-2 py-0.5 rounded-full ${
                              item.severity === "CRITICAL"
                                ? "bg-rose-200 text-rose-900"
                                : item.severity === "HIGH"
                                ? "bg-amber-200 text-amber-900"
                                : "bg-blue-200 text-blue-900"
                            }`}
                          >
                            {item.severity}
                          </span>
                          {item.due_date && (
                            <span className="text-[11px] font-medium text-slate-500">
                              Due: {item.due_date}
                            </span>
                          )}
                        </div>

                        <h4 className="text-sm font-bold text-slate-900 mt-1">{item.title}</h4>
                        <p className="text-xs text-slate-600 mt-0.5">{item.subtitle}</p>
                      </div>
                    </div>

                    <Link
                      href={item.target_route}
                      className="shrink-0 p-2 rounded-lg bg-white shadow-2xs hover:bg-slate-50 text-slate-700 border border-slate-200/80 transition-colors"
                      title="Take Action"
                    >
                      <ArrowRight className="w-4 h-4" />
                    </Link>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="mt-5 pt-4 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
            <span>
              {homework_summary.due_within_48h_count} homework deadline(s) within 48h
            </span>
            <Link
              href="/student/assignments"
              className="font-bold text-blue-600 hover:text-blue-700 flex items-center gap-1 group"
            >
              <span>View Homework Board</span>
              <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-0.5 transition-transform" />
            </Link>
          </div>
        </div>
      </div>

      {/* 3. Secondary Telemetry Grid (Academic Pulse & Fee Ledgers) */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {/* Card A: Syllabus Completion */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center gap-2.5 mb-3">
            <div className="p-2 bg-indigo-50 text-indigo-600 rounded-xl">
              <GraduationCap className="w-5 h-5" />
            </div>
            <div>
              <span className="text-xs font-bold text-slate-700 block">Curriculum Pulse</span>
              <span className="text-[11px] text-slate-400">
                {academic_pulse.inherited_subjects_count} Inherited Subjects
              </span>
            </div>
          </div>

          <div className="mt-2">
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-extrabold text-slate-900">
                {academic_pulse.syllabus_completion_percentage}%
              </span>
              <span className="text-xs font-semibold text-slate-500">
                {academic_pulse.completed_syllabus_topics}/{academic_pulse.total_syllabus_topics} Topics
              </span>
            </div>

            <div className="w-full bg-slate-100 rounded-full h-2 mt-2 overflow-hidden">
              <div
                className="bg-indigo-600 h-full rounded-full transition-all"
                style={{ width: `${Math.min(100, academic_pulse.syllabus_completion_percentage)}%` }}
              />
            </div>
          </div>
        </div>

        {/* Card B: Latest Assessment Mark */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center gap-2.5 mb-3">
            <div className="p-2 bg-purple-50 text-purple-600 rounded-xl">
              <Award className="w-5 h-5" />
            </div>
            <div>
              <span className="text-xs font-bold text-slate-700 block">Latest Assessment</span>
              <span className="text-[11px] text-slate-400">Term examinations & marks</span>
            </div>
          </div>

          <div className="mt-2">
            {academic_pulse.latest_assessment ? (
              <div>
                <div className="flex items-baseline justify-between">
                  <span className="text-xl font-extrabold text-slate-900">
                    {academic_pulse.latest_assessment.marks_obtained}/
                    {academic_pulse.latest_assessment.max_marks}
                  </span>
                  {academic_pulse.latest_assessment.grade && (
                    <span className="text-xs font-extrabold px-2 py-0.5 rounded-md bg-purple-100 text-purple-800">
                      Grade {academic_pulse.latest_assessment.grade}
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-600 mt-1 truncate">
                  <strong>{academic_pulse.latest_assessment.subject_name}</strong> &bull;{" "}
                  {academic_pulse.latest_assessment.exam_title}
                </div>
              </div>
            ) : (
              <div className="text-xs text-slate-400 py-2">No graded marks recorded yet.</div>
            )}
          </div>
        </div>

        {/* Card C: Homework Status */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center gap-2.5 mb-3">
            <div className="p-2 bg-blue-50 text-blue-600 rounded-xl">
              <BookOpen className="w-5 h-5" />
            </div>
            <div>
              <span className="text-xs font-bold text-slate-700 block">Assignments Board</span>
              <span className="text-[11px] text-slate-400">Active submissions pipeline</span>
            </div>
          </div>

          <div className="mt-2 flex items-center justify-between">
            <div>
              <span className="text-2xl font-extrabold text-slate-900">
                {homework_summary.total_active_assignments}
              </span>
              <span className="text-xs text-slate-500 block">Active Tasks</span>
            </div>

            <div className="text-right">
              <span className="text-sm font-bold text-amber-600 block">
                {homework_summary.due_within_48h_count} Due Soon
              </span>
              {homework_summary.past_due_count > 0 && (
                <span className="text-xs font-semibold text-rose-600">
                  {homework_summary.past_due_count} Overdue
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Card D: Fee Ledger Summary */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs">
          <div className="flex items-center gap-2.5 mb-3">
            <div className="p-2 bg-emerald-50 text-emerald-600 rounded-xl">
              <CreditCard className="w-5 h-5" />
            </div>
            <div>
              <span className="text-xs font-bold text-slate-700 block">Fee Passbook</span>
              <span className="text-[11px] text-slate-400">Installment status</span>
            </div>
          </div>

          <div className="mt-2">
            <div className="flex items-baseline justify-between">
              <span className="text-2xl font-extrabold text-slate-900">
                ₹{fee_summary.pending_balance.toLocaleString("en-IN")}
              </span>
              <span
                className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                  fee_summary.pending_balance === 0
                    ? "bg-emerald-100 text-emerald-800"
                    : fee_summary.overdue_installments_count > 0
                    ? "bg-rose-100 text-rose-800"
                    : "bg-amber-100 text-amber-800"
                }`}
              >
                {fee_summary.pending_balance === 0
                  ? "Settled"
                  : fee_summary.overdue_installments_count > 0
                  ? "Overdue"
                  : "Pending"}
              </span>
            </div>

            <div className="text-xs text-slate-500 mt-1">
              {fee_summary.next_due_date ? (
                <span>Next Due: {fee_summary.next_due_date}</span>
              ) : (
                <span>Zero pending installments</span>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
