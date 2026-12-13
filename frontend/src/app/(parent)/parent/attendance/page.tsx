"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  CalendarCheck,
  AlertTriangle,
  Clock,
  CheckCircle2,
  XCircle,
  FileText,
  User,
  GraduationCap,
  Calendar,
  ChevronLeft,
  ChevronRight,
  Plus,
  Loader2,
  RefreshCw,
  AlertCircle,
  X,
  Send,
  Ban,
} from "lucide-react";

interface DailyRecord {
  date: string;
  day_of_month: number;
  day_of_week: string;
  status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED" | "UNMARKED";
  section_name?: string | null;
  marked_by_teacher_name?: string | null;
  remarks?: string | null;
}

interface LeaveApp {
  id: string;
  student_id: string;
  start_date: string;
  end_date: string;
  total_days: number;
  leave_type: string;
  reason: string;
  attachment_url?: string | null;
  status: "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED";
  applied_by: "STUDENT" | "PARENT";
  class_teacher_name?: string | null;
  reviewed_by_teacher_name?: string | null;
  reviewer_remarks?: string | null;
  created_at?: string | null;
}

interface AttendanceOverviewData {
  student_id: string;
  student_name: string;
  absence_alerts?: { id: string; message: string; created_at: string }[];
  class_name?: string | null;
  section_name?: string | null;
  class_teacher?: {
    teacher_id: string;
    teacher_name: string;
    email?: string;
  } | null;
  cumulative: {
    total_sessions: number;
    present: number;
    absent: number;
    late: number;
    excused: number;
    attendance_percentage: number;
    chronic_absentee_warning: boolean;
  };
  monthly_stats: {
    month: string;
    month_label: string;
    total_sessions: number;
    present: number;
    absent: number;
    late: number;
    excused: number;
    attendance_percentage: number;
  };
  daily_register_matrix: DailyRecord[];
  leave_applications: LeaveApp[];
}

export default function ParentAttendancePage() {
  const [data, setData] = useState<AttendanceOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Month navigation (YYYY-MM)
  const [selectedMonth, setSelectedMonth] = useState<string>(() => {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    return `${y}-${m}`;
  });

  // Apply Leave Modal State
  const [showApplyModal, setShowApplyModal] = useState(false);
  const [submittingLeave, setSubmittingLeave] = useState(false);
  const [leaveFormError, setLeaveFormError] = useState<string | null>(null);
  const [leaveFormSuccess, setLeaveFormSuccess] = useState<string | null>(null);
  const [cancellingLeaveId, setCancellingLeaveId] = useState<string | null>(null);

  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [leaveType, setLeaveType] = useState("MEDICAL");
  const [reason, setReason] = useState("");
  const [attachmentUrl, setAttachmentUrl] = useState("");

  const fetchData = useCallback(
    async (monthStr: string) => {
      try {
        setLoading(true);
        setError(null);

        let studentId =
          typeof window !== "undefined"
            ? localStorage.getItem("educore_parent_active_ward_id")
            : null;

        if (!studentId) {
          const ctxRes = await fetch("/api/v1/parent/context");
          if (ctxRes.ok) {
            const ctxJson = await ctxRes.json();
            const sid = ctxJson.data?.active_ward_id || ctxJson.active_ward_id;
            if (sid) {
              studentId = sid;
              if (typeof window !== "undefined") {
                localStorage.setItem("educore_parent_active_ward_id", sid);
              }
            }
          }
        }

        if (!studentId) {
          setError("No ward linked to your guardian account.");
          setLoading(false);
          return;
        }

        const res = await fetch(
          `/api/v1/parent/attendance/overview?student_id=${encodeURIComponent(
            studentId
          )}&month=${encodeURIComponent(monthStr)}`
        );

        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || "Failed to load attendance data.");
        }

        const json = await res.json();
        setData(json.data || json);
      } catch (err: any) {
        console.error("Attendance fetch error", err);
        setError(err.message || "An unexpected error occurred.");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    fetchData(selectedMonth);
  }, [selectedMonth, fetchData]);

  const handlePrevMonth = () => {
    const [y, m] = selectedMonth.split("-").map(Number);
    const d = new Date(y, m - 2, 1);
    const newMonth = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    setSelectedMonth(newMonth);
  };

  const handleNextMonth = () => {
    const [y, m] = selectedMonth.split("-").map(Number);
    const d = new Date(y, m, 1);
    const newMonth = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    setSelectedMonth(newMonth);
  };

  const handleApplyLeave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!data?.student_id) return;
    setLeaveFormError(null);
    setLeaveFormSuccess(null);
    setSubmittingLeave(true);

    try {
      const res = await fetch("/api/v1/parent/attendance/leave", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          student_id: data.student_id,
          start_date: startDate,
          end_date: endDate,
          leave_type: leaveType,
          reason,
          attachment_url: attachmentUrl || undefined,
        }),
      });

      const json = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(json.detail || "Failed to submit leave application.");
      }

      setLeaveFormSuccess("Leave application submitted directly to Class Teacher.");
      setStartDate("");
      setEndDate("");
      setReason("");
      setAttachmentUrl("");
      setTimeout(() => {
        setShowApplyModal(false);
        setLeaveFormSuccess(null);
        fetchData(selectedMonth);
      }, 1200);
    } catch (err: any) {
      setLeaveFormError(err.message || "Failed to submit leave application.");
    } finally {
      setSubmittingLeave(false);
    }
  };

  const handleCancelLeave = async (leaveId: string) => {
    if (!confirm("Are you sure you want to cancel this pending leave request?")) return;
    try {
      setCancellingLeaveId(leaveId);
      const res = await fetch(`/api/v1/parent/attendance/leave/${leaveId}/cancel`, {
        method: "PATCH",
      });
      if (!res.ok) {
        const json = await res.json().catch(() => ({}));
        alert(json.detail || "Could not cancel leave request.");
        return;
      }
      fetchData(selectedMonth);
    } catch (err) {
      console.error("Cancel leave error", err);
      alert("Failed to cancel leave request.");
    } finally {
      setCancellingLeaveId(null);
    }
  };

  if (loading && !data) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-slate-500 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
        <p className="text-xs font-semibold">Loading daily register and leave telemetry...</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="max-w-xl mx-auto bg-white rounded-3xl border border-slate-200 p-8 text-center space-y-4 shadow-xs">
        <div className="w-12 h-12 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center mx-auto">
          <AlertCircle className="w-6 h-6" />
        </div>
        <div>
          <h3 className="text-sm font-bold text-slate-800">Attendance Data Unavailable</h3>
          <p className="text-xs text-slate-500 mt-1">{error || "Could not load register."}</p>
        </div>
        <button
          type="button"
          onClick={() => fetchData(selectedMonth)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition cursor-pointer shadow-xs"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const isChronic = data.cumulative.chronic_absentee_warning;

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {Boolean(data.absence_alerts?.length) && (
        <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
          <h2 className="font-semibold">Recent absence alerts</h2>
          <ul className="mt-2 space-y-2">
            {data.absence_alerts?.map((alert) => <li key={alert.id}>{alert.message}</li>)}
          </ul>
        </section>
      )}
      {/* Chronic Absentee Watchlist Crimson Alert Banner */}
      {isChronic && (
        <div className="bg-rose-50 border-2 border-rose-500 rounded-3xl p-5 shadow-sm text-rose-950 flex flex-col sm:flex-row sm:items-center justify-between gap-4 animate-in fade-in slide-in-from-top-2 duration-200">
          <div className="flex items-start gap-3.5">
            <div className="w-10 h-10 rounded-2xl bg-rose-600 text-white flex items-center justify-center shrink-0 shadow-md shadow-rose-600/20">
              <AlertTriangle className="w-5 h-5 animate-pulse" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-extrabold text-rose-900 uppercase tracking-wide">
                  &lt;75.0% Chronic Absentee Watchlist Warning
                </h3>
                <span className="text-[10px] font-black bg-rose-600 text-white px-2 py-0.5 rounded-full">
                  Action Required
                </span>
              </div>
              <p className="text-xs text-rose-800 mt-1 max-w-2xl leading-relaxed">
                {data.student_name}’s cumulative attendance is currently{" "}
                <strong className="font-extrabold underline">
                  {data.cumulative.attendance_percentage}%
                </strong>
                , which falls below the mandatory 75.0% CBSE/State academic threshold. Low attendance
                risks exam disqualification and requires immediate counseling with the Homeroom
                Teacher.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowApplyModal(true)}
            className="px-4 py-2 bg-rose-600 hover:bg-rose-700 text-white rounded-xl text-xs font-bold transition shrink-0 shadow-xs cursor-pointer"
          >
            Submit Medical Leave
          </button>
        </div>
      )}

      {/* Header Banner & Ward Details */}
      <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-emerald-600 text-white flex items-center justify-center font-bold text-lg shadow-md shadow-emerald-500/20">
            <CalendarCheck className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-slate-900">
                {data.student_name}’s Attendance Register
              </h1>
              <span className="text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-200 px-2 py-0.5 rounded-full">
                {data.class_name || "Class"} - {data.section_name || "Sec"}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Live presence register marked daily by homeroom faculty
            </p>
          </div>
        </div>

        {/* Action Controls & Class Teacher */}
        <div className="flex flex-wrap items-center gap-3">
          {data.class_teacher && (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-slate-50 rounded-xl border border-slate-200 text-xs text-slate-600">
              <GraduationCap className="w-3.5 h-3.5 text-slate-400" />
              <span>
                Homeroom:{" "}
                <strong className="text-slate-800">{data.class_teacher.teacher_name}</strong>
              </span>
            </div>
          )}

          <button
            type="button"
            onClick={() => setShowApplyModal(true)}
            className="flex items-center gap-1.5 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition shadow-xs cursor-pointer shadow-emerald-600/20"
          >
            <Plus className="w-4 h-4" />
            <span>Apply for Ward Leave</span>
          </button>
        </div>
      </div>

      {/* Cumulative Attendance KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Cumulative Attendance</span>
          <div className="flex items-baseline gap-2">
            <span
              className={`text-2xl sm:text-3xl font-extrabold ${
                isChronic ? "text-rose-600" : "text-slate-900"
              }`}
            >
              {data.cumulative.attendance_percentage}%
            </span>
            <span
              className={`text-[10px] font-bold px-2 py-0.5 rounded-md ${
                isChronic
                  ? "bg-rose-50 text-rose-700 border border-rose-200"
                  : "bg-emerald-50 text-emerald-700 border border-emerald-200"
              }`}
            >
              {isChronic ? "Chronic Alert" : "In Good Standing"}
            </span>
          </div>
          <p className="text-[11px] text-slate-400">75% mandatory annual threshold</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Sessions Conducted</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {data.cumulative.total_sessions}
            </span>
            <span className="text-[10px] font-semibold text-slate-500">School Days</span>
          </div>
          <p className="text-[11px] text-slate-400">Recorded attendance calls</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Days Present / Late</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-emerald-600">
              {data.cumulative.present + data.cumulative.late + data.cumulative.excused}
            </span>
            {data.cumulative.late > 0 && (
              <span className="text-[10px] font-bold text-amber-700 bg-amber-50 px-1.5 py-0.5 rounded-md border border-amber-200">
                {data.cumulative.late} Late
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">Credited academic presence</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Absences Recorded</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-rose-600">
              {data.cumulative.absent}
            </span>
            {data.cumulative.excused > 0 && (
              <span className="text-[10px] font-bold text-blue-700 bg-blue-50 px-1.5 py-0.5 rounded-md border border-blue-200">
                {data.cumulative.excused} Excused
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">Unexcused missed sessions</p>
        </div>
      </div>

      {/* Monthly Register Matrix */}
      <div className="bg-white rounded-3xl border border-slate-200 shadow-xs overflow-hidden">
        {/* Month Navigation & Stats Header */}
        <div className="p-4 sm:p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/50">
          <div className="flex items-center gap-3">
            <div className="flex items-center bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
              <button
                type="button"
                onClick={handlePrevMonth}
                className="p-2 hover:bg-slate-50 text-slate-600 transition cursor-pointer"
                title="Previous Month"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="px-3 text-xs font-bold text-slate-800">
                {data.monthly_stats.month_label}
              </span>
              <button
                type="button"
                onClick={handleNextMonth}
                className="p-2 hover:bg-slate-50 text-slate-600 transition cursor-pointer"
                title="Next Month"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
            <span className="text-xs font-bold text-slate-600">
              Monthly Presence:{" "}
              <strong className="text-slate-900">{data.monthly_stats.attendance_percentage}%</strong>
            </span>
          </div>

          {/* Legend Badges */}
          <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold">
            <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200">
              Present ({data.monthly_stats.present})
            </span>
            <span className="px-2 py-0.5 rounded-md bg-rose-50 text-rose-700 border border-rose-200">
              Absent ({data.monthly_stats.absent})
            </span>
            <span className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-700 border border-amber-200">
              Late ({data.monthly_stats.late})
            </span>
            <span className="px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 border border-blue-200">
              Excused ({data.monthly_stats.excused})
            </span>
          </div>
        </div>

        {/* Calendar Day Grid */}
        <div className="p-5">
          <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-7 gap-2.5">
            {data.daily_register_matrix.map((day) => {
              const st = day.status;
              let badgeColor = "bg-slate-50 text-slate-400 border-slate-200";
              let label = "Unmarked";

              if (st === "PRESENT") {
                badgeColor = "bg-emerald-50 text-emerald-700 border-emerald-300 ring-1 ring-emerald-500/20";
                label = "Present";
              } else if (st === "ABSENT") {
                badgeColor = "bg-rose-50 text-rose-700 border-rose-300 ring-1 ring-rose-500/20 font-bold";
                label = "Absent";
              } else if (st === "LATE") {
                badgeColor = "bg-amber-50 text-amber-700 border-amber-300 ring-1 ring-amber-500/20";
                label = "Late";
              } else if (st === "EXCUSED") {
                badgeColor = "bg-blue-50 text-blue-700 border-blue-300 ring-1 ring-blue-500/20";
                label = "Excused";
              }

              return (
                <div
                  key={day.date}
                  className={`p-3 rounded-2xl border transition flex flex-col justify-between min-h-[76px] ${badgeColor}`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold font-mono">{day.day_of_month}</span>
                    <span className="text-[9px] font-semibold uppercase">{day.day_of_week.slice(0, 3)}</span>
                  </div>
                  <div className="mt-1">
                    <span className="text-[11px] font-bold block">{label}</span>
                    {day.remarks && (
                      <p className="text-[9px] text-slate-500 truncate mt-0.5" title={day.remarks}>
                        {day.remarks}
                      </p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Ward Leave Applications & Co-ordinated Workflow */}
      <div className="bg-white rounded-3xl border border-slate-200 shadow-xs p-6 space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-slate-100">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center font-bold">
              <FileText className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Ward Leave Applications</h3>
              <p className="text-xs text-slate-500">
                Co-ordinated leave history showing requests filed by Student and Guardian
              </p>
            </div>
          </div>
          <span className="text-xs font-bold px-2.5 py-1 rounded-full bg-slate-100 text-slate-600">
            {data.leave_applications.length} Filed
          </span>
        </div>

        {data.leave_applications.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-slate-200 text-[11px] font-bold text-slate-400 uppercase tracking-wider">
                  <th className="py-2.5 px-3">Date Range</th>
                  <th className="py-2.5 px-3">Category</th>
                  <th className="py-2.5 px-3">Reason</th>
                  <th className="py-2.5 px-3">Applicant</th>
                  <th className="py-2.5 px-3">Reviewer / Homeroom</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.leave_applications.map((leave) => {
                  const isPending = leave.status === "PENDING";
                  const isApproved = leave.status === "APPROVED";
                  const isRejected = leave.status === "REJECTED";
                  const isCancelled = leave.status === "CANCELLED";

                  return (
                    <tr key={leave.id} className="hover:bg-slate-50/50 transition">
                      <td className="py-3 px-3 whitespace-nowrap">
                        <div className="font-bold text-slate-900">
                          {leave.start_date} → {leave.end_date}
                        </div>
                        <span className="text-[10px] text-slate-400 font-mono">
                          {leave.total_days} Day{leave.total_days > 1 ? "s" : ""}
                        </span>
                      </td>

                      <td className="py-3 px-3">
                        <span className="px-2 py-0.5 rounded-md font-bold text-[10px] bg-slate-100 text-slate-700">
                          {leave.leave_type}
                        </span>
                      </td>

                      <td className="py-3 px-3 max-w-xs">
                        <p className="text-slate-800 line-clamp-2">{leave.reason}</p>
                        {leave.reviewer_remarks && (
                          <p className="text-[10px] text-blue-600 mt-0.5">
                            Teacher Remarks: {leave.reviewer_remarks}
                          </p>
                        )}
                      </td>

                      <td className="py-3 px-3">
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            leave.applied_by === "PARENT"
                              ? "bg-purple-50 text-purple-700 border border-purple-200"
                              : "bg-blue-50 text-blue-700 border border-blue-200"
                          }`}
                        >
                          {leave.applied_by === "PARENT" ? "Guardian" : "Student"}
                        </span>
                      </td>

                      <td className="py-3 px-3">
                        <span className="text-slate-700 font-medium">
                          {leave.reviewed_by_teacher_name || leave.class_teacher_name || "Homeroom Teacher"}
                        </span>
                      </td>

                      <td className="py-3 px-3">
                        <span
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-md uppercase tracking-wider ${
                            isApproved
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : isPending
                              ? "bg-amber-50 text-amber-700 border border-amber-200"
                              : isRejected
                              ? "bg-rose-50 text-rose-700 border border-rose-200"
                              : "bg-slate-100 text-slate-500"
                          }`}
                        >
                          {leave.status}
                        </span>
                      </td>

                      <td className="py-3 px-3 text-right">
                        {isPending ? (
                          <button
                            type="button"
                            disabled={cancellingLeaveId === leave.id}
                            onClick={() => handleCancelLeave(leave.id)}
                            className="px-2.5 py-1 text-[11px] font-bold text-rose-600 hover:text-white hover:bg-rose-600 border border-rose-200 rounded-lg transition cursor-pointer disabled:opacity-50"
                          >
                            {cancellingLeaveId === leave.id ? "Cancelling..." : "Cancel"}
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="py-8 text-center text-slate-400 space-y-1">
            <CheckCircle2 className="w-8 h-8 mx-auto text-slate-300 mb-1" />
            <p className="text-xs font-semibold text-slate-600">Zero leave applications filed</p>
            <p className="text-[11px] text-slate-400">All attendance records are currently active.</p>
          </div>
        )}
      </div>

      {/* Apply for Ward Leave Modal */}
      {showApplyModal && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-in fade-in duration-150">
          <div className="bg-white rounded-3xl max-w-lg w-full p-6 space-y-4 shadow-2xl border border-slate-200 animate-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
                  <CalendarCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    Apply for {data.student_name}’s Leave
                  </h3>
                  <p className="text-xs text-slate-400">
                    Routed directly to homeroom faculty for review
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowApplyModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {leaveFormError && (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium">
                {leaveFormError}
              </div>
            )}

            {leaveFormSuccess && (
              <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-bold">
                {leaveFormSuccess}
              </div>
            )}

            <form onSubmit={handleApplyLeave} className="space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 font-bold mb-1">Start Date</label>
                  <input
                    type="date"
                    required
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-bold mb-1">End Date</label>
                  <input
                    type="date"
                    required
                    value={endDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-600 font-bold mb-1">Leave Category</label>
                <select
                  value={leaveType}
                  onChange={(e) => setLeaveType(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                >
                  <option value="MEDICAL">Medical (Doctor Consultation / Illness)</option>
                  <option value="PERSONAL">Personal / Urgent Domestic Affairs</option>
                  <option value="FAMILY_EVENT">Family Event / Function</option>
                  <option value="OTHER">Other Excused Absence</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-600 font-bold mb-1">Reason for Leave</label>
                <textarea
                  rows={3}
                  required
                  placeholder="Detail the reason for your ward's absence..."
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                />
              </div>

              <div>
                <label className="block text-slate-600 font-bold mb-1">
                  Supporting Document Link (Optional)
                </label>
                <input
                  type="url"
                  placeholder="https://docs.google.com/..."
                  value={attachmentUrl}
                  onChange={(e) => setAttachmentUrl(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500"
                />
              </div>

              <div className="pt-2 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowApplyModal(false)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-slate-600 font-bold hover:bg-slate-50 transition cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingLeave}
                  className="px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl font-bold transition flex items-center gap-1.5 cursor-pointer disabled:opacity-50 shadow-xs shadow-emerald-600/20"
                >
                  {submittingLeave ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Submitting...</span>
                    </>
                  ) : (
                    <>
                      <Send className="w-3.5 h-3.5" />
                      <span>Submit Application</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
