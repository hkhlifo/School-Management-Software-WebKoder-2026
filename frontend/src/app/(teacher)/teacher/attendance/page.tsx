"use client";

import React, { useState, useEffect, useCallback, useMemo } from "react";
import Link from "next/link";
import { sanitizeCsvCell } from "@/lib/csv";
import {
  Calendar,
  CheckCircle2,
  Clock,
  AlertTriangle,
  Users,
  Award,
  Save,
  RotateCcw,
  Sparkles,
  Phone,
  ShieldAlert,
  ArrowRight,
  BookOpen,
  Loader2,
  ChevronLeft,
  ChevronRight,
  Check,
  Download,
  BarChart3,
  Grid3X3,
  TrendingUp,
  Activity,
  Layers,
  Search,
} from "lucide-react";

interface SectionOption {
  section_id: string;
  class_id: string;
  class_name: string;
  section_name: string;
  is_class_teacher: boolean;
  student_count: number;
}

interface SheetStudent {
  student_id: string;
  enrollment_id: string;
  roll_number: string;
  admission_number: string;
  full_name: string;
  guardian_name: string;
  guardian_phone: string;
  status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED" | null;
  remarks: string;
  overall_attendance_percentage: number;
  is_chronic_absentee: boolean;
}

interface SheetData {
  section_id: string;
  class_id: string;
  class_name: string;
  section_name: string;
  target_date: string;
  academic_session: string;
  is_already_submitted: boolean;
  register_status: string | null;
  register_updated_at: string | null;
  last_updated_at: string | null;
  summary: {
    total_students: number;
    present_count: number;
    absent_count: number;
    late_count: number;
    excused_count: number;
    attendance_percentage: number;
  };
  students: SheetStudent[];
}

interface AnalyticsData {
  section_id: string;
  class_name: string;
  section_name: string;
  is_class_teacher: boolean;
  total_enrolled_students: number;
  total_working_days_recorded: number;
  section_overall_attendance_percentage: number;
  recent_daily_trend: Array<{
    date: string;
    present_count: number;
    absent_count: number;
    late_count: number;
    total_count: number;
    attendance_percentage: number;
  }>;
  chronic_absentee_watchlist: Array<{
    student_id: string;
    roll_number: string;
    admission_number: string;
    full_name: string;
    guardian_name: string;
    guardian_phone: string;
    days_present: number;
    days_absent: number;
    total_days: number;
    attendance_percentage: number;
    deficit_to_75_percent: number;
  }>;
}

interface MonthlyStudent {
  student_id: string;
  roll_number: string;
  admission_number: string;
  full_name: string;
  daily_status: Record<string, "PRESENT" | "ABSENT" | "LATE" | "EXCUSED" | null>;
  month_summary: {
    present: number;
    absent: number;
    late: number;
    excused: number;
    percentage: number;
  };
}

interface MonthlyData {
  section_id: string;
  class_name: string;
  section_name: string;
  year: number;
  month: number;
  days_in_month: string[];
  recorded_dates: string[];
  students: MonthlyStudent[];
}

export default function TeacherAttendancePage() {
  const [activeTab, setActiveTab] = useState<"daily" | "monthly" | "analytics">("daily");

  // Sections Scope
  const [sections, setSections] = useState<SectionOption[]>([]);
  const [selectedSectionId, setSelectedSectionId] = useState<string>("");
  const [loadingSections, setLoadingSections] = useState(true);

  // Tab 1: Daily State
  const [selectedDate, setSelectedDate] = useState<string>(new Date().toISOString().split("T")[0]);
  const [sheet, setSheet] = useState<SheetData | null>(null);
  const [loadingSheet, setLoadingSheet] = useState(false);
  const [sheetError, setSheetError] = useState<string | null>(null);
  const [isNotHomeroom, setIsNotHomeroom] = useState(false);
  const [edits, setEdits] = useState<Record<string, { status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED"; remarks: string }>>({});
  const [isSaving, setIsSaving] = useState(false);
  const [saveSuccessMsg, setSaveSuccessMsg] = useState<string | null>(null);

  // Tab 2: Monthly State
  const [monthlyYear, setMonthlyYear] = useState<number>(new Date().getFullYear());
  const [monthlyMonth, setMonthlyMonth] = useState<number>(new Date().getMonth() + 1);
  const [monthlyData, setMonthlyData] = useState<MonthlyData | null>(null);
  const [loadingMonthly, setLoadingMonthly] = useState(false);
  const [monthlyError, setMonthlyError] = useState<string | null>(null);

  // Tab 3: Analytics State
  const [analyticsData, setAnalyticsData] = useState<AnalyticsData | null>(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);

  // 1. Fetch authorized sections
  useEffect(() => {
    async function fetchSections() {
      setLoadingSections(true);
      try {
        const res = await fetch("/api/v1/teacher/attendance/sections");
        if (res.ok) {
          const json = await res.json();
          const list: SectionOption[] = json.data || [];
          setSections(list);
          if (list.length > 0) {
            // Prefer homeroom section if any
            const homeroom = list.find((s) => s.is_class_teacher);
            setSelectedSectionId(homeroom ? homeroom.section_id : list[0].section_id);
          }
        }
      } catch (err) {
        console.error("Failed to load attendance sections", err);
      } finally {
        setLoadingSections(false);
      }
    }
    fetchSections();
  }, []);

  // 2. Load Daily Sheet
  const loadDailySheet = useCallback(async (sectionId: string, targetDate: string) => {
    if (!sectionId) return;
    setLoadingSheet(true);
    setSheetError(null);
    setIsNotHomeroom(false);
    setSaveSuccessMsg(null);
    try {
      const res = await fetch(`/api/v1/teacher/attendance/sheet?section_id=${encodeURIComponent(sectionId)}&target_date=${encodeURIComponent(targetDate)}`);
      if (res.status === 403) {
        setIsNotHomeroom(true);
        setSheet(null);
        return;
      }
      if (!res.ok) {
        const errJson = await res.json().catch(() => null);
        throw new Error(errJson?.detail || "Failed to load attendance sheet.");
      }
      const json = await res.json();
      const sData: SheetData = json.data;
      setSheet(sData);

      const initialEdits: Record<string, { status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED"; remarks: string }> = {};
      sData.students.forEach((s) => {
        initialEdits[s.student_id] = {
          status: s.status || "PRESENT",
          remarks: s.remarks || "",
        };
      });
      setEdits(initialEdits);
    } catch (err: unknown) {
      setSheetError(err instanceof Error ? err.message : "Error loading attendance sheet.");
    } finally {
      setLoadingSheet(false);
    }
  }, []);

  // 3. Load Monthly Register
  const loadMonthlyRegister = useCallback(async (sectionId: string, year: number, month: number) => {
    if (!sectionId) return;
    setLoadingMonthly(true);
    setMonthlyError(null);
    try {
      const res = await fetch(`/api/v1/teacher/attendance/monthly-register?section_id=${encodeURIComponent(sectionId)}&year=${year}&month=${month}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => null);
        throw new Error(errJson?.detail || "Failed to load monthly register.");
      }
      const json = await res.json();
      setMonthlyData(json.data);
    } catch (err: unknown) {
      setMonthlyError(err instanceof Error ? err.message : "Error loading monthly register.");
    } finally {
      setLoadingMonthly(false);
    }
  }, []);

  // 4. Load Analytics
  const loadAnalytics = useCallback(async (sectionId: string) => {
    if (!sectionId) return;
    setLoadingAnalytics(true);
    setAnalyticsError(null);
    try {
      const res = await fetch(`/api/v1/teacher/attendance/analytics?section_id=${encodeURIComponent(sectionId)}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => null);
        throw new Error(errJson?.detail || "Failed to load attendance analytics.");
      }
      const json = await res.json();
      setAnalyticsData(json.data);
    } catch (err: unknown) {
      setAnalyticsError(err instanceof Error ? err.message : "Error loading analytics.");
    } finally {
      setLoadingAnalytics(false);
    }
  }, []);

  // Trigger loads based on active tab & dependencies
  useEffect(() => {
    if (!selectedSectionId) return;
    if (activeTab === "daily") {
      loadDailySheet(selectedSectionId, selectedDate);
    } else if (activeTab === "monthly") {
      loadMonthlyRegister(selectedSectionId, monthlyYear, monthlyMonth);
    } else if (activeTab === "analytics") {
      loadAnalytics(selectedSectionId);
    }
  }, [activeTab, selectedSectionId, selectedDate, monthlyYear, monthlyMonth, loadDailySheet, loadMonthlyRegister, loadAnalytics]);

  // Daily Handlers
  const setStudentStatus = (studentId: string, status: "PRESENT" | "ABSENT" | "LATE" | "EXCUSED") => {
    setEdits((prev) => ({
      ...prev,
      [studentId]: {
        status,
        remarks: prev[studentId]?.remarks || "",
      },
    }));
  };

  const setStudentRemarks = (studentId: string, remarks: string) => {
    setEdits((prev) => ({
      ...prev,
      [studentId]: {
        status: prev[studentId]?.status || "PRESENT",
        remarks,
      },
    }));
  };

  const handleMarkAllPresent = () => {
    if (!sheet) return;
    setEdits((prev) => {
      const next = { ...prev };
      sheet.students.forEach((s) => {
        next[s.student_id] = {
          status: "PRESENT",
          remarks: next[s.student_id]?.remarks || "",
        };
      });
      return next;
    });
  };

  const liveSummary = useMemo(() => {
    if (!sheet) return null;
    let present = 0;
    let absent = 0;
    let late = 0;
    let excused = 0;

    sheet.students.forEach((s) => {
      const current = edits[s.student_id]?.status || "PRESENT";
      if (current === "PRESENT") present++;
      else if (current === "ABSENT") absent++;
      else if (current === "LATE") late++;
      else if (current === "EXCUSED") excused++;
    });

    const total = sheet.students.length;
    const rate = total > 0 ? Math.round(((present + late * 0.5 + excused) / total) * 1000) / 10 : 0;
    return { total, present, absent, late, excused, rate };
  }, [sheet, edits]);

  const currentSheet = sheet?.section_id === selectedSectionId && sheet.target_date === selectedDate;
  const canEdit = Boolean(currentSheet && !loadingSheet && !isSaving && sheet?.register_status !== "FINALIZED");
  const hasUnsavedChanges = sheet?.students.some((student) => {
    const edit = edits[student.student_id];
    return edit && (
      edit.status !== (student.status || "PRESENT") || edit.remarks !== (student.remarks || "")
    );
  });
  const canFinalize = canEdit && sheet?.register_status === "SUBMITTED" && !hasUnsavedChanges;

  const handleSubmitAttendance = async () => {
    if (!sheet || !canEdit) return;
    setIsSaving(true);
    setSheetError(null);
    setSaveSuccessMsg(null);
    try {
      const payloadRecords = sheet.students.map((s) => ({
        student_id: s.student_id,
        status: edits[s.student_id]?.status || "PRESENT",
        remarks: edits[s.student_id]?.remarks || "",
      }));

      const res = await fetch("/api/v1/teacher/attendance/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: sheet.section_id,
          target_date: selectedDate,
          records: payloadRecords,
        }),
      });

      const resJson = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(resJson?.detail || "Failed to submit attendance register.");
      }

      await loadDailySheet(selectedSectionId, selectedDate);
      setSaveSuccessMsg(resJson?.message || "Attendance saved.");
    } catch (err: unknown) {
      setSheetError(err instanceof Error ? err.message : "Error saving attendance.");
    } finally {
      setIsSaving(false);
    }
  };

  const handleFinalizeAttendance = async () => {
    if (!canFinalize || !sheet?.register_updated_at) return;
    if (!window.confirm("Finalize this saved register? This locks the daily marks and queues in-app alerts for recorded absences.")) return;
    setIsSaving(true);
    setSheetError(null);
    setSaveSuccessMsg(null);
    try {
      const res = await fetch("/api/v1/teacher/attendance/finalize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: sheet.section_id,
          target_date: sheet.target_date,
          register_updated_at: sheet.register_updated_at,
        }),
      });
      const result = await res.json().catch(() => null);
      if (res.status === 409) await loadDailySheet(sheet.section_id, sheet.target_date);
      if (!res.ok) throw new Error(result?.detail || "Could not finalize the register.");
      await loadDailySheet(sheet.section_id, sheet.target_date);
      setSaveSuccessMsg("Attendance finalized.");
    } catch (err: unknown) {
      setSheetError(err instanceof Error ? err.message : "Could not finalize the register.");
    } finally {
      setIsSaving(false);
    }
  };

  // CSV Export for Monthly Matrix
  const exportMonthlyCsv = () => {
    if (!monthlyData || monthlyData.students.length === 0) return;

    const headers = ["Roll No", "Admission No", "Student Name", ...monthlyData.days_in_month.map((d) => d.slice(8)), "Present", "Absent", "Late", "Excused", "Attendance %"];
    const rows = monthlyData.students.map((s) => {
      const dayValues = monthlyData.days_in_month.map((d) => {
        const st = s.daily_status[d];
        if (st === "PRESENT") return "P";
        if (st === "ABSENT") return "A";
        if (st === "LATE") return "L";
        if (st === "EXCUSED") return "E";
        return "-";
      });
      return [
        sanitizeCsvCell(s.roll_number),
        sanitizeCsvCell(s.admission_number),
        sanitizeCsvCell(s.full_name),
        ...dayValues.map((v) => sanitizeCsvCell(v)),
        s.month_summary.present,
        s.month_summary.absent,
        s.month_summary.late,
        s.month_summary.excused,
        sanitizeCsvCell(`${s.month_summary.percentage}%`),
      ].join(",");
    });

    const csvContent = "data:text/csv;charset=utf-8," + [headers.join(","), ...rows].join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `Monthly_Attendance_${monthlyData.class_name}_${monthlyData.section_name}_${monthlyData.year}_${monthlyData.month}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const selectedSectionObj = sections.find((s) => s.section_id === selectedSectionId);

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-4 md:p-6">
      {/* Header & Global Section Switcher */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-2xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-bold uppercase tracking-wider">
              Gate 2 Verified
            </span>
            <span className="text-xs text-slate-500 font-medium">Authoritative Attendance Register</span>
          </div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight">Attendance &amp; Roll-Call Operations</h1>
          <p className="text-xs text-slate-500">
            Daily roll-call registers, monthly matricies, and live &lt; 75% chronic absentee watchlists
          </p>
        </div>

        {/* Global Section Selector */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-indigo-600 shrink-0" />
            <span className="text-xs font-semibold text-slate-700">Section:</span>
          </div>
          <select
            value={selectedSectionId}
            onChange={(e) => setSelectedSectionId(e.target.value)}
            disabled={loadingSections || isSaving || sections.length === 0}
            className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-900 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20"
          >
            {sections.map((sec) => (
              <option key={sec.section_id} value={sec.section_id}>
                {sec.class_name} - {sec.section_name} {sec.is_class_teacher ? "★ (Homeroom)" : "(Subject)"}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Tabs Navigation */}
      <div className="flex border-b border-slate-200 gap-2">
        <button
          onClick={() => setActiveTab("daily")}
          className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition-all ${
            activeTab === "daily"
              ? "border-indigo-600 text-indigo-700 bg-indigo-50/50 rounded-t-lg"
              : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          <Calendar className="w-4 h-4" />
          <span>Daily Roll-Call Register</span>
          {selectedSectionObj?.is_class_teacher && (
            <span className="px-1.5 py-0.5 text-[9px] font-bold rounded-md bg-purple-100 text-purple-700">
              Class Teacher
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab("monthly")}
          className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition-all ${
            activeTab === "monthly"
              ? "border-indigo-600 text-indigo-700 bg-indigo-50/50 rounded-t-lg"
              : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          <Grid3X3 className="w-4 h-4" />
          <span>Monthly Register Matrix</span>
        </button>

        <button
          onClick={() => setActiveTab("analytics")}
          className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition-all ${
            activeTab === "analytics"
              ? "border-indigo-600 text-indigo-700 bg-indigo-50/50 rounded-t-lg"
              : "border-transparent text-slate-600 hover:text-slate-900"
          }`}
        >
          <BarChart3 className="w-4 h-4" />
          <span>Analytics &amp; Chronic Watchlist (&lt; 75%)</span>
        </button>
      </div>

      {/* ========================================================================= */}
      {/* TAB 1: DAILY ROLL-CALL REGISTER (Built in MC-T04)                          */}
      {/* ========================================================================= */}
      {activeTab === "daily" && (
        <div className="space-y-6">
          {/* Non-Homeroom Guard Notice */}
          {isNotHomeroom ? (
            <div className="bg-amber-50 border border-amber-200 rounded-2xl p-6 text-center space-y-3">
              <ShieldAlert className="w-8 h-8 text-amber-600 mx-auto" />
              <h3 className="text-sm font-bold text-slate-900">Homeroom Class Teacher Exclusive</h3>
              <p className="text-xs text-slate-600 max-w-lg mx-auto">
                You are currently allocated as a Subject Faculty for this section. In compliance with WebKoder School ERP policy,
                taking daily roll-call attendance is strictly governed by the section&apos;s designated Class Teacher.
              </p>
              <p className="text-[11px] text-slate-500">
                You can still view the <strong>Monthly Register Matrix</strong> and <strong>Attendance Analytics</strong> using the tabs above.
              </p>
            </div>
          ) : (
            <>
              {/* Controls & Quick Actions */}
              <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs flex flex-wrap items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <div className="flex items-center gap-2">
                    <Clock className="w-4 h-4 text-indigo-600" />
                    <span className="text-xs font-semibold text-slate-700">Date:</span>
                  </div>
                  <input
                    type="date"
                    value={selectedDate}
                    disabled={isSaving}
                    onChange={(e) => setSelectedDate(e.target.value)}
                    className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium text-slate-800 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20"
                  />
                  {sheet?.is_already_submitted && (
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-bold">
                      <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                      {sheet.register_status === "FINALIZED" ? "Finalized" : "Recorded"}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={handleMarkAllPresent}
                    disabled={!canEdit}
                    className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold text-xs rounded-xl flex items-center gap-1.5 transition-colors disabled:opacity-50"
                  >
                    <Check className="w-3.5 h-3.5 text-emerald-600" />
                    <span>Mark All Present</span>
                  </button>
                  <button
                    onClick={handleSubmitAttendance}
                    disabled={!canEdit || !sheet?.students.length}
                    className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white font-bold text-xs rounded-xl shadow-xs flex items-center gap-1.5 transition-colors disabled:opacity-50"
                  >
                    {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                    <span>{sheet?.is_already_submitted ? "Update Daily Register" : "Save Daily Register"}</span>
                  </button>
                  {sheet?.register_status === "SUBMITTED" && (
                    <button
                      type="button"
                      onClick={handleFinalizeAttendance}
                      disabled={!canFinalize}
                      className="rounded-xl border border-indigo-200 px-4 py-1.5 text-xs font-bold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
                    >
                      Finalize Register
                    </button>
                  )}
                </div>
              </div>

              {/* Live KPI Telemetry Banner */}
              {liveSummary && (
                <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                  <div className="bg-white p-3.5 rounded-2xl border border-slate-200 shadow-2xs text-center">
                    <span className="text-[10px] uppercase font-bold text-slate-500 block">Total Enrolled</span>
                    <span className="text-xl font-bold font-mono text-slate-900">{liveSummary.total}</span>
                  </div>
                  <div className="bg-white p-3.5 rounded-2xl border border-slate-200 shadow-2xs text-center">
                    <span className="text-[10px] uppercase font-bold text-emerald-600 block">Present</span>
                    <span className="text-xl font-bold font-mono text-emerald-700">{liveSummary.present}</span>
                  </div>
                  <div className="bg-white p-3.5 rounded-2xl border border-slate-200 shadow-2xs text-center">
                    <span className="text-[10px] uppercase font-bold text-rose-600 block">Absent</span>
                    <span className="text-xl font-bold font-mono text-rose-700">{liveSummary.absent}</span>
                  </div>
                  <div className="bg-white p-3.5 rounded-2xl border border-slate-200 shadow-2xs text-center">
                    <span className="text-[10px] uppercase font-bold text-amber-600 block">Late</span>
                    <span className="text-xl font-bold font-mono text-amber-700">{liveSummary.late}</span>
                  </div>
                  <div className="bg-white p-3.5 rounded-2xl border border-slate-200 shadow-2xs text-center col-span-2 md:col-span-1">
                    <span className="text-[10px] uppercase font-bold text-indigo-600 block">Daily Rate</span>
                    <span className="text-xl font-bold font-mono text-indigo-700">{liveSummary.rate}%</span>
                  </div>
                </div>
              )}

              {/* Status Messages */}
              {saveSuccessMsg && (
                <div className="p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl text-xs flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>{saveSuccessMsg}</span>
                </div>
              )}
              {sheetError && (
                <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
                  <span>{sheetError}</span>
                </div>
              )}

              {/* Daily Table */}
              <div className="bg-white rounded-2xl border border-slate-200 shadow-2xs overflow-hidden">
                {loadingSheet ? (
                  <div className="p-12 text-center text-slate-500 text-xs">
                    <Loader2 className="w-6 h-6 animate-spin text-indigo-600 mx-auto mb-2" />
                    <span>Loading daily roll-call sheet...</span>
                  </div>
                ) : !sheet || sheet.students.length === 0 ? (
                  <div className="p-12 text-center text-slate-400 text-xs">
                    No active students enrolled in this section.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 border-b border-slate-100 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                        <tr>
                          <th className="px-4 py-3 text-center w-12">Roll</th>
                          <th className="px-4 py-3">Student Name</th>
                          <th className="px-4 py-3">Adm No</th>
                          <th className="px-4 py-3 text-center">Status Toggle</th>
                          <th className="px-4 py-3 text-center">Cumulative %</th>
                          <th className="px-4 py-3">Remarks</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 font-medium">
                        {sheet.students.map((st) => {
                          const currentStatus = edits[st.student_id]?.status || "PRESENT";
                          const currentRemarks = edits[st.student_id]?.remarks || "";

                          return (
                            <tr key={st.student_id} className="hover:bg-slate-50/60 transition-colors">
                              <td className="px-4 py-3 text-center font-mono font-bold text-slate-700">
                                {st.roll_number || "-"}
                              </td>
                              <td className="px-4 py-3 font-semibold text-slate-900">
                                <div className="flex items-center gap-2">
                                  <span>{st.full_name}</span>
                                  {st.is_chronic_absentee && (
                                    <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-rose-100 text-rose-700">
                                      &lt; 75%
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="px-4 py-3 font-mono text-[11px] text-slate-500">
                                {st.admission_number}
                              </td>
                              <td className="px-4 py-3 text-center">
                                <div className="inline-flex rounded-lg border border-slate-200 p-0.5 bg-slate-50">
                                  {(["PRESENT", "ABSENT", "LATE", "EXCUSED"] as const).map((code) => {
                                    const isSel = currentStatus === code;
                                    let activeClass = "bg-indigo-600 text-white font-bold";
                                    if (code === "PRESENT") activeClass = "bg-emerald-600 text-white font-bold shadow-xs";
                                    if (code === "ABSENT") activeClass = "bg-rose-600 text-white font-bold shadow-xs";
                                    if (code === "LATE") activeClass = "bg-amber-600 text-white font-bold shadow-xs";
                                    if (code === "EXCUSED") activeClass = "bg-sky-600 text-white font-bold shadow-xs";

                                    return (
                                      <button
                                        key={code}
                                        type="button"
                                        disabled={!canEdit}
                                        onClick={() => setStudentStatus(st.student_id, code)}
                                        className={`px-2.5 py-1 text-[11px] rounded-md transition-all ${
                                          isSel ? activeClass : "text-slate-600 hover:text-slate-900"
                                        }`}
                                      >
                                        {code[0]}
                                      </button>
                                    );
                                  })}
                                </div>
                              </td>
                              <td className="px-4 py-3 text-center">
                                <span
                                  className={`px-2 py-0.5 rounded-full text-[11px] font-mono font-bold ${
                                    st.overall_attendance_percentage < 75
                                      ? "bg-rose-50 text-rose-700 border border-rose-200"
                                      : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                  }`}
                                >
                                  {st.overall_attendance_percentage}%
                                </span>
                              </td>
                              <td className="px-4 py-3">
                                <input
                                  type="text"
                                  placeholder="Optional remark..."
                                  disabled={!canEdit}
                                  maxLength={255}
                                  value={currentRemarks}
                                  onChange={(e) => setStudentRemarks(st.student_id, e.target.value)}
                                  className="w-full px-2.5 py-1 bg-slate-50 border border-slate-200 rounded-lg text-xs text-slate-800 focus:outline-hidden focus:bg-white"
                                />
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: MONTHLY REGISTER GRID MATRIX (MC-T06)                              */}
      {/* ========================================================================= */}
      {activeTab === "monthly" && (
        <div className="space-y-6">
          {/* Month & Year Selectors and CSV Export */}
          <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <Calendar className="w-4 h-4 text-indigo-600" />
                <span className="text-xs font-semibold text-slate-700">Select Month:</span>
              </div>
              <select
                value={monthlyMonth}
                onChange={(e) => setMonthlyMonth(parseInt(e.target.value, 10))}
                className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-900 focus:outline-hidden"
              >
                {[
                  "January", "February", "March", "April", "May", "June",
                  "July", "August", "September", "October", "November", "December",
                ].map((name, idx) => (
                  <option key={idx + 1} value={idx + 1}>
                    {name}
                  </option>
                ))}
              </select>

              <select
                value={monthlyYear}
                onChange={(e) => setMonthlyYear(parseInt(e.target.value, 10))}
                className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-900 focus:outline-hidden"
              >
                {[2025, 2026, 2027, 2028].map((yr) => (
                  <option key={yr} value={yr}>
                    {yr}
                  </option>
                ))}
              </select>
            </div>

            <button
              onClick={exportMonthlyCsv}
              disabled={loadingMonthly || !monthlyData || monthlyData.students.length === 0}
              className="px-3.5 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 font-semibold text-xs rounded-xl flex items-center gap-1.5 transition-colors disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5 text-indigo-600" />
              <span>Export Monthly Register CSV</span>
            </button>
          </div>

          {monthlyError && (
            <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              <span>{monthlyError}</span>
            </div>
          )}

          {/* Matrix Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-2xs overflow-hidden">
            {loadingMonthly ? (
              <div className="p-12 text-center text-slate-500 text-xs">
                <Loader2 className="w-6 h-6 animate-spin text-indigo-600 mx-auto mb-2" />
                <span>Generating monthly register matrix...</span>
              </div>
            ) : !monthlyData || monthlyData.students.length === 0 ? (
              <div className="p-12 text-center text-slate-400 text-xs">
                No active students or records found for this period.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase font-bold text-slate-600">
                    <tr>
                      <th className="sticky left-0 bg-slate-50 px-3 py-3 border-r border-slate-200 text-center w-12 z-10">
                        Roll
                      </th>
                      <th className="sticky left-12 bg-slate-50 px-4 py-3 border-r border-slate-200 min-w-[160px] z-10">
                        Student Name
                      </th>
                      {monthlyData.days_in_month.map((d) => {
                        const dayNum = d.slice(8);
                        const isRecorded = monthlyData.recorded_dates.includes(d);
                        return (
                          <th
                            key={d}
                            className={`px-1.5 py-2 text-center border-r border-slate-200 min-w-[28px] ${
                              isRecorded ? "bg-indigo-50/60 font-bold text-indigo-900" : "text-slate-400"
                            }`}
                          >
                            {dayNum}
                          </th>
                        );
                      })}
                      <th className="px-3 py-3 text-center border-r border-slate-200 bg-emerald-50 text-emerald-800">
                        P
                      </th>
                      <th className="px-3 py-3 text-center border-r border-slate-200 bg-rose-50 text-rose-800">
                        A
                      </th>
                      <th className="px-3 py-3 text-center border-r border-slate-200 bg-amber-50 text-amber-800">
                        L
                      </th>
                      <th className="px-3 py-3 text-center bg-slate-100 text-slate-800 font-bold min-w-[70px]">
                        Month %
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-medium">
                    {monthlyData.students.map((st) => (
                      <tr key={st.student_id} className="hover:bg-slate-50/80 transition-colors">
                        <td className="sticky left-0 bg-white hover:bg-slate-50 px-3 py-2.5 text-center font-mono font-bold text-slate-700 border-r border-slate-200">
                          {st.roll_number || "-"}
                        </td>
                        <td className="sticky left-12 bg-white hover:bg-slate-50 px-4 py-2.5 font-semibold text-slate-900 border-r border-slate-200 truncate max-w-[180px]">
                          {st.full_name}
                        </td>
                        {monthlyData.days_in_month.map((d) => {
                          const status = st.daily_status[d];
                          let badge = "-";
                          let color = "text-slate-300";

                          if (status === "PRESENT") {
                            badge = "P";
                            color = "bg-emerald-100 text-emerald-800 font-bold";
                          } else if (status === "ABSENT") {
                            badge = "A";
                            color = "bg-rose-100 text-rose-800 font-bold";
                          } else if (status === "LATE") {
                            badge = "L";
                            color = "bg-amber-100 text-amber-800 font-bold";
                          } else if (status === "EXCUSED") {
                            badge = "E";
                            color = "bg-sky-100 text-sky-800 font-bold";
                          }

                          return (
                            <td
                              key={d}
                              className="px-1 py-1.5 text-center border-r border-slate-100 text-[10px]"
                            >
                              <span className={`inline-block w-5 h-5 leading-5 rounded text-center ${color}`}>
                                {badge}
                              </span>
                            </td>
                          );
                        })}
                        <td className="px-3 py-2 text-center font-mono font-bold text-emerald-700 border-r border-slate-200 bg-emerald-50/20">
                          {st.month_summary.present}
                        </td>
                        <td className="px-3 py-2 text-center font-mono font-bold text-rose-700 border-r border-slate-200 bg-rose-50/20">
                          {st.month_summary.absent}
                        </td>
                        <td className="px-3 py-2 text-center font-mono font-bold text-amber-700 border-r border-slate-200 bg-amber-50/20">
                          {st.month_summary.late}
                        </td>
                        <td className="px-3 py-2 text-center font-mono font-bold text-slate-900 bg-slate-50">
                          {st.month_summary.percentage}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 3: ATTENDANCE ANALYTICS & CHRONIC WATCHLIST (MC-T05)                  */}
      {/* ========================================================================= */}
      {activeTab === "analytics" && (
        <div className="space-y-6">
          {analyticsError && (
            <div className="p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-xl text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
              <span>{analyticsError}</span>
            </div>
          )}

          {loadingAnalytics ? (
            <div className="p-12 text-center text-slate-500 text-xs">
              <Loader2 className="w-6 h-6 animate-spin text-indigo-600 mx-auto mb-2" />
              <span>Calculating live attendance telemetry...</span>
            </div>
          ) : !analyticsData ? (
            <div className="p-12 text-center text-slate-400 text-xs">
              Attendance telemetry unavailable.
            </div>
          ) : (
            <>
              {/* 4 Top KPI Cards */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-1">
                  <div className="flex items-center justify-between text-slate-500 text-xs font-semibold">
                    <span>Section Average</span>
                    <TrendingUp className="w-4 h-4 text-indigo-600" />
                  </div>
                  <span className="text-2xl font-bold font-mono text-slate-900">
                    {analyticsData.section_overall_attendance_percentage}%
                  </span>
                  <span className="text-[10px] text-slate-500 block">
                    Authoritative aggregate rate
                  </span>
                </div>

                <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-1">
                  <div className="flex items-center justify-between text-slate-500 text-xs font-semibold">
                    <span>Working Days Logged</span>
                    <Calendar className="w-4 h-4 text-blue-600" />
                  </div>
                  <span className="text-2xl font-bold font-mono text-slate-900">
                    {analyticsData.total_working_days_recorded} Days
                  </span>
                  <span className="text-[10px] text-slate-500 block">
                    Active academic calendar days
                  </span>
                </div>

                <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-1">
                  <div className="flex items-center justify-between text-slate-500 text-xs font-semibold">
                    <span>Safe Students (&ge; 75%)</span>
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  </div>
                  <span className="text-2xl font-bold font-mono text-emerald-700">
                    {analyticsData.total_enrolled_students - analyticsData.chronic_absentee_watchlist.length} / {analyticsData.total_enrolled_students}
                  </span>
                  <span className="text-[10px] text-emerald-600 font-medium block">
                    Compliant with attendance policy
                  </span>
                </div>

                <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-1">
                  <div className="flex items-center justify-between text-slate-500 text-xs font-semibold">
                    <span>Chronic Watchlist (&lt; 75%)</span>
                    <AlertTriangle className="w-4 h-4 text-rose-600" />
                  </div>
                  <span className="text-2xl font-bold font-mono text-rose-700">
                    {analyticsData.chronic_absentee_watchlist.length} Students
                  </span>
                  <span className="text-[10px] text-rose-600 font-medium block">
                    Immediate intervention required
                  </span>
                </div>
              </div>

              {/* Recent 7-Day Trend Bar/Table */}
              <div className="bg-white rounded-2xl border border-slate-200 shadow-2xs p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="font-bold text-slate-900 text-sm">Recent Daily Attendance Trend</h3>
                    <p className="text-[11px] text-slate-500">Last 7 logged working days breakdown</p>
                  </div>
                  <span className="text-xs font-semibold text-slate-500">
                    {analyticsData.recent_daily_trend.length} Days Recorded
                  </span>
                </div>

                {analyticsData.recent_daily_trend.length === 0 ? (
                  <p className="text-xs text-slate-400 py-4 text-center">No recent records available.</p>
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-7 gap-2 pt-2">
                    {analyticsData.recent_daily_trend.map((trend) => (
                      <div
                        key={trend.date}
                        className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-center space-y-1.5"
                      >
                        <span className="text-[11px] font-semibold text-slate-600 block">
                          {trend.date.slice(5)}
                        </span>
                        <span
                          className={`text-sm font-bold font-mono ${
                            trend.attendance_percentage < 75 ? "text-rose-600" : "text-emerald-700"
                          }`}
                        >
                          {trend.attendance_percentage}%
                        </span>
                        <div className="text-[10px] text-slate-500 flex justify-between px-1 border-t border-slate-200/60 pt-1">
                          <span className="text-emerald-600 font-bold">{trend.present_count}P</span>
                          <span className="text-rose-600 font-bold">{trend.absent_count}A</span>
                          <span className="text-amber-600 font-bold">{trend.late_count}L</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Chronic Absentee Watchlist Table */}
              <div className="bg-white rounded-2xl border border-rose-200 shadow-2xs overflow-hidden">
                <div className="px-5 py-4 bg-rose-50/60 border-b border-rose-200/80 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <ShieldAlert className="w-5 h-5 text-rose-600" />
                    <div>
                      <h3 className="font-bold text-rose-950 text-sm">Chronic Absentee Watchlist (&lt; 75.0%)</h3>
                      <p className="text-[11px] text-rose-700">
                        Synchronized with Principal Watchlist. Immediate parent communication recommended.
                      </p>
                    </div>
                  </div>
                  <span className="px-2.5 py-0.5 rounded-full bg-rose-200 text-rose-900 font-mono font-bold text-xs">
                    {analyticsData.chronic_absentee_watchlist.length} Flagged
                  </span>
                </div>

                {analyticsData.chronic_absentee_watchlist.length === 0 ? (
                  <div className="p-8 text-center text-slate-500 text-xs">
                    <CheckCircle2 className="w-6 h-6 text-emerald-600 mx-auto mb-1.5" />
                    <span>All students in this section have healthy attendance (&ge; 75%). Zero chronic absentees.</span>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-rose-50/30 border-b border-rose-100 text-[10px] uppercase font-bold text-slate-500">
                        <tr>
                          <th className="px-4 py-3 text-center w-12">Roll</th>
                          <th className="px-4 py-3">Student Name</th>
                          <th className="px-4 py-3">Admission No</th>
                          <th className="px-4 py-3 text-center">Days Present</th>
                          <th className="px-4 py-3 text-center">Attendance %</th>
                          <th className="px-4 py-3 text-center">Recovery Target</th>
                          <th className="px-4 py-3">Guardian Contact</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 font-medium">
                        {analyticsData.chronic_absentee_watchlist.map((st) => (
                          <tr key={st.student_id} className="hover:bg-rose-50/30 transition-colors">
                            <td className="px-4 py-3 text-center font-mono font-bold text-slate-800">
                              {st.roll_number}
                            </td>
                            <td className="px-4 py-3 font-semibold text-slate-900">
                              {st.full_name}
                            </td>
                            <td className="px-4 py-3 font-mono text-slate-500 text-[11px]">
                              {st.admission_number}
                            </td>
                            <td className="px-4 py-3 text-center font-mono">
                              <span className="text-emerald-700 font-bold">{st.days_present}</span> / {st.total_days}
                            </td>
                            <td className="px-4 py-3 text-center font-mono font-bold text-rose-700">
                              <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 border border-rose-200">
                                {st.attendance_percentage}%
                              </span>
                            </td>
                            <td className="px-4 py-3 text-center">
                              <span className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-200 text-[11px] font-bold">
                                +{st.deficit_to_75_percent} consecutive days
                              </span>
                            </td>
                            <td className="px-4 py-3">
                              <div className="space-y-0.5">
                                <span className="text-slate-800 font-semibold block">{st.guardian_name}</span>
                                <span className="text-[11px] font-mono text-slate-500 flex items-center gap-1">
                                  <Phone className="w-3 h-3 text-slate-400" />
                                  {st.guardian_phone}
                                </span>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
