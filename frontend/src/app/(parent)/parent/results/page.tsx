"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  Award,
  Calendar,
  CheckCircle2,
  AlertTriangle,
  FileText,
  Printer,
  ChevronRight,
  TrendingUp,
  TrendingDown,
  User,
  Users,
  Percent,
  X,
  Loader2,
  RefreshCw,
  AlertCircle,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface SubjectResult {
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
  teacher_name?: string | null;
  marks_obtained: number;
  max_marks: number;
  percentage: number;
  grade: string;
  grade_point?: number | null;
  pass_status: string;
  remarks?: string | null;
}

interface TermOption {
  term_id: string;
  term_name: string;
  is_active: boolean;
}

interface ResultsData {
  student_id: string;
  student_name: string;
  admission_number: string;
  roll_number?: string | null;
  class_name: string;
  section_name?: string | null;
  session_name: string;
  term_id: string;
  term_name: string;
  available_terms: TermOption[];
  grade_scale: {
    scale_name?: string | null;
    bands: Array<{
      grade: string;
      min_percentage: number;
      max_percentage: number;
      grade_point?: number | null;
    }>;
  };
  overall_summary: {
    total_inherited_subjects: number;
    evaluated_subjects_count: number;
    is_evaluation_complete: boolean;
    total_marks_obtained: number;
    total_max_marks: number;
    overall_percentage: number;
    overall_grade: string;
    pass_status: string;
    section_rank?: number | null;
    raw_rank?: number | null;
    total_students_in_section: number;
    section_average_percentage: number;
    delta_from_section_average: number;
    homeroom_remarks?: {
      teacher_name?: string | null;
      remarks: string;
      conduct_grade?: string | null;
      parent_acknowledged: boolean;
      parent_acknowledged_at?: string | null;
    } | null;
  };
  subject_results: SubjectResult[];
}

interface ReportCardPayload {
  school_profile?: SchoolProfile | null;
  school_header: {
    school_name: string;
    affiliation_number: string;
    school_code?: string | null;
    logo_url?: string | null;
  };
  student_demographics: {
    student_id: string;
    student_name: string;
    admission_number: string;
    roll_number?: string | null;
    class_name: string;
    section_name?: string | null;
    academic_year: string;
    date_of_birth?: string | null;
    gender?: string | null;
  };
  attendance_summary: {
    total_working_days: number;
    days_present: number;
    attendance_percentage: number;
    is_chronic_absentee: boolean;
  };
  academic_performance: {
    term_name: string;
    is_evaluation_complete: boolean;
    total_marks_obtained: number;
    total_max_marks: number;
    percentage: number;
    grade: string;
    pass_status: string;
    competition_rank?: number | null;
    total_students: number;
    subject_breakdown: Array<{
      subject_name: string;
      subject_code?: string | null;
      marks_obtained: number;
      max_marks: number;
      percentage: number;
      grade: string;
      pass_status: string;
    }>;
  };
  homeroom_remarks?: {
    teacher_name?: string | null;
    remarks: string;
    conduct_grade?: string | null;
    parent_acknowledged: boolean;
  } | null;
  parent_acknowledgment_status: {
    is_acknowledged: boolean;
    acknowledged_at?: string | null;
  };
}

export default function ParentResultsPage() {
  const [data, setData] = useState<ResultsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedTerm, setSelectedTerm] = useState<string>("");

  // Report Card Modal
  const [showReportCardModal, setShowReportCardModal] = useState(false);
  const [reportCardData, setReportCardData] = useState<ReportCardPayload | null>(null);
  const [reportCardLoading, setReportCardLoading] = useState(false);

  const fetchResults = useCallback(async (termId?: string) => {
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

      let url = `/api/v1/parent/results/overview?student_id=${encodeURIComponent(studentId)}`;
      if (termId) {
        url += `&term_id=${encodeURIComponent(termId)}`;
      }

      const res = await fetch(url);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Failed to fetch results (HTTP ${res.status})`);
      }

      const json = await res.json();
      const resultsData = json.data || json;
      setData(resultsData);
      if (!termId && resultsData.term_id) {
        setSelectedTerm(resultsData.term_id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load examination results.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchResults();
  }, [fetchResults]);

  const handleTermChange = (newTermId: string) => {
    setSelectedTerm(newTermId);
    fetchResults(newTermId);
  };

  const handleOpenReportCard = async () => {
    if (!data?.student_id) return;
    try {
      setReportCardLoading(true);
      setShowReportCardModal(true);
      const url = `/api/v1/parent/results/report-card?student_id=${encodeURIComponent(
        data.student_id
      )}${selectedTerm ? `&term_id=${encodeURIComponent(selectedTerm)}` : ""}`;
      const res = await fetch(url);
      if (!res.ok) {
        throw new Error("Failed to load official report card");
      }
      const json = await res.json();
      setReportCardData(json.report_card || json);
    } catch (err) {
      console.error(err);
    } finally {
      setReportCardLoading(false);
    }
  };

  const handlePrint = () => {
    window.print();
  };

  if (loading && !data) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[450px] space-y-3">
        <Loader2 className="w-8 h-8 text-emerald-600 animate-spin" />
        <p className="text-xs text-slate-500 font-medium tracking-wide">
          Calculating grades, standard competition rankings & peer deltas...
        </p>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="p-8 bg-rose-50 border border-rose-200 rounded-3xl text-center space-y-3 max-w-lg mx-auto my-12">
        <AlertCircle className="w-8 h-8 text-rose-500 mx-auto" />
        <h3 className="text-sm font-bold text-rose-900">Unable to Load Examination Results</h3>
        <p className="text-xs text-rose-600 leading-relaxed">{error}</p>
        <button
          onClick={() => fetchResults(selectedTerm)}
          className="px-4 py-2 bg-rose-600 text-white text-xs font-semibold rounded-xl hover:bg-rose-700 transition"
        >
          Try Again
        </button>
      </div>
    );
  }

  const summary = data?.overall_summary;
  const isComplete = summary?.is_evaluation_complete;

  return (
    <div className="space-y-6 max-w-6xl mx-auto pb-12">
      {/* Header & Term Switcher */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-emerald-50 text-emerald-600 flex items-center justify-center border border-emerald-100 shadow-sm">
            <Award className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-bold text-slate-900">Examinations & Scorecards</h1>
              <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
                {data?.class_name} {data?.section_name ? `• Sec ${data.section_name}` : ""}
              </span>
            </div>
            <p className="text-xs text-slate-500 font-medium">
              Ward: <span className="font-semibold text-slate-700">{data?.student_name}</span> (Adm #
              {data?.admission_number}) • {data?.session_name}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Term Switcher */}
          {data?.available_terms && data.available_terms.length > 1 && (
            <div className="flex items-center bg-slate-100 p-1 rounded-2xl border border-slate-200">
              {data.available_terms.map((t) => (
                <button
                  key={t.term_id}
                  onClick={() => handleTermChange(t.term_id)}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold transition ${
                    (selectedTerm || data.term_id) === t.term_id
                      ? "bg-white text-emerald-700 shadow-sm"
                      : "text-slate-500 hover:text-slate-900"
                  }`}
                >
                  {t.term_name}
                </button>
              ))}
            </div>
          )}

          {/* Printable Report Card Button */}
          <button
            onClick={handleOpenReportCard}
            className="flex items-center gap-1.5 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-2xl text-xs font-bold transition shadow-sm"
          >
            <Printer className="w-4 h-4" />
            <span>Official Report Card</span>
          </button>
        </div>
      </div>

      {/* Partial Grading Guard Alert */}
      {!isComplete && (
        <div className="p-4 bg-amber-50 border border-amber-200 rounded-3xl flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
          <div className="text-xs text-amber-900 space-y-0.5">
            <p className="font-bold">Evaluation In Progress — Partial Results Displayed</p>
            <p className="text-amber-700">
              {summary?.evaluated_subjects_count} of {summary?.total_inherited_subjects} subjects
              evaluated. To prevent premature misleading metrics, official competition ranking is
              withheld until all subjects are marked.
            </p>
          </div>
        </div>
      )}

      {/* KPI Command Matrix */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {/* Cumulative Percentage & Grade */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Cumulative Score
            </span>
            <span
              className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                summary?.pass_status === "PASS"
                  ? "bg-emerald-100 text-emerald-800"
                  : summary?.pass_status === "FAIL"
                  ? "bg-rose-100 text-rose-800"
                  : "bg-amber-100 text-amber-800"
              }`}
            >
              {summary?.pass_status || "PENDING"}
            </span>
          </div>
          <div className="my-2">
            <div className="flex items-baseline gap-1.5">
              <span className="text-2xl font-black text-slate-900">
                {summary?.overall_percentage ?? 0}%
              </span>
              <span className="text-sm font-bold text-emerald-600">
                Grade {summary?.overall_grade || "—"}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 mt-1">
              {summary?.total_marks_obtained ?? 0} / {summary?.total_max_marks ?? 0} total marks
            </p>
          </div>
        </div>

        {/* Section Competition Ranking */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Section Rank
            </span>
            <Sparkles className="w-4 h-4 text-amber-500" />
          </div>
          <div className="my-2">
            {isComplete && summary?.section_rank ? (
              <div>
                <div className="flex items-baseline gap-1">
                  <span className="text-2xl font-black text-slate-900">
                    #{summary.section_rank}
                  </span>
                  <span className="text-xs font-semibold text-slate-400">
                    of {summary.total_students_in_section} students
                  </span>
                </div>
                <p className="text-[11px] text-emerald-600 font-medium mt-1">
                  Standard Competition Ranking (1, 2, 2, 4)
                </p>
              </div>
            ) : (
              <div>
                <span className="text-lg font-bold text-slate-400">Withheld</span>
                <p className="text-[11px] text-amber-600 mt-1 font-medium">Pending all subjects</p>
              </div>
            )}
          </div>
        </div>

        {/* Class Cohort Average */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Section Average
            </span>
            <Users className="w-4 h-4 text-slate-400" />
          </div>
          <div className="my-2">
            <span className="text-2xl font-black text-slate-900">
              {summary?.section_average_percentage ?? 0}%
            </span>
            <p className="text-[11px] text-slate-400 mt-1">
              Cohort size: {summary?.total_students_in_section ?? 0} peers
            </p>
          </div>
        </div>

        {/* Delta from Section Average */}
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Peer Comparison
            </span>
            {(summary?.delta_from_section_average ?? 0) >= 0 ? (
              <TrendingUp className="w-4 h-4 text-emerald-500" />
            ) : (
              <TrendingDown className="w-4 h-4 text-rose-500" />
            )}
          </div>
          <div className="my-2">
            <div className="flex items-baseline gap-1">
              <span
                className={`text-2xl font-black ${
                  (summary?.delta_from_section_average ?? 0) >= 0
                    ? "text-emerald-600"
                    : "text-rose-600"
                }`}
              >
                {(summary?.delta_from_section_average ?? 0) > 0 ? "+" : ""}
                {summary?.delta_from_section_average ?? 0}%
              </span>
            </div>
            <p className="text-[11px] text-slate-400 mt-1">
              {(summary?.delta_from_section_average ?? 0) >= 0
                ? "Above section cohort average"
                : "Below section cohort average"}
            </p>
          </div>
        </div>
      </div>

      {/* Subject-Wise Performance Table */}
      <div className="bg-white rounded-3xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="p-5 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-bold text-slate-900">Subject-Wise Marks & Grade Breakdown</h2>
            <p className="text-xs text-slate-400">
              Curriculum inherited from class template with assigned faculty
            </p>
          </div>
          <span className="text-xs font-semibold text-slate-500">
            {data?.subject_results?.length || 0} Subjects
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200/70 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <th className="py-3 px-5">Subject</th>
                <th className="py-3 px-4">Faculty</th>
                <th className="py-3 px-4 text-right">Marks Obtained</th>
                <th className="py-3 px-4 text-right">Max Marks</th>
                <th className="py-3 px-4 text-right">Percentage</th>
                <th className="py-3 px-4 text-center">Grade</th>
                <th className="py-3 px-5 text-center">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {data?.subject_results && data.subject_results.length > 0 ? (
                data.subject_results.map((sub) => (
                  <tr key={sub.subject_id} className="hover:bg-slate-50/50 transition">
                    <td className="py-3 px-5">
                      <div className="font-bold text-slate-800">{sub.subject_name}</div>
                      {sub.subject_code && (
                        <div className="text-[10px] text-slate-400 font-mono">
                          {sub.subject_code}
                        </div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-slate-600 font-medium">
                      {sub.teacher_name || <span className="text-slate-400 italic">Department Specialist</span>}
                    </td>
                    <td className="py-3 px-4 text-right font-bold text-slate-900">
                      {sub.marks_obtained !== undefined ? sub.marks_obtained : "—"}
                    </td>
                    <td className="py-3 px-4 text-right text-slate-400 font-medium">
                      {sub.max_marks || 100}
                    </td>
                    <td className="py-3 px-4 text-right font-bold text-slate-800">
                      {sub.percentage !== undefined ? `${sub.percentage}%` : "—"}
                    </td>
                    <td className="py-3 px-4 text-center">
                      <span className="inline-block px-2.5 py-0.5 rounded-md font-black text-xs bg-slate-100 text-slate-700 border border-slate-200">
                        {sub.grade || "—"}
                      </span>
                    </td>
                    <td className="py-3 px-5 text-center">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                          sub.pass_status === "PASS"
                            ? "bg-emerald-100 text-emerald-800 border border-emerald-200"
                            : sub.pass_status === "FAIL"
                            ? "bg-rose-100 text-rose-800 border border-rose-200"
                            : "bg-amber-100 text-amber-800 border border-amber-200"
                        }`}
                      >
                        {sub.pass_status}
                      </span>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-400">
                    No examination records found for this term.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Homeroom Remarks Card */}
      {summary?.homeroom_remarks && (
        <div className="p-6 bg-white rounded-3xl border border-slate-200 shadow-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Class Teacher Homeroom Appraisal
            </span>
            {summary.homeroom_remarks.parent_acknowledged ? (
              <span className="flex items-center gap-1 text-[11px] font-bold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-200">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                Acknowledged by Parent
              </span>
            ) : (
              <span className="text-[11px] font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-full border border-amber-200">
                Pending Parent Acknowledgment
              </span>
            )}
          </div>
          <p className="text-sm text-slate-700 font-medium italic">
            "{summary.homeroom_remarks.remarks}"
          </p>
          <div className="text-xs text-slate-400 flex items-center gap-2 pt-1">
            <span>Teacher: {summary.homeroom_remarks.teacher_name || "Assigned Homeroom Teacher"}</span>
            {summary.homeroom_remarks.conduct_grade && (
              <span>• Conduct Grade: {summary.homeroom_remarks.conduct_grade}</span>
            )}
          </div>
        </div>
      )}

      {/* PRINTABLE REPORT CARD MODAL */}
      {showReportCardModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white rounded-3xl max-w-4xl w-full max-h-[90vh] overflow-y-auto shadow-2xl border border-slate-200 p-8 space-y-6 print:m-0 print:p-0 print:shadow-none print:border-none">
            {/* Modal Actions */}
            <div className="flex items-center justify-between print:hidden border-b border-slate-100 pb-4">
              <span className="text-sm font-bold text-slate-700">Official Institutional Grade Sheet</span>
              <div className="flex items-center gap-2">
                <button
                  onClick={handlePrint}
                  className="flex items-center gap-1.5 px-3.5 py-1.5 bg-emerald-600 text-white rounded-xl text-xs font-bold hover:bg-emerald-700 transition"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Print Document
                </button>
                <button
                  onClick={() => setShowReportCardModal(false)}
                  className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {reportCardLoading || !reportCardData ? (
              <div className="py-16 text-center space-y-3">
                <Loader2 className="w-8 h-8 text-emerald-600 animate-spin mx-auto" />
                <p className="text-xs text-slate-500">Generating formal CBSE report card payload...</p>
              </div>
            ) : (
              <div className="space-y-6 text-slate-900 printable-area">
                {/* School Header */}
                <div className="text-center border-b-2 border-slate-900 pb-4 space-y-1">
                  <h2 className="text-xl font-black uppercase tracking-wide">
                    {reportCardData.school_profile?.name || reportCardData.school_header.school_name}
                  </h2>
                  <p className="text-xs text-slate-600 font-semibold">
                    Affiliation:{" "}
                    {reportCardData.school_profile?.affiliation_number ||
                      reportCardData.school_header.affiliation_number}
                    {(reportCardData.school_profile?.school_code ||
                      reportCardData.school_header.school_code) &&
                      ` • School Code: ${
                        reportCardData.school_profile?.school_code ||
                        reportCardData.school_header.school_code
                      }`}
                  </p>
                  <p className="text-[11px] font-bold text-slate-500 uppercase tracking-widest pt-1">
                    Progress Report Card • {reportCardData.student_demographics.academic_year}
                  </p>
                </div>

                {/* Student Demographics Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-slate-50 p-4 rounded-2xl border border-slate-200 text-xs">
                  <div>
                    <span className="text-[10px] text-slate-400 uppercase font-bold">Student Name</span>
                    <p className="font-bold text-slate-900">
                      {reportCardData.student_demographics.student_name}
                    </p>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-400 uppercase font-bold">Admission Number</span>
                    <p className="font-bold text-slate-900">
                      {reportCardData.student_demographics.admission_number}
                    </p>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-400 uppercase font-bold">Class & Section</span>
                    <p className="font-bold text-slate-900">
                      {reportCardData.student_demographics.class_name} -{" "}
                      {reportCardData.student_demographics.section_name || "A"}
                    </p>
                  </div>
                  <div>
                    <span className="text-[10px] text-slate-400 uppercase font-bold">Roll Number</span>
                    <p className="font-bold text-slate-900">
                      {reportCardData.student_demographics.roll_number || "—"}
                    </p>
                  </div>
                </div>

                {/* Attendance Summary */}
                <div className="p-3 bg-emerald-50/60 rounded-xl border border-emerald-100 flex items-center justify-between text-xs">
                  <span className="font-semibold text-emerald-900">
                    Session Attendance Record: {reportCardData.attendance_summary.days_present} /{" "}
                    {reportCardData.attendance_summary.total_working_days} Days
                  </span>
                  <span className="font-bold text-emerald-800">
                    {reportCardData.attendance_summary.attendance_percentage}% Attendance
                  </span>
                </div>

                {/* Subject Scores Table */}
                <div className="border border-slate-300 rounded-xl overflow-hidden">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-100 border-b border-slate-300 text-[10px] uppercase font-bold text-slate-700">
                        <th className="py-2.5 px-3">Subject Name</th>
                        <th className="py-2.5 px-3 text-right">Max Marks</th>
                        <th className="py-2.5 px-3 text-right">Marks Obtained</th>
                        <th className="py-2.5 px-3 text-right">Percentage</th>
                        <th className="py-2.5 px-3 text-center">Grade</th>
                        <th className="py-2.5 px-3 text-center">Pass Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      {reportCardData.academic_performance.subject_breakdown.map((s, idx) => (
                        <tr key={idx}>
                          <td className="py-2 px-3 font-semibold text-slate-800">{s.subject_name}</td>
                          <td className="py-2 px-3 text-right text-slate-600">{s.max_marks}</td>
                          <td className="py-2 px-3 text-right font-bold text-slate-900">
                            {s.marks_obtained}
                          </td>
                          <td className="py-2 px-3 text-right font-semibold text-slate-700">
                            {s.percentage}%
                          </td>
                          <td className="py-2 px-3 text-center font-bold text-slate-800">{s.grade}</td>
                          <td className="py-2 px-3 text-center font-bold text-slate-700">
                            {s.pass_status}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr className="bg-slate-50 border-t-2 border-slate-300 font-bold">
                        <td className="py-2 px-3 uppercase">Total / Overall</td>
                        <td className="py-2 px-3 text-right">
                          {reportCardData.academic_performance.total_max_marks}
                        </td>
                        <td className="py-2 px-3 text-right text-emerald-700 font-black">
                          {reportCardData.academic_performance.total_marks_obtained}
                        </td>
                        <td className="py-2 px-3 text-right text-emerald-700 font-black">
                          {reportCardData.academic_performance.percentage}%
                        </td>
                        <td className="py-2 px-3 text-center text-emerald-700 font-black">
                          {reportCardData.academic_performance.grade}
                        </td>
                        <td className="py-2 px-3 text-center">
                          {reportCardData.academic_performance.pass_status}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>

                {/* Homeroom Appraisal & Sign-off */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
                  <div className="border border-slate-200 p-3 rounded-xl space-y-1 text-xs">
                    <span className="text-[10px] font-bold uppercase text-slate-400">
                      Class Teacher Remarks
                    </span>
                    <p className="italic text-slate-700">
                      "{reportCardData.homeroom_remarks?.remarks || "Satisfactory academic progress."}"
                    </p>
                  </div>
                  <div className="border border-slate-200 p-3 rounded-xl space-y-1 text-xs flex flex-col justify-between">
                    <span className="text-[10px] font-bold uppercase text-slate-400">
                      Parent Acknowledgment Status
                    </span>
                    <div className="flex items-center gap-1.5 text-emerald-700 font-bold">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                      <span>
                        {reportCardData.parent_acknowledgment_status?.is_acknowledged
                          ? "Digitally Acknowledged by Guardian"
                          : "Acknowledgment Receipt Pending"}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Formal Signature Lines */}
                <div className="grid grid-cols-3 gap-8 pt-10 text-center text-[11px] font-bold text-slate-500 uppercase tracking-wider">
                  <div className="border-t border-slate-400 pt-1">Class Teacher</div>
                  <div className="border-t border-slate-400 pt-1">Parent / Guardian</div>
                  <div className="border-t border-slate-400 pt-1">Principal / Headmaster</div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
