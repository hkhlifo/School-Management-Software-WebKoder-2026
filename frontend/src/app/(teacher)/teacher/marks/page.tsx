"use client";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import {
  BarChart3,
  BookOpen,
  Users,
  CheckCircle2,
  AlertCircle,
  Save,
  RotateCcw,
  Sparkles,
  Award,
  Layers,
  ChevronDown,
  UserX,
  TrendingUp,
  Percent,
  Check,
  ShieldAlert,
  GraduationCap,
  Trophy,
  Calendar,
  MessageSquare,
  FileSpreadsheet,
} from "lucide-react";

interface SectionSubjectOption {
  section_id: string;
  section_name: string;
  class_id: string;
  class_name: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  display_label: string;
}

interface AssessmentOption {
  id: string;
  name: string;
}

interface GradeScaleBand {
  grade_letter: string;
  min_percentage: number;
  max_percentage: number;
  grade_point: number;
  remark?: string;
}

interface StudentRow {
  student_id: string;
  roll_number: number | null;
  admission_number: string;
  student_name: string;
  is_absent: boolean;
  marks_obtained: number | null;
  max_marks: number;
  percentage: number | null;
  grade_letter: string | null;
  grade_point: number | null;
  remarks: string | null;
}

interface SheetSummary {
  total_students: number;
  evaluated_count: number;
  absent_count: number;
  class_average_marks: number;
  class_average_percentage: number;
  highest_marks: number;
  lowest_marks: number;
  pass_count: number;
  fail_count: number;
}

// Broadsheet types
interface BroadsheetSubject {
  subject_id: string;
  subject_name: string;
  subject_code: string;
  is_core: boolean;
  assigned_teacher_name: string;
  is_marks_entered: boolean;
}

interface BroadsheetStudent {
  student_id: string;
  enrollment_id: string;
  roll_number: number | null;
  admission_number: string;
  full_name: string;
  attendance_percentage: number;
  subject_scores: Record<
    string,
    {
      marks_obtained: number | null;
      max_marks: number;
      percentage: number | null;
      grade: string | null;
      is_absent: boolean;
      is_recorded: boolean;
    }
  >;
  total_marks_obtained: number;
  total_max_marks: number;
  overall_percentage: number;
  overall_grade: string;
  result_status: string;
  section_rank: number;
  class_teacher_remarks: string;
}

interface BroadsheetSummary {
  total_students: number;
  evaluated_students_count: number;
  section_average_percentage: number;
  highest_percentage: number;
  lowest_percentage: number;
  pass_count: number;
  fail_count: number;
  pass_percentage: number;
  subjects_pending_entry_count: number;
}

interface BroadsheetData {
  section_id: string;
  section_name: string;
  class_id: string;
  class_name: string;
  assessment_name: string;
  academic_session: string;
  subjects: BroadsheetSubject[];
  section_summary: BroadsheetSummary;
  students: BroadsheetStudent[];
}

export default function TeacherMarksPage() {
  const [activeTab, setActiveTab] = useState<"ledger" | "broadsheet">("ledger");

  // Metadata state
  const [loadingMeta, setLoadingMeta] = useState(true);
  const [academicSession, setAcademicSession] = useState<{ id: string; name: string }>({ id: "", name: "" });
  const [options, setOptions] = useState<SectionSubjectOption[]>([]);
  const [assessments, setAssessments] = useState<AssessmentOption[]>([]);
  const [gradeScaleBands, setGradeScaleBands] = useState<GradeScaleBand[]>([]);

  // Ledger state
  const [selectedMapping, setSelectedMapping] = useState<string>("");
  const [selectedAssessment, setSelectedAssessment] = useState<string>("Mid-Term");
  const [maxMarks, setMaxMarks] = useState<number>(100.0);
  const [loadingSheet, setLoadingSheet] = useState(false);
  const [students, setStudents] = useState<StudentRow[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [saveSuccessMsg, setSaveSuccessMsg] = useState<string | null>(null);
  const [saveErrorMsg, setSaveErrorMsg] = useState<string | null>(null);

  // Broadsheet state (MC-T09)
  const [loadingBroadsheet, setLoadingBroadsheet] = useState(false);
  const [broadsheetTerm, setBroadsheetTerm] = useState<string>("Mid-Term");
  const [broadsheetData, setBroadsheetData] = useState<BroadsheetData | null>(null);
  const [broadsheetError, setBroadsheetError] = useState<string | null>(null);
  const [editedRemarks, setEditedRemarks] = useState<Record<string, string>>({});
  const [isSavingRemarks, setIsSavingRemarks] = useState(false);
  const [remarksSuccessMsg, setRemarksSuccessMsg] = useState<string | null>(null);

  // 1. Fetch Metadata
  useEffect(() => {
    async function fetchMetadata() {
      setLoadingMeta(true);
      try {
        const res = await fetch("/api/v1/teacher/marks/metadata");
        if (!res.ok) {
          throw new Error("Failed to load marks entry metadata.");
        }
        const json = await res.json();
        const data = json.data;
        setAcademicSession(data.academic_session || { id: "ay-2026-2027", name: "2026-2027" });
        setOptions(data.sections_and_subjects || []);
        setAssessments(data.assessments || []);
        setGradeScaleBands(data.grade_scale || []);

        if (data.sections_and_subjects && data.sections_and_subjects.length > 0) {
          const first = data.sections_and_subjects[0];
          setSelectedMapping(`${first.section_id}:${first.subject_id}`);
        }
        if (data.assessments && data.assessments.length > 0) {
          setSelectedAssessment(data.assessments[0].id);
          setBroadsheetTerm(data.assessments[0].id);
        }
      } catch (err: unknown) {
        setSaveErrorMsg(err instanceof Error ? err.message : "Error loading metadata.");
      } finally {
        setLoadingMeta(false);
      }
    }
    fetchMetadata();
  }, []);

  // 2. Fetch Ledger Sheet
  const fetchSheet = useCallback(async (mappingKey: string, assessmentKey: string) => {
    if (!mappingKey || !assessmentKey) return;
    const [section_id, subject_id] = mappingKey.split(":");
    if (!section_id || !subject_id) return;

    setLoadingSheet(true);
    setSaveSuccessMsg(null);
    setSaveErrorMsg(null);

    try {
      const url = `/api/v1/teacher/marks/sheet?section_id=${encodeURIComponent(section_id)}&subject_id=${encodeURIComponent(subject_id)}&assessment_name=${encodeURIComponent(assessmentKey)}`;
      const res = await fetch(url);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load marks ledger.");
      }
      const json = await res.json();
      const d = json.data;
      setStudents(d.students || []);
      if (d.max_marks) {
        setMaxMarks(d.max_marks);
      }
    } catch (err: unknown) {
      setSaveErrorMsg(err instanceof Error ? err.message : "Error loading marks sheet.");
      setStudents([]);
    } finally {
      setLoadingSheet(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === "ledger" && selectedMapping && selectedAssessment) {
      fetchSheet(selectedMapping, selectedAssessment);
    }
  }, [activeTab, selectedMapping, selectedAssessment, fetchSheet]);

  // 3. Fetch Broadsheet Data (MC-T09)
  const fetchBroadsheet = useCallback(async (term: string) => {
    setLoadingBroadsheet(true);
    setBroadsheetError(null);
    setRemarksSuccessMsg(null);

    try {
      const url = `/api/v1/teacher/marks/consolidated-broadsheet?assessment_name=${encodeURIComponent(term)}`;
      const res = await fetch(url);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load consolidated section broadsheet.");
      }
      const json = await res.json();
      const d = json.data as BroadsheetData;
      setBroadsheetData(d);

      // Preload remarks
      const initRemarks: Record<string, string> = {};
      for (const s of d.students || []) {
        initRemarks[s.student_id] = s.class_teacher_remarks || "";
      }
      setEditedRemarks(initRemarks);
    } catch (err: unknown) {
      setBroadsheetError(err instanceof Error ? err.message : "Error loading broadsheet.");
      setBroadsheetData(null);
    } finally {
      setLoadingBroadsheet(false);
    }
  }, []);

  useEffect(() => {
    if (activeTab === "broadsheet") {
      fetchBroadsheet(broadsheetTerm);
    }
  }, [activeTab, broadsheetTerm, fetchBroadsheet]);

  // Resolve grade
  const resolveGrade = useCallback(
    (pct: number): { letter: string; point: number } => {
      if (gradeScaleBands && gradeScaleBands.length > 0) {
        for (const band of gradeScaleBands) {
          if (pct >= band.min_percentage && pct <= band.max_percentage) {
            return { letter: band.grade_letter, point: band.grade_point };
          }
        }
      }
      if (pct >= 90) return { letter: "A+", point: 10.0 };
      if (pct >= 80) return { letter: "A", point: 9.0 };
      if (pct >= 70) return { letter: "B+", point: 8.0 };
      if (pct >= 60) return { letter: "B", point: 7.0 };
      if (pct >= 50) return { letter: "C", point: 6.0 };
      if (pct >= 33) return { letter: "D", point: 4.0 };
      return { letter: "F", point: 0.0 };
    },
    [gradeScaleBands]
  );

  const handleMarkChange = (studentId: string, valStr: string) => {
    setSaveSuccessMsg(null);
    setStudents((prev) =>
      prev.map((s) => {
        if (s.student_id !== studentId) return s;
        if (valStr.trim() === "") {
          return {
            ...s,
            marks_obtained: null,
            percentage: null,
            grade_letter: null,
            grade_point: null,
          };
        }
        const val = parseFloat(valStr);
        if (isNaN(val)) return s;
        const clampedVal = Math.max(0, Math.min(val, maxMarks));
        const pct = maxMarks > 0 ? (clampedVal / maxMarks) * 100.0 : 0;
        const { letter, point } = resolveGrade(pct);
        return {
          ...s,
          is_absent: false,
          marks_obtained: clampedVal,
          percentage: Math.round(pct * 100) / 100,
          grade_letter: letter,
          grade_point: point,
        };
      })
    );
  };

  const handleAbsentToggle = (studentId: string) => {
    setSaveSuccessMsg(null);
    setStudents((prev) =>
      prev.map((s) => {
        if (s.student_id !== studentId) return s;
        const nextAbsent = !s.is_absent;
        if (nextAbsent) {
          return {
            ...s,
            is_absent: true,
            marks_obtained: 0,
            percentage: 0,
            grade_letter: "AB",
            grade_point: 0,
          };
        } else {
          return {
            ...s,
            is_absent: false,
            marks_obtained: null,
            percentage: null,
            grade_letter: null,
            grade_point: null,
          };
        }
      })
    );
  };

  const telemetry = useMemo(() => {
    const total = students.length;
    let evaluated = 0;
    let absent = 0;
    let presentEvaluated = 0;
    let totalMarks = 0;
    let highest = 0;
    let lowest = maxMarks;
    let pass = 0;
    let fail = 0;

    for (const s of students) {
      if (s.is_absent) {
        evaluated += 1;
        absent += 1;
      } else if (s.marks_obtained !== null) {
        evaluated += 1;
        presentEvaluated += 1;
        totalMarks += s.marks_obtained;
        if (s.marks_obtained > highest) highest = s.marks_obtained;
        if (s.marks_obtained < lowest) lowest = s.marks_obtained;

        const pct = (s.marks_obtained / maxMarks) * 100.0;
        if (pct >= 33.0) pass += 1;
        else fail += 1;
      }
    }

    const avgMarks = presentEvaluated > 0 ? totalMarks / presentEvaluated : 0;
    const avgPct = maxMarks > 0 ? (avgMarks / maxMarks) * 100.0 : 0;

    return {
      total,
      evaluated,
      absent,
      presentEvaluated,
      avgMarks: Math.round(avgMarks * 10) / 10,
      avgPct: Math.round(avgPct * 10) / 10,
      highest: presentEvaluated > 0 ? highest : 0,
      lowest: presentEvaluated > 0 ? lowest : 0,
      pass,
      fail,
    };
  }, [students, maxMarks]);

  const handleSubmitMarks = async () => {
    if (!selectedMapping || !selectedAssessment) return;
    const [section_id, subject_id] = selectedMapping.split(":");
    if (!section_id || !subject_id) return;

    setIsSubmitting(true);
    setSaveSuccessMsg(null);
    setSaveErrorMsg(null);

    const records = students.map((s) => ({
      student_id: s.student_id,
      marks_obtained: s.marks_obtained,
      is_absent: s.is_absent,
      remarks: s.remarks,
    }));

    try {
      const res = await fetch("/api/v1/teacher/marks/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id,
          subject_id,
          assessment_name: selectedAssessment,
          max_marks: maxMarks,
          records,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to submit marks.");
      }

      const json = await res.json();
      setSaveSuccessMsg(json.message || "Marks ledger successfully published!");
      await fetchSheet(selectedMapping, selectedAssessment);
    } catch (err: unknown) {
      setSaveErrorMsg(err instanceof Error ? err.message : "Error saving marks ledger.");
    } finally {
      setIsSubmitting(false);
    }
  };

  // Save Homeroom Remarks (MC-T09)
  const handleSaveRemarks = async () => {
    if (!broadsheetData) return;
    setIsSavingRemarks(true);
    setRemarksSuccessMsg(null);
    setBroadsheetError(null);

    const remarks_list = Object.entries(editedRemarks).map(([student_id, remarks]) => ({
      student_id,
      remarks,
    }));

    try {
      const res = await fetch("/api/v1/teacher/marks/consolidated-broadsheet/remarks", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: broadsheetData.section_id,
          assessment_name: broadsheetTerm,
          remarks_list,
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to save homeroom remarks.");
      }

      const json = await res.json();
      setRemarksSuccessMsg(json.message || "Homeroom remarks saved successfully!");
      await fetchBroadsheet(broadsheetTerm);
    } catch (err: unknown) {
      setBroadsheetError(err instanceof Error ? err.message : "Error saving remarks.");
    } finally {
      setIsSavingRemarks(false);
    }
  };

  const getGradeBadge = (letter: string | null, isAbsent: boolean) => {
    if (isAbsent || letter === "AB") {
      return (
        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300">
          AB
        </span>
      );
    }
    if (!letter || letter === "-") {
      return <span className="text-slate-400 text-xs font-mono">-</span>;
    }
    if (letter.startsWith("A")) {
      return (
        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-300">
          {letter}
        </span>
      );
    }
    if (letter.startsWith("B")) {
      return (
        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-blue-100 text-blue-800 border border-blue-300">
          {letter}
        </span>
      );
    }
    if (letter.startsWith("C")) {
      return (
        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-indigo-100 text-indigo-800 border border-indigo-300">
          {letter}
        </span>
      );
    }
    if (letter.startsWith("D")) {
      return (
        <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300">
          {letter}
        </span>
      );
    }
    return (
      <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-rose-100 text-rose-800 border border-rose-300">
        {letter}
      </span>
    );
  };

  const getRankBadge = (rank: number) => {
    if (rank === 1) {
      return (
        <span className="px-2 py-0.5 rounded-full text-[11px] font-black bg-amber-400 text-amber-950 flex items-center gap-1 shadow-xs">
          <Trophy className="w-3 h-3 text-amber-900" /> #1
        </span>
      );
    }
    if (rank === 2) {
      return (
        <span className="px-2 py-0.5 rounded-full text-[11px] font-black bg-slate-300 text-slate-800 flex items-center gap-1">
          #2
        </span>
      );
    }
    if (rank === 3) {
      return (
        <span className="px-2 py-0.5 rounded-full text-[11px] font-black bg-amber-700/20 text-amber-900 border border-amber-600/30 flex items-center gap-1">
          #3
        </span>
      );
    }
    return <span className="text-slate-600 font-mono font-bold text-xs">#{rank}</span>;
  };

  if (loadingMeta) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] text-slate-500">
        <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin mb-3" />
        <p className="text-xs font-medium">Loading Subject Allocations & Grade Scales...</p>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Header Banner */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 p-6 bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 rounded-2xl text-white shadow-sm border border-slate-800">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 text-[10px] font-bold uppercase tracking-wider">
              Gate 3 Assessments & Grading
            </span>
            <span className="text-xs text-slate-400 font-mono">
              Session: {academicSession.name}
            </span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight">Assessments & Marks Command</h1>
          <p className="text-xs text-slate-300">
            Subject ledger entry, real-time grading, and class teacher consolidated report cards.
          </p>
        </div>

        {/* Tab Switcher */}
        <div className="flex p-1 bg-slate-800/80 rounded-xl border border-slate-700 text-xs font-semibold">
          <button
            onClick={() => setActiveTab("ledger")}
            className={`px-4 py-2 rounded-lg flex items-center gap-2 transition ${
              activeTab === "ledger"
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-300 hover:text-white"
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5" />
            Subject Marks Ledger
          </button>
          <button
            onClick={() => setActiveTab("broadsheet")}
            className={`px-4 py-2 rounded-lg flex items-center gap-2 transition ${
              activeTab === "broadsheet"
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-300 hover:text-white"
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            Consolidated Broadsheet (Class Teacher)
          </button>
        </div>
      </div>

      {/* =========================================================================
          TAB 1: SUBJECT MARKS LEDGER (MC-T07 & MC-T08)
         ========================================================================= */}
      {activeTab === "ledger" && (
        <div className="space-y-6">
          {/* Notifications */}
          {saveSuccessMsg && (
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs font-medium flex items-center gap-3 shadow-sm animate-in fade-in duration-200">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>{saveSuccessMsg}</span>
            </div>
          )}
          {saveErrorMsg && (
            <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl text-rose-800 text-xs font-medium flex items-center gap-3 shadow-sm">
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
              <span>{saveErrorMsg}</span>
            </div>
          )}

          {/* Control Selector Bar */}
          <div className="p-5 bg-white rounded-2xl border border-slate-200 shadow-sm grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                <BookOpen className="w-3.5 h-3.5 text-indigo-600" />
                Subject & Section
              </label>
              <select
                value={selectedMapping}
                onChange={(e) => setSelectedMapping(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500 transition"
              >
                {options.map((opt) => (
                  <option key={`${opt.section_id}:${opt.subject_id}`} value={`${opt.section_id}:${opt.subject_id}`}>
                    {opt.display_label}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-600" />
                Assessment Term
              </label>
              <select
                value={selectedAssessment}
                onChange={(e) => setSelectedAssessment(e.target.value)}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500 transition"
              >
                {assessments.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-700 flex items-center gap-1.5">
                <Award className="w-3.5 h-3.5 text-indigo-600" />
                Maximum Marks
              </label>
              <input
                type="number"
                min={10}
                max={500}
                value={maxMarks}
                onChange={(e) => {
                  const val = parseFloat(e.target.value) || 100;
                  setMaxMarks(val);
                }}
                className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500 transition"
              />
            </div>
          </div>

          {/* Telemetry KPI Stats Banner */}
          <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
            <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
              <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <Users className="w-3.5 h-3.5 text-indigo-500" /> Evaluated
              </span>
              <div className="flex items-baseline gap-2">
                <span className="text-xl font-bold text-slate-900">{telemetry.evaluated}</span>
                <span className="text-xs text-slate-400">/ {telemetry.total} enrolled</span>
              </div>
              <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                <div
                  className="bg-indigo-600 h-full rounded-full transition-all duration-300"
                  style={{ width: `${telemetry.total > 0 ? (telemetry.evaluated / telemetry.total) * 100 : 0}%` }}
                />
              </div>
            </div>

            <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
              <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <TrendingUp className="w-3.5 h-3.5 text-emerald-500" /> Class Average
              </span>
              <div className="flex items-baseline gap-1.5">
                <span className="text-xl font-bold text-slate-900">{telemetry.avgMarks}</span>
                <span className="text-xs text-slate-500">/ {maxMarks}</span>
                <span className="text-xs font-semibold text-emerald-600 ml-1">({telemetry.avgPct}%)</span>
              </div>
              <p className="text-[10px] text-slate-400">{telemetry.presentEvaluated} present students</p>
            </div>

            <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
              <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <Award className="w-3.5 h-3.5 text-blue-500" /> High / Low
              </span>
              <div className="flex items-center gap-2 text-sm font-bold text-slate-800">
                <span className="text-emerald-700">High: {telemetry.highest}</span>
                <span className="text-slate-300">|</span>
                <span className="text-amber-700">Low: {telemetry.lowest}</span>
              </div>
              <p className="text-[10px] text-slate-400">Present evaluated only</p>
            </div>

            <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
              <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <Check className="w-3.5 h-3.5 text-emerald-500" /> Pass / Fail
              </span>
              <div className="flex items-center gap-2 text-sm font-bold text-slate-800">
                <span className="text-emerald-600">Pass: {telemetry.pass}</span>
                <span className="text-slate-300">|</span>
                <span className="text-rose-600">Fail: {telemetry.fail}</span>
              </div>
              <p className="text-[10px] text-slate-400">&ge; 33% standard threshold</p>
            </div>

            <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
              <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                <UserX className="w-3.5 h-3.5 text-amber-500" /> Absentees
              </span>
              <div className="flex items-baseline gap-2">
                <span className="text-xl font-bold text-amber-600">{telemetry.absent}</span>
                <span className="text-xs text-slate-400">students</span>
              </div>
              <p className="text-[10px] text-slate-400">Marked as AB in ledger</p>
            </div>
          </div>

          {/* Ledger Table */}
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="p-4 bg-slate-50/70 border-b border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-indigo-600" />
                <h2 className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                  Student Marks Ledger ({students.length} Students)
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => fetchSheet(selectedMapping, selectedAssessment)}
                  disabled={loadingSheet}
                  className="px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50 transition flex items-center gap-1.5"
                >
                  <RotateCcw className={`w-3 h-3 ${loadingSheet ? "animate-spin" : ""}`} /> Refresh
                </button>
                <button
                  onClick={handleSubmitMarks}
                  disabled={isSubmitting || loadingSheet || students.length === 0}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm transition"
                >
                  <Save className={`w-3.5 h-3.5 ${isSubmitting ? "animate-spin" : ""}`} />
                  {isSubmitting ? "Publishing..." : "Save Marks"}
                </button>
              </div>
            </div>

            {loadingSheet ? (
              <div className="flex flex-col items-center justify-center p-12 text-slate-500">
                <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin mb-3" />
                <p className="text-xs font-medium">Loading Roster & Existing Marks...</p>
              </div>
            ) : students.length === 0 ? (
              <div className="p-12 text-center text-slate-500 text-xs">
                No active students enrolled in this section.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-600 font-bold border-b border-slate-200 uppercase tracking-wider text-[10px]">
                    <tr>
                      <th className="px-4 py-3 w-16">Roll</th>
                      <th className="px-4 py-3 w-32">Adm No</th>
                      <th className="px-4 py-3">Student Name</th>
                      <th className="px-4 py-3 w-28 text-center">Absent</th>
                      <th className="px-4 py-3 w-36">Marks (/{maxMarks})</th>
                      <th className="px-4 py-3 w-24 text-center">Percentage</th>
                      <th className="px-4 py-3 w-24 text-center">Grade</th>
                      <th className="px-4 py-3 w-20 text-center">Grade Pt</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-medium text-slate-800">
                    {students.map((student, idx) => (
                      <tr
                        key={student.student_id}
                        className={`hover:bg-slate-50/80 transition ${
                          student.is_absent ? "bg-amber-50/30" : ""
                        }`}
                      >
                        <td className="px-4 py-3 font-mono text-slate-500">
                          {student.roll_number ?? idx + 1}
                        </td>
                        <td className="px-4 py-3 font-mono text-slate-600">
                          {student.admission_number}
                        </td>
                        <td className="px-4 py-3">
                          <div className="font-semibold text-slate-900">{student.student_name}</div>
                          <div className="text-[10px] text-slate-400 font-mono">{student.student_id}</div>
                        </td>

                        <td className="px-4 py-3 text-center">
                          <button
                            type="button"
                            onClick={() => handleAbsentToggle(student.student_id)}
                            className={`px-3 py-1 rounded-lg text-[11px] font-bold border transition ${
                              student.is_absent
                                ? "bg-amber-500 text-white border-amber-600 shadow-sm"
                                : "bg-white text-slate-600 border-slate-300 hover:bg-slate-100"
                            }`}
                          >
                            {student.is_absent ? "Absent" : "Present"}
                          </button>
                        </td>

                        <td className="px-4 py-3">
                          <input
                            type="number"
                            min={0}
                            max={maxMarks}
                            step="0.5"
                            disabled={student.is_absent}
                            placeholder={student.is_absent ? "AB" : "Enter marks"}
                            value={
                              student.is_absent
                                ? ""
                                : student.marks_obtained !== null
                                ? student.marks_obtained
                                : ""
                            }
                            onChange={(e) => handleMarkChange(student.student_id, e.target.value)}
                            className={`w-28 px-3 py-1.5 rounded-lg border text-xs font-bold text-slate-900 transition focus:outline-none focus:ring-2 focus:ring-indigo-500 ${
                              student.is_absent
                                ? "bg-slate-100 border-slate-200 text-slate-400 cursor-not-allowed"
                                : "bg-white border-slate-300"
                            }`}
                          />
                        </td>

                        <td className="px-4 py-3 text-center font-mono font-bold text-slate-700">
                          {student.is_absent ? (
                            <span className="text-amber-600">0.0%</span>
                          ) : student.percentage !== null ? (
                            `${student.percentage}%`
                          ) : (
                            <span className="text-slate-400">-</span>
                          )}
                        </td>

                        <td className="px-4 py-3 text-center">
                          {getGradeBadge(student.grade_letter, student.is_absent)}
                        </td>

                        <td className="px-4 py-3 text-center font-mono text-slate-600 font-bold">
                          {student.is_absent ? (
                            <span className="text-amber-600">0.0</span>
                          ) : student.grade_point !== null ? (
                            student.grade_point.toFixed(1)
                          ) : (
                            <span className="text-slate-400">-</span>
                          )}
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

      {/* =========================================================================
          TAB 2: CONSOLIDATED BROADSHEET & REPORT CARD MATRIX (MC-T09)
         ========================================================================= */}
      {activeTab === "broadsheet" && (
        <div className="space-y-6">
          {/* Notifications */}
          {remarksSuccessMsg && (
            <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-800 text-xs font-medium flex items-center gap-3 shadow-sm animate-in fade-in duration-200">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              <span>{remarksSuccessMsg}</span>
            </div>
          )}
          {broadsheetError && (
            <div className="p-5 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800 text-xs flex items-center gap-3 shadow-sm">
              <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0" />
              <div>
                <p className="font-bold text-sm text-rose-900">Broadsheet Access Guard</p>
                <p className="text-xs text-rose-700 mt-0.5">{broadsheetError}</p>
              </div>
            </div>
          )}

          {/* Broadsheet Controls & Section Scope */}
          <div className="p-5 bg-white rounded-2xl border border-slate-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold uppercase tracking-wider">
                  Homeroom Class Teacher Scope
                </span>
                {broadsheetData && (
                  <span className="text-xs font-bold text-slate-800">
                    {broadsheetData.class_name} - {broadsheetData.section_name}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500">
                Consolidated cross-subject broadsheet with standard competition ranking (1, 2, 2, 4) & homeroom remarks.
              </p>
            </div>

            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <label className="text-xs font-bold text-slate-600 whitespace-nowrap">Assessment Term:</label>
                <select
                  value={broadsheetTerm}
                  onChange={(e) => setBroadsheetTerm(e.target.value)}
                  className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                >
                  {assessments.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                  <option value="ALL">All Recorded Assessments (Cumulative)</option>
                </select>
              </div>

              <button
                onClick={() => fetchBroadsheet(broadsheetTerm)}
                disabled={loadingBroadsheet}
                className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold flex items-center gap-1.5 border border-slate-200 transition"
              >
                <RotateCcw className={`w-3.5 h-3.5 ${loadingBroadsheet ? "animate-spin" : ""}`} /> Refresh
              </button>

              <button
                onClick={handleSaveRemarks}
                disabled={isSavingRemarks || loadingBroadsheet || !broadsheetData}
                className="px-4 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm transition"
              >
                <Save className={`w-3.5 h-3.5 ${isSavingRemarks ? "animate-spin" : ""}`} />
                {isSavingRemarks ? "Saving Remarks..." : "Save Homeroom Remarks"}
              </button>
            </div>
          </div>

          {/* Broadsheet KPI Telemetry Banner */}
          {broadsheetData && (
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
              <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <TrendingUp className="w-3.5 h-3.5 text-indigo-500" /> Section Average
                </span>
                <div className="flex items-baseline gap-1.5">
                  <span className="text-xl font-bold text-slate-900">
                    {broadsheetData.section_summary.section_average_percentage}%
                  </span>
                </div>
                <p className="text-[10px] text-slate-400">
                  {broadsheetData.section_summary.evaluated_students_count} evaluated students
                </p>
              </div>

              <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <Trophy className="w-3.5 h-3.5 text-amber-500" /> High / Low
                </span>
                <div className="flex items-center gap-2 text-sm font-bold text-slate-800">
                  <span className="text-emerald-700">
                    High: {broadsheetData.section_summary.highest_percentage}%
                  </span>
                  <span className="text-slate-300">|</span>
                  <span className="text-amber-700">
                    Low: {broadsheetData.section_summary.lowest_percentage}%
                  </span>
                </div>
                <p className="text-[10px] text-slate-400">Section overall range</p>
              </div>

              <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <Check className="w-3.5 h-3.5 text-emerald-500" /> Pass Rate
                </span>
                <div className="flex items-baseline gap-1.5">
                  <span className="text-xl font-bold text-emerald-600">
                    {broadsheetData.section_summary.pass_percentage}%
                  </span>
                  <span className="text-xs text-slate-400">
                    ({broadsheetData.section_summary.pass_count} Passed)
                  </span>
                </div>
                <p className="text-[10px] text-slate-400">
                  {broadsheetData.section_summary.fail_count} Need Improvement
                </p>
              </div>

              <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <BookOpen className="w-3.5 h-3.5 text-blue-500" /> Subjects Mapped
                </span>
                <div className="flex items-baseline gap-1.5">
                  <span className="text-xl font-bold text-slate-900">
                    {broadsheetData.subjects.length}
                  </span>
                  <span className="text-xs text-slate-400">class subjects</span>
                </div>
                <p className="text-[10px] text-slate-400">Inherited from Class</p>
              </div>

              <div className="p-4 bg-white rounded-2xl border border-slate-200 shadow-sm space-y-1">
                <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <Layers className="w-3.5 h-3.5 text-rose-500" /> Pending Entry
                </span>
                <div className="flex items-baseline gap-1.5">
                  <span className="text-xl font-bold text-rose-600">
                    {broadsheetData.section_summary.subjects_pending_entry_count}
                  </span>
                  <span className="text-xs text-slate-400">subjects</span>
                </div>
                <p className="text-[10px] text-slate-400">Marks not yet submitted</p>
              </div>
            </div>
          )}

          {/* Broadsheet Matrix Table */}
          {loadingBroadsheet ? (
            <div className="flex flex-col items-center justify-center p-16 bg-white rounded-2xl border border-slate-200 text-slate-500">
              <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin mb-3" />
              <p className="text-xs font-medium">Consolidating Cross-Subject Marks & Ranks...</p>
            </div>
          ) : !broadsheetData || broadsheetData.students.length === 0 ? (
            <div className="p-12 text-center text-slate-500 text-xs bg-white rounded-2xl border border-slate-200">
              {broadsheetError ? broadsheetError : "No broadsheet records available for this section."}
            </div>
          ) : (
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="p-4 bg-slate-50/70 border-b border-slate-200 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <FileSpreadsheet className="w-4 h-4 text-indigo-600" />
                  <h2 className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                    Consolidated Broadsheet Matrix ({broadsheetData.students.length} Students × {broadsheetData.subjects.length} Subjects)
                  </h2>
                </div>
                <span className="text-[11px] text-slate-500 font-medium">
                  Competition Ranking: Ties receive identical rank (1, 2, 2, 4)
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead className="bg-slate-50 text-slate-700 font-bold border-b border-slate-200 text-[10px] uppercase tracking-wider">
                    <tr>
                      <th className="px-3 py-3 w-16 text-center border-r border-slate-200 sticky left-0 bg-slate-50 z-10">
                        Rank
                      </th>
                      <th className="px-3 py-3 w-12 text-center border-r border-slate-200">
                        Roll
                      </th>
                      <th className="px-3 py-3 w-28 border-r border-slate-200">
                        Adm No
                      </th>
                      <th className="px-4 py-3 min-w-[160px] border-r border-slate-200">
                        Student Name
                      </th>
                      <th className="px-3 py-3 w-20 text-center border-r border-slate-200">
                        Att %
                      </th>

                      {/* Subject Columns */}
                      {broadsheetData.subjects.map((sub) => (
                        <th
                          key={sub.subject_id}
                          className="px-3 py-3 min-w-[120px] text-center border-r border-slate-200"
                        >
                          <div className="font-bold text-slate-900 truncate">{sub.subject_name}</div>
                          <div className="text-[9px] text-slate-400 font-mono flex items-center justify-center gap-1">
                            <span>{sub.subject_code}</span>
                            {sub.is_marks_entered ? (
                              <span className="text-emerald-600 font-bold">✓</span>
                            ) : (
                              <span className="text-amber-500 font-bold">pending</span>
                            )}
                          </div>
                        </th>
                      ))}

                      <th className="px-3 py-3 w-24 text-center border-r border-slate-200">
                        Total
                      </th>
                      <th className="px-3 py-3 w-20 text-center border-r border-slate-200">
                        Agg %
                      </th>
                      <th className="px-3 py-3 w-16 text-center border-r border-slate-200">
                        Grade
                      </th>
                      <th className="px-3 py-3 w-24 text-center border-r border-slate-200">
                        Result
                      </th>
                      <th className="px-4 py-3 min-w-[240px]">
                        Class Teacher Homeroom Remarks
                      </th>
                    </tr>
                  </thead>

                  <tbody className="divide-y divide-slate-100 font-medium text-slate-800">
                    {broadsheetData.students.map((student) => (
                      <tr key={student.student_id} className="hover:bg-slate-50/80 transition">
                        {/* Rank Badge */}
                        <td className="px-3 py-3 text-center border-r border-slate-200 sticky left-0 bg-white z-10">
                          {getRankBadge(student.section_rank)}
                        </td>

                        {/* Roll */}
                        <td className="px-3 py-3 text-center font-mono text-slate-500 border-r border-slate-200">
                          {student.roll_number ?? "-"}
                        </td>

                        {/* Adm No */}
                        <td className="px-3 py-3 font-mono text-slate-600 border-r border-slate-200">
                          {student.admission_number}
                        </td>

                        {/* Full Name */}
                        <td className="px-4 py-3 border-r border-slate-200">
                          <div className="font-bold text-slate-900">{student.full_name}</div>
                        </td>

                        {/* Attendance % */}
                        <td className="px-3 py-3 text-center font-mono border-r border-slate-200">
                          <span
                            className={
                              student.attendance_percentage < 75 ? "text-rose-600 font-bold" : "text-slate-600"
                            }
                          >
                            {student.attendance_percentage}%
                          </span>
                        </td>

                        {/* Subject Scores */}
                        {broadsheetData.subjects.map((sub) => {
                          const sc = student.subject_scores[sub.subject_id];
                          if (!sc || !sc.is_recorded) {
                            return (
                              <td
                                key={sub.subject_id}
                                className="px-3 py-3 text-center text-slate-400 font-mono text-xs border-r border-slate-200"
                              >
                                -
                              </td>
                            );
                          }
                          if (sc.is_absent) {
                            return (
                              <td
                                key={sub.subject_id}
                                className="px-3 py-3 text-center border-r border-slate-200"
                              >
                                <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-amber-100 text-amber-800 border border-amber-300">
                                  AB
                                </span>
                              </td>
                            );
                          }
                          return (
                            <td
                              key={sub.subject_id}
                              className="px-3 py-3 text-center border-r border-slate-200"
                            >
                              <div className="font-mono font-bold text-slate-900">
                                {sc.marks_obtained}
                              </div>
                              <div className="text-[10px] text-slate-400 font-medium">
                                {sc.grade}
                              </div>
                            </td>
                          );
                        })}

                        {/* Total Marks */}
                        <td className="px-3 py-3 text-center font-mono font-bold text-slate-900 border-r border-slate-200">
                          {student.total_marks_obtained}
                          <span className="text-[10px] text-slate-400 font-normal">
                            /{student.total_max_marks}
                          </span>
                        </td>

                        {/* Overall Percentage */}
                        <td className="px-3 py-3 text-center font-mono font-bold text-slate-800 border-r border-slate-200">
                          {student.overall_percentage}%
                        </td>

                        {/* Overall Grade */}
                        <td className="px-3 py-3 text-center border-r border-slate-200">
                          {getGradeBadge(student.overall_grade, false)}
                        </td>

                        {/* Result Status */}
                        <td className="px-3 py-3 text-center border-r border-slate-200">
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider ${
                              student.result_status === "PASS"
                                ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                                : "bg-rose-100 text-rose-800 border border-rose-300"
                            }`}
                          >
                            {student.result_status}
                          </span>
                        </td>

                        {/* Class Teacher Remarks Input */}
                        <td className="px-3 py-2">
                          <input
                            type="text"
                            maxLength={500}
                            placeholder="e.g. Excellent conduct & consistency"
                            value={editedRemarks[student.student_id] ?? ""}
                            onChange={(e) =>
                              setEditedRemarks({
                                ...editedRemarks,
                                [student.student_id]: e.target.value,
                              })
                            }
                            className="w-full px-2.5 py-1 text-xs border border-slate-200 rounded-lg text-slate-800 bg-slate-50/50 focus:bg-white focus:outline-none focus:ring-1 focus:ring-indigo-500 transition"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
