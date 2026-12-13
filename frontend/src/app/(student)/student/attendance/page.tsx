"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  CalendarCheck,
  CheckCircle2,
  XCircle,
  Clock,
  AlertCircle,
  AlertTriangle,
  ShieldCheck,
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
  Plus,
  FileText,
  User,
  X,
  Send,
  Trash2,
  HelpCircle,
  Check,
} from "lucide-react";

interface AttendanceOverview {
  student_id: string;
  academic_year_id: string;
  total_sessions: number;
  present_count: number;
  absent_count: number;
  late_count: number;
  excused_count: number;
  attendance_percentage: number;
  is_chronic_absentee: boolean;
  safe_buffer_days: number;
  recovery_days_needed: number;
  monthly_trend: Array<{
    month: string;
    label: string;
    present: number;
    total: number;
    percentage: number;
  }>;
}

interface MatrixDay {
  date: string;
  day_of_month: number;
  day_of_week: string;
  status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED" | "UNMARKED";
  section_id: string | null;
  section_name: string | null;
  marked_by_teacher_name: string | null;
  remarks: string | null;
}

interface AttendanceMatrixResponse {
  year: number;
  month: number;
  month_label: string;
  summary: {
    sessions_conducted: number;
    present: number;
    absent: number;
    late: number;
    excused: number;
    monthly_percentage: number;
  };
  days: MatrixDay[];
}

interface LeaveApplication {
  id: string;
  student_id: string;
  section_id: string;
  start_date: string;
  end_date: string;
  total_days: number;
  leave_category: string;
  reason_text: string;
  attachment_url: string | null;
  status: "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED";
  class_teacher_name: string | null;
  reviewed_by_teacher_name: string | null;
  reviewer_remarks: string | null;
  reviewed_at: string | null;
  created_at: string | null;
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function StudentAttendancePage() {
  const [overview, setOverview] = useState<AttendanceOverview | null>(null);
  const [matrix, setMatrix] = useState<AttendanceMatrixResponse | null>(null);
  const [leaves, setLeaves] = useState<LeaveApplication[]>([]);
  const [classTeacherName, setClassTeacherName] = useState<string | null>(null);

  const [currentYear, setCurrentYear] = useState<number>(new Date().getFullYear());
  const [currentMonth, setCurrentMonth] = useState<number>(new Date().getMonth() + 1);

  const [loading, setLoading] = useState(true);
  const [selectedDayDetail, setSelectedDayDetail] = useState<MatrixDay | null>(null);
  const [isLeaveModalOpen, setIsLeaveModalOpen] = useState(false);

  // Leave Form state
  const [leaveStartDate, setLeaveStartDate] = useState("");
  const [leaveEndDate, setLeaveEndDate] = useState("");
  const [leaveCategory, setLeaveCategory] = useState("MEDICAL");
  const [leaveReason, setLeaveReason] = useState("");
  const [leaveAttachment, setLeaveAttachment] = useState("");
  const [leaveSubmitting, setLeaveSubmitting] = useState(false);
  const [leaveError, setLeaveError] = useState<string | null>(null);

  // Load Overview & Leaves
  const loadOverviewAndLeaves = async () => {
    try {
      const [resOv, resLv] = await Promise.all([
        fetch("/api/v1/student/attendance/overview"),
        fetch("/api/v1/student/attendance/leaves"),
      ]);
      if (resOv.ok) {
        setOverview(await resOv.json());
      }
      if (resLv.ok) {
        const lvData = await resLv.json();
        setLeaves(lvData.leaves || []);
        setClassTeacherName(lvData.class_teacher_name || null);
      }
    } catch (err) {
      console.error("Failed to load attendance overview/leaves", err);
    }
  };

  // Load Matrix for given month/year
  const loadMatrix = async (y: number, m: number) => {
    try {
      const res = await fetch(`/api/v1/student/attendance/matrix?year=${y}&month=${m}`);
      if (res.ok) {
        setMatrix(await res.json());
      }
    } catch (err) {
      console.error("Failed to load monthly attendance matrix", err);
    }
  };

  useEffect(() => {
    async function init() {
      setLoading(true);
      await Promise.all([loadOverviewAndLeaves(), loadMatrix(currentYear, currentMonth)]);
      setLoading(false);
    }
    init();
  }, []);

  const handleMonthChange = (offset: number) => {
    let nextMonth = currentMonth + offset;
    let nextYear = currentYear;
    if (nextMonth > 12) {
      nextMonth = 1;
      nextYear += 1;
    } else if (nextMonth < 1) {
      nextMonth = 12;
      nextYear -= 1;
    }
    setCurrentMonth(nextMonth);
    setCurrentYear(nextYear);
    loadMatrix(nextYear, nextMonth);
  };

  // Calculate inclusive leave days
  const calculatedLeaveDays = useMemo(() => {
    if (!leaveStartDate || !leaveEndDate) return 0;
    const start = new Date(leaveStartDate);
    const end = new Date(leaveEndDate);
    if (end < start) return -1;
    const diffTime = Math.abs(end.getTime() - start.getTime());
    return Math.ceil(diffTime / (1000 * 60 * 60 * 24)) + 1;
  }, [leaveStartDate, leaveEndDate]);

  // Submit Leave Application
  const handleApplyLeave = async (e: React.FormEvent) => {
    e.preventDefault();
    setLeaveError(null);

    if (calculatedLeaveDays <= 0) {
      setLeaveError("End date cannot be earlier than start date.");
      return;
    }
    if (leaveReason.trim().length < 10) {
      setLeaveError("Reason must be at least 10 characters explaining the absence.");
      return;
    }

    setLeaveSubmitting(true);
    try {
      const res = await fetch("/api/v1/student/attendance/leaves", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: jsonBody({
          start_date: leaveStartDate,
          end_date: leaveEndDate,
          leave_category: leaveCategory,
          reason_text: leaveReason.trim(),
          attachment_url: leaveAttachment.trim() || null,
        }),
      });

      const resData = await res.json();
      if (!res.ok) {
        setLeaveError(resData.detail || "Failed to submit leave application.");
        return;
      }

      // Reset and refresh
      setIsLeaveModalOpen(false);
      setLeaveStartDate("");
      setLeaveEndDate("");
      setLeaveReason("");
      setLeaveAttachment("");
      await loadOverviewAndLeaves();
    } catch (err: any) {
      setLeaveError(err.message || "Network error submitting leave request.");
    } finally {
      setLeaveSubmitting(false);
    }
  };

  // Cancel Leave Application
  const handleCancelLeave = async (leaveId: string) => {
    if (!confirm("Are you sure you want to cancel this pending leave request?")) return;
    try {
      const res = await fetch(`/api/v1/student/attendance/leaves/${leaveId}`, {
        method: "DELETE",
      });
      if (res.ok) {
        await loadOverviewAndLeaves();
      } else {
        const err = await res.json();
        alert(err.detail || "Could not cancel leave request.");
      }
    } catch (err) {
      console.error("Cancel leave error", err);
    }
  };

  function jsonBody(obj: any) {
    return JSON.stringify(obj);
  }

  // Pre-calculate Calendar Grid padding
  const calendarPadding = useMemo(() => {
    if (!matrix || matrix.days.length === 0) return 0;
    const firstDate = new Date(`${matrix.year}-${String(matrix.month).padStart(2, "0")}-01`);
    // getDay returns 0 for Sunday, 1 for Monday... We want Mon=0, Sun=6
    const day = firstDate.getDay();
    return day === 0 ? 6 : day - 1;
  }, [matrix]);

  if (loading) {
    return (
      <div className="py-20 flex flex-col items-center justify-center space-y-3 text-slate-400">
        <div className="w-8 h-8 border-3 border-blue-600 border-t-transparent rounded-full animate-spin" />
        <p className="text-xs font-semibold tracking-wider uppercase text-slate-500">
          Loading Attendance Matrix & Leave Ledger...
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Top Banner: Watchlist Alert or Safe Standing */}
      {overview && (
        <>
          {overview.is_chronic_absentee ? (
            <div className="bg-rose-50 border-2 border-rose-200/90 rounded-2xl p-5 text-rose-950 flex items-start gap-4 shadow-2xs">
              <div className="p-3 bg-rose-100 rounded-xl text-rose-600 shrink-0 mt-0.5">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <span className="text-xs uppercase tracking-wider font-extrabold px-2.5 py-0.5 rounded-full bg-rose-200 text-rose-900">
                    Statutory Attendance Warning
                  </span>
                  <span className="text-xs font-bold text-rose-700">
                    Principal & Homeroom Chronic Absentee Watchlist
                  </span>
                </div>
                <h3 className="text-base font-bold text-rose-950">
                  Your attendance is currently {overview.attendance_percentage}% (below mandatory 75.0% threshold)
                </h3>
                <p className="text-xs text-rose-800">
                  You must attend the next <strong>{overview.recovery_days_needed} consecutive sessions</strong> without absence to restore your attendance into good standing and ensure exam eligibility.
                </p>
              </div>
            </div>
          ) : (
            <div className="bg-emerald-50/70 border border-emerald-200/90 rounded-2xl p-4 text-emerald-950 flex items-center justify-between gap-4 shadow-2xs">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-emerald-100 rounded-xl text-emerald-700">
                  <ShieldCheck className="w-5 h-5" />
                </div>
                <div>
                  <span className="text-sm font-bold text-emerald-950 block">
                    Statutory Standing: Compliant ({overview.attendance_percentage}%)
                  </span>
                  <span className="text-xs text-emerald-700">
                    You have a safe buffer of <strong>{overview.safe_buffer_days} absence(s)</strong> before reaching the statutory 75.0% threshold.
                  </span>
                </div>
              </div>

              <button
                onClick={() => setIsLeaveModalOpen(true)}
                className="px-4 py-2 bg-emerald-700 hover:bg-emerald-800 text-white rounded-xl text-xs font-bold transition-colors flex items-center gap-1.5 shadow-2xs cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                <span>Apply for Leave</span>
              </button>
            </div>
          )}
        </>
      )}

      {/* 1. Metric Cards Grid */}
      {overview && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="p-5 bg-white rounded-2xl border border-slate-200/90 shadow-2xs">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              Cumulative Percentage
            </span>
            <div className="mt-2 flex items-baseline justify-between">
              <span
                className={`text-3xl font-extrabold ${
                  overview.is_chronic_absentee ? "text-rose-600" : "text-emerald-600"
                }`}
              >
                {overview.attendance_percentage}%
              </span>
              <span className="text-xs text-slate-400 font-semibold">Mandatory 75%</span>
            </div>
            <div className="w-full bg-slate-100 rounded-full h-2 mt-3 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  overview.is_chronic_absentee ? "bg-rose-500" : "bg-emerald-500"
                }`}
                style={{ width: `${Math.min(100, overview.attendance_percentage)}%` }}
              />
            </div>
          </div>

          <div className="p-5 bg-white rounded-2xl border border-slate-200/90 shadow-2xs">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              Sessions Attended
            </span>
            <div className="mt-2 flex items-baseline justify-between">
              <span className="text-3xl font-extrabold text-slate-900">
                {overview.present_count + overview.late_count + overview.excused_count}
              </span>
              <span className="text-xs text-slate-400 font-semibold">
                /{overview.total_sessions} Total Held
              </span>
            </div>
            <div className="text-[11px] text-slate-500 mt-2 flex items-center gap-2">
              <span className="text-emerald-700 font-bold">{overview.present_count} Present</span>
              <span>&bull;</span>
              <span className="text-amber-700 font-bold">{overview.late_count} Late</span>
              <span>&bull;</span>
              <span className="text-blue-700 font-bold">{overview.excused_count} Excused</span>
            </div>
          </div>

          <div className="p-5 bg-white rounded-2xl border border-slate-200/90 shadow-2xs">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              Unexcused Absences
            </span>
            <div className="mt-2 text-3xl font-extrabold text-rose-600">
              {overview.absent_count}
            </div>
            <p className="text-[11px] text-slate-400 mt-2">
              Marked absent without approved medical or emergency leave
            </p>
          </div>

          <div className="p-5 bg-white rounded-2xl border border-slate-200/90 shadow-2xs">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              {overview.is_chronic_absentee ? "Recovery Days Needed" : "Absence Buffer"}
            </span>
            <div className="mt-2 text-3xl font-extrabold text-slate-900">
              {overview.is_chronic_absentee
                ? `${overview.recovery_days_needed} Days`
                : `${overview.safe_buffer_days} Days`}
            </div>
            <p className="text-[11px] text-slate-500 mt-2">
              {overview.is_chronic_absentee
                ? "Consecutive present days needed to clear watchlist"
                : "Safe absences remaining before falling below 75%"}
            </p>
          </div>
        </div>
      )}

      {/* 2. Monthly Attendance Matrix Calendar */}
      <div className="bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs space-y-4">
        {/* Header & Month Navigator */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-blue-50 text-blue-600 rounded-xl">
              <CalendarIcon className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-lg font-bold text-slate-900">
                {matrix ? matrix.month_label : "Monthly Attendance Matrix"}
              </h3>
              <p className="text-xs text-slate-500">
                Daily roll-call marks recorded by your Section Class Teacher
              </p>
            </div>
          </div>

          {/* Month Switcher Controls */}
          <div className="flex items-center gap-2">
            <div className="flex items-center bg-slate-50 border border-slate-200 rounded-xl p-1">
              <button
                onClick={() => handleMonthChange(-1)}
                className="p-1.5 hover:bg-white rounded-lg text-slate-600 hover:text-slate-900 transition-colors cursor-pointer"
                title="Previous Month"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="px-3 text-xs font-bold text-slate-800">
                {matrix?.month_label || "Current"}
              </span>
              <button
                onClick={() => handleMonthChange(1)}
                className="p-1.5 hover:bg-white rounded-lg text-slate-600 hover:text-slate-900 transition-colors cursor-pointer"
                title="Next Month"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>

            <button
              onClick={() => setIsLeaveModalOpen(true)}
              className="px-3.5 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold transition-colors flex items-center gap-1.5 shadow-2xs cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Apply Leave</span>
            </button>
          </div>
        </div>

        {/* Legend Ribbon */}
        <div className="flex flex-wrap items-center gap-4 text-xs font-semibold text-slate-600 pt-1">
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-emerald-500 inline-block" />
            <span>Present</span>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-rose-500 inline-block" />
            <span>Absent</span>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-amber-500 inline-block" />
            <span>Late</span>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-blue-500 inline-block" />
            <span>Excused Leave</span>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-3 rounded-full bg-slate-200 border border-slate-300 inline-block" />
            <span>Unmarked / Holiday</span>
          </span>
        </div>

        {/* 7-Day Grid Matrix */}
        <div className="border border-slate-200/80 rounded-xl overflow-hidden mt-3">
          {/* Weekday Header */}
          <div className="grid grid-cols-7 bg-slate-50 border-b border-slate-200 text-center py-2 text-[11px] font-extrabold uppercase tracking-wider text-slate-500">
            {WEEKDAYS.map((wd) => (
              <div key={wd}>{wd}</div>
            ))}
          </div>

          {/* Days Grid */}
          <div className="grid grid-cols-7 divide-x divide-y divide-slate-100 bg-white">
            {/* Empty Offset Padding */}
            {Array.from({ length: calendarPadding }).map((_, idx) => (
              <div key={`pad-${idx}`} className="h-16 sm:h-20 bg-slate-50/40 p-2" />
            ))}

            {/* Matrix Days */}
            {matrix?.days.map((day) => {
              const isPresent = day.status === "PRESENT";
              const isAbsent = day.status === "ABSENT";
              const isLate = day.status === "LATE";
              const isExcused = day.status === "EXCUSED";
              const isUnmarked = day.status === "UNMARKED";

              return (
                <div
                  key={day.date}
                  onClick={() => !isUnmarked && setSelectedDayDetail(day)}
                  className={`h-16 sm:h-20 p-2 transition-all flex flex-col justify-between ${
                    isUnmarked
                      ? "bg-white hover:bg-slate-50/60"
                      : "cursor-pointer hover:shadow-xs hover:ring-2 hover:ring-blue-400"
                  } ${
                    isPresent
                      ? "bg-emerald-50/30"
                      : isAbsent
                      ? "bg-rose-50/40"
                      : isLate
                      ? "bg-amber-50/30"
                      : isExcused
                      ? "bg-blue-50/30"
                      : ""
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-700">
                      {day.day_of_month}
                    </span>
                    {!isUnmarked && (
                      <span
                        className={`w-2 h-2 rounded-full ${
                          isPresent
                            ? "bg-emerald-500"
                            : isAbsent
                            ? "bg-rose-500"
                            : isLate
                            ? "bg-amber-500"
                            : "bg-blue-500"
                        }`}
                      />
                    )}
                  </div>

                  <div className="text-center sm:text-left">
                    {isPresent && (
                      <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-emerald-100 text-emerald-800 block truncate">
                        P
                      </span>
                    )}
                    {isAbsent && (
                      <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-rose-100 text-rose-800 block truncate">
                        A
                      </span>
                    )}
                    {isLate && (
                      <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-amber-100 text-amber-800 block truncate">
                        L
                      </span>
                    )}
                    {isExcused && (
                      <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-blue-100 text-blue-800 block truncate">
                        E
                      </span>
                    )}
                    {isUnmarked && (
                      <span className="text-[10px] text-slate-300 block truncate font-medium">
                        —
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Selected Day Detail Popover Card */}
        {selectedDayDetail && (
          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 flex items-start justify-between gap-4 mt-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-slate-900">
                  {selectedDayDetail.date} ({selectedDayDetail.day_of_week})
                </span>
                <span
                  className={`text-[10px] font-extrabold px-2 py-0.5 rounded-full ${
                    selectedDayDetail.status === "PRESENT"
                      ? "bg-emerald-100 text-emerald-800"
                      : selectedDayDetail.status === "ABSENT"
                      ? "bg-rose-100 text-rose-800"
                      : selectedDayDetail.status === "LATE"
                      ? "bg-amber-100 text-amber-800"
                      : "bg-blue-100 text-blue-800"
                  }`}
                >
                  {selectedDayDetail.status}
                </span>
              </div>

              <div className="text-xs text-slate-600 mt-1 space-y-0.5">
                {selectedDayDetail.section_name && (
                  <div>
                    <strong>Recorded for:</strong> {selectedDayDetail.section_name}
                  </div>
                )}
                {selectedDayDetail.marked_by_teacher_name && (
                  <div>
                    <strong>Roll Call Faculty:</strong> {selectedDayDetail.marked_by_teacher_name}
                  </div>
                )}
                {selectedDayDetail.remarks && (
                  <div>
                    <strong>Remarks:</strong> {selectedDayDetail.remarks}
                  </div>
                )}
              </div>
            </div>

            <button
              onClick={() => setSelectedDayDetail(null)}
              className="p-1 text-slate-400 hover:text-slate-600 rounded-lg cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>

      {/* 3. Leave Applications History Table */}
      <div className="bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl">
              <FileText className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">
                Digital Leave Application History
              </h3>
              <p className="text-xs text-slate-500">
                Routed to Homeroom Teacher: {classTeacherName || "Homeroom Allocation Pending"}
              </p>
            </div>
          </div>

          <button
            onClick={() => setIsLeaveModalOpen(true)}
            className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold transition-colors flex items-center gap-1.5 shadow-2xs cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            <span>New Leave Request</span>
          </button>
        </div>

        {leaves.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
            No leave applications submitted for the 2026-2027 academic session.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse min-w-[700px] text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-extrabold uppercase tracking-wider text-slate-500">
                  <th className="py-3 px-4">Leave Window</th>
                  <th className="py-3 px-4">Days</th>
                  <th className="py-3 px-4">Category</th>
                  <th className="py-3 px-4">Reason</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Reviewer Remarks</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {leaves.map((lv) => (
                  <tr key={lv.id} className="hover:bg-slate-50/50 transition-colors">
                    <td className="py-3 px-4 font-bold text-slate-800">
                      {lv.start_date} &rarr; {lv.end_date}
                    </td>
                    <td className="py-3 px-4 font-semibold text-slate-600">
                      {lv.total_days} Day(s)
                    </td>
                    <td className="py-3 px-4">
                      <span className="px-2 py-0.5 rounded-md font-bold text-[10px] bg-slate-100 text-slate-700">
                        {lv.leave_category}
                      </span>
                    </td>
                    <td className="py-3 px-4 max-w-xs truncate text-slate-600" title={lv.reason_text}>
                      {lv.reason_text}
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                          lv.status === "APPROVED"
                            ? "bg-emerald-100 text-emerald-800"
                            : lv.status === "REJECTED"
                            ? "bg-rose-100 text-rose-800"
                            : lv.status === "CANCELLED"
                            ? "bg-slate-100 text-slate-500"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {lv.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-slate-500">
                      {lv.reviewer_remarks || (lv.status === "PENDING" ? "Awaiting review" : "—")}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {lv.status === "PENDING" ? (
                        <button
                          onClick={() => handleCancelLeave(lv.id)}
                          className="px-2.5 py-1 text-rose-600 hover:bg-rose-50 rounded-lg text-xs font-bold border border-rose-200 transition-colors cursor-pointer"
                        >
                          Cancel Request
                        </button>
                      ) : (
                        <span className="text-slate-300 text-xs">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 4. Apply for Leave Modal */}
      {isLeaveModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full border border-slate-200 shadow-xl overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            {/* Modal Header */}
            <div className="p-5 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900">Apply for Student Leave</h3>
                <p className="text-xs text-blue-600 font-semibold mt-0.5">
                  Routing to Class Teacher: {classTeacherName || "Homeroom Allocation Pending"}
                </p>
              </div>
              <button
                onClick={() => setIsLeaveModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Form */}
            <form onSubmit={handleApplyLeave} className="p-5 space-y-4">
              {leaveError && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{leaveError}</span>
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-slate-700 block mb-1">
                    Start Date
                  </label>
                  <input
                    type="date"
                    required
                    value={leaveStartDate}
                    onChange={(e) => setLeaveStartDate(e.target.value)}
                    className="w-full text-xs font-medium px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:bg-white"
                  />
                </div>

                <div>
                  <label className="text-xs font-bold text-slate-700 block mb-1">
                    End Date
                  </label>
                  <input
                    type="date"
                    required
                    value={leaveEndDate}
                    onChange={(e) => setLeaveEndDate(e.target.value)}
                    className="w-full text-xs font-medium px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:bg-white"
                  />
                </div>
              </div>

              {calculatedLeaveDays > 0 && (
                <div className="text-[11px] text-slate-500 font-semibold">
                  Duration: <strong className="text-slate-800">{calculatedLeaveDays} day(s)</strong> inclusive
                </div>
              )}

              <div>
                <label className="text-xs font-bold text-slate-700 block mb-1">
                  Leave Category
                </label>
                <select
                  value={leaveCategory}
                  onChange={(e) => setLeaveCategory(e.target.value)}
                  className="w-full text-xs font-medium px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:bg-white"
                >
                  <option value="MEDICAL">Medical Leave (Fever / Illness / Hospital)</option>
                  <option value="FAMILY_EMERGENCY">Family Emergency / Urgent Personal</option>
                  <option value="SCHOOL_REPRESENTATION">School Representation (Sports / Competitions)</option>
                  <option value="OTHER">Other Reason</option>
                </select>
              </div>

              <div>
                <label className="text-xs font-bold text-slate-700 block mb-1">
                  Detailed Reason <span className="text-slate-400 font-normal">(Min 10 characters)</span>
                </label>
                <textarea
                  required
                  rows={3}
                  value={leaveReason}
                  onChange={(e) => setLeaveReason(e.target.value)}
                  placeholder="Explain reason for absence to homeroom instructor..."
                  className="w-full text-xs font-medium p-3 bg-slate-50 border border-slate-200 rounded-xl focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:bg-white resize-none"
                />
              </div>

              <div>
                <label className="text-xs font-bold text-slate-700 block mb-1">
                  Attachment Link <span className="text-slate-400 font-normal">(Optional Doctor note / certificate URL)</span>
                </label>
                <input
                  type="url"
                  value={leaveAttachment}
                  onChange={(e) => setLeaveAttachment(e.target.value)}
                  placeholder="https://..."
                  className="w-full text-xs font-medium px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl focus:outline-hidden focus:ring-2 focus:ring-blue-500 focus:bg-white"
                />
              </div>

              <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsLeaveModalOpen(false)}
                  className="px-4 py-2 text-xs font-bold text-slate-600 hover:text-slate-900 rounded-xl cursor-pointer"
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  disabled={leaveSubmitting}
                  className="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold transition-all shadow-2xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>{leaveSubmitting ? "Submitting..." : "Submit Application"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
