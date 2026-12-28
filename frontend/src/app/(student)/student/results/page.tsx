"use client";

import React, { useEffect, useState, useMemo } from "react";
import {
  Award,
  TrendingUp,
  TrendingDown,
  BarChart3,
  BookOpen,
  Calendar,
  CheckCircle2,
  AlertCircle,
  HelpCircle,
  Printer,
  Calculator,
  UserCheck,
  ChevronRight,
  Sparkles,
  School,
  X,
  RefreshCw,
  Clock,
  Layers,
  Percent,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface GradeBand {
  grade: string;
  min_percentage: number;
  max_percentage: number;
  grade_point: number | null;
  description: string | null;
}

interface GradeScaleMeta {
  scale_name: string;
  is_published: boolean;
  bands: GradeBand[];
}

interface HomeroomRemarks {
  remarks_text: string | null;
  class_teacher_name: string | null;
  recorded_at: string | null;
}

interface OverallSummary {
  total_inherited_subjects: number;
  evaluated_subjects_count: number;
  is_evaluation_complete: boolean;
  total_marks_obtained: number;
  total_max_marks: number;
  overall_percentage: number;
  overall_grade: string;
  overall_grade_point: number;
  pass_status: string;
  section_rank: number | null;
  total_students_in_section: number;
  homeroom_remarks: HomeroomRemarks;
}

interface SubjectResult {
  subject_id: string;
  subject_name: string;
  subject_code: string;
  is_core: boolean;
  is_evaluated: boolean;
  marks_obtained: number | null;
  max_marks: number | null;
  percentage: number | null;
  grade: string;
  grade_point: number | null;
  pass_status: string;
  section_subject_average_percentage: number | null;
  section_subject_highest_percentage: number | null;
  delta_vs_section_average: number | null;
  teacher_name: string | null;
}

interface AvailableTerm {
  id: string;
  name: string;
}

interface AvailableSession {
  id: string;
  name: string;
  is_current: boolean;
}

interface ResultsOverviewData {
  academic_session: {
    id: string;
    name: string;
    status: string;
  };
  available_sessions: AvailableSession[];
  class_and_section: {
    class_name: string;
    section_name: string;
    roll_number: string | null;
  };
  term_name: string;
  available_terms: AvailableTerm[];
  grade_scale: GradeScaleMeta;
  overall_summary: OverallSummary;
  subject_results: SubjectResult[];
}

interface ReportCardPayload {
  school_profile?: SchoolProfile | null;
  school: {
    name: string;
    affiliation_number: string;
    school_code: string;
    address: string;
    contact_phone: string;
    contact_email: string;
  };
  academic_year: string;
  term_name: string;
  generated_at: string;
  student: {
    student_id: string;
    admission_number: string;
    roll_number: string | null;
    full_name: string;
    gender: string;
    date_of_birth: string | null;
    class_name: string;
    section_name: string;
    class_teacher_name: string | null;
  };
  attendance: {
    total_sessions: number;
    present_count: number;
    absent_count: number;
    attendance_percentage: number;
    standing: string;
  };
  academics: {
    total_inherited_subjects: number;
    evaluated_subjects_count: number;
    is_evaluation_complete: boolean;
    total_marks_obtained: number;
    total_max_marks: number;
    overall_percentage: number;
    overall_grade: string;
    overall_grade_point: number;
    section_rank: number | null;
    total_students_in_section: number;
    homeroom_remarks: string | null;
    subjects: {
      subject_name: string;
      subject_code: string;
      is_core: boolean;
      marks_obtained: number | null;
      max_marks: number | null;
      percentage: number | null;
      grade: string;
      grade_point: number | null;
      pass_status: string;
    }[];
  };
}

export default function StudentResultsPage() {
  const [data, setData] = useState<ResultsOverviewData | null>(null);
  const [selectedTerm, setSelectedTerm] = useState<string>("");
  const [selectedSession, setSelectedSession] = useState<string>("");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Simulator State
  const [simulatorTargetGrade, setSimulatorTargetGrade] = useState<string>("");
  const [customSimulatedMarks, setCustomSimulatedMarks] = useState<Record<string, number>>({});

  // Report Card Modal State
  const [isReportModalOpen, setIsReportModalOpen] = useState<boolean>(false);
  const [reportCardData, setReportCardData] = useState<ReportCardPayload | null>(null);
  const [reportCardLoading, setReportCardLoading] = useState<boolean>(false);

  // Fetch Overview
  const fetchOverview = async (term?: string, session?: string) => {
    try {
      setLoading(true);
      setError(null);
      const params = new URLSearchParams();
      if (term) params.append("term_id", term);
      if (session) params.append("session_id", session);

      const res = await fetch(`/api/v1/student/results/overview?${params.toString()}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load examination results.");
      }
      const json: ResultsOverviewData = await res.json();
      setData(json);
      setSelectedTerm(json.term_name);
      setSelectedSession(json.academic_session.id);

      // Default simulator target grade
      if (json.grade_scale?.bands?.length > 0 && !simulatorTargetGrade) {
        setSimulatorTargetGrade(json.grade_scale.bands[0].grade);
      }
    } catch (err: any) {
      setError(err.message || "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchOverview();
  }, []);

  const handleTermChange = (newTerm: string) => {
    setSelectedTerm(newTerm);
    fetchOverview(newTerm, selectedSession);
  };

  const handleSessionChange = (newSession: string) => {
    setSelectedSession(newSession);
    fetchOverview(selectedTerm, newSession);
  };

  // Open & Fetch Report Card Modal
  const handleOpenReportCard = async () => {
    setIsReportModalOpen(true);
    try {
      setReportCardLoading(true);
      const params = new URLSearchParams();
      if (selectedTerm) params.append("term_id", selectedTerm);
      if (selectedSession) params.append("session_id", selectedSession);

      const res = await fetch(`/api/v1/student/results/report-card?${params.toString()}`);
      if (!res.ok) {
        throw new Error("Unable to generate official report card.");
      }
      const json = await res.json();
      setReportCardData(json.data);
    } catch (err: any) {
      alert(err.message || "Failed to fetch report card.");
      setIsReportModalOpen(false);
    } finally {
      setReportCardLoading(false);
    }
  };

  // Target Grade Simulation Calculation
  const simulationResults = useMemo(() => {
    if (!data) return null;
    const targetBand = data.grade_scale.bands.find((b) => b.grade === simulatorTargetGrade);
    const targetMinPct = targetBand ? targetBand.min_percentage : 90;

    let totalMarks = 0;
    let totalMax = 0;
    const pendingSubjects: SubjectResult[] = [];

    data.subject_results.forEach((s) => {
      const maxM = s.max_marks || 100;
      totalMax += maxM;
      if (s.is_evaluated && s.marks_obtained !== null) {
        totalMarks += s.marks_obtained;
      } else {
        pendingSubjects.push(s);
        // If user adjusted slider for pending subject
        if (customSimulatedMarks[s.subject_id] !== undefined) {
          totalMarks += customSimulatedMarks[s.subject_id];
        }
      }
    });

    const currentProjectedPct = totalMax > 0 ? (totalMarks / totalMax) * 100 : 0;
    const requiredTotalMarks = (targetMinPct / 100) * totalMax;
    const markDeficit = Math.max(0, requiredTotalMarks - totalMarks);

    // Required marks per unevaluated subject to hit target
    const unevaluatedCount = pendingSubjects.filter(
      (s) => customSimulatedMarks[s.subject_id] === undefined
    ).length;

    const reqPerPending =
      unevaluatedCount > 0 ? markDeficit / unevaluatedCount : markDeficit;

    return {
      targetMinPct,
      currentProjectedPct,
      requiredTotalMarks,
      markDeficit,
      pendingSubjects,
      reqPerPending: Math.round(reqPerPending * 10) / 10,
      isGoalReached: currentProjectedPct >= targetMinPct,
    };
  }, [data, simulatorTargetGrade, customSimulatedMarks]);

  if (loading && !data) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-28 bg-slate-100 rounded-3xl" />
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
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
        <h3 className="text-lg font-bold text-red-900">Failed to Load Examination Results</h3>
        <p className="text-sm text-red-600 max-w-md mx-auto">{error}</p>
        <button
          onClick={() => fetchOverview(selectedTerm, selectedSession)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-red-600 text-white rounded-xl text-xs font-semibold hover:bg-red-700 transition"
        >
          <RefreshCw className="w-4 h-4" /> Try Again
        </button>
      </div>
    );
  }

  const { overall_summary: summary, grade_scale: scale } = data;

  return (
    <div className="space-y-6">
      {/* 1. Header & Controls */}
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200/90 shadow-2xs">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-50 border border-indigo-100/80 text-indigo-700 text-xs font-semibold mb-3">
              <Award className="w-3.5 h-3.5" />
              Academic Performance Broadsheet
            </div>
            <h1 className="text-2xl sm:text-3xl font-black text-slate-900 tracking-tight">
              Examinations &amp; Report Cards
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Class {data.class_and_section.class_name} • Section {data.class_and_section.section_name} • Roll No. {data.class_and_section.roll_number || "—"}
            </p>
          </div>

          {/* Session & Term Switchers + Report Card Modal Trigger */}
          <div className="flex flex-wrap items-center gap-3">
            {/* Session Selector */}
            <select
              value={selectedSession}
              onChange={(e) => handleSessionChange(e.target.value)}
              className="px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-bold text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 cursor-pointer"
            >
              {data.available_sessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} {s.is_current ? "(Current)" : ""}
                </option>
              ))}
            </select>

            {/* Term Selector */}
            <select
              value={selectedTerm}
              onChange={(e) => handleTermChange(e.target.value)}
              className="px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-bold text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500 cursor-pointer"
            >
              {data.available_terms.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>

            {/* Print Official Report Card */}
            <button
              onClick={handleOpenReportCard}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold shadow-xs hover:shadow-md transition active:scale-95"
            >
              <Printer className="w-4 h-4" />
              <span>Official Report Card</span>
            </button>
          </div>
        </div>
      </div>

      {/* 2. Top KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Overall Percentage */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Overall Score
            </span>
            <div className="p-2 rounded-xl bg-blue-50 text-blue-600">
              <Percent className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-black text-slate-900">
              {summary.overall_percentage.toFixed(1)}%
            </span>
            <span className="text-xs font-semibold text-slate-400">
              ({summary.total_marks_obtained}/{summary.total_max_marks})
            </span>
          </div>
          <div className="mt-2 flex items-center gap-2 text-xs">
            <span
              className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                summary.pass_status === "PASS"
                  ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                  : "bg-red-50 text-red-700 border border-red-100"
              }`}
            >
              {summary.pass_status}
            </span>
            <span className="text-slate-400">• Passing Cutoff 33%</span>
          </div>
        </div>

        {/* Overall Grade & Point */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Letter Grade &amp; GPA
            </span>
            <div className="p-2 rounded-xl bg-indigo-50 text-indigo-600">
              <Award className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-black text-indigo-700">{summary.overall_grade}</span>
            <span className="text-xs font-bold text-slate-500">
              • {summary.overall_grade_point.toFixed(1)} GPA
            </span>
          </div>
          <p className="mt-2 text-xs text-slate-400">
            Scale: {scale.scale_name || "Institutional Standards"}
          </p>
        </div>

        {/* Section Broadsheet Rank */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Section Rank
            </span>
            <div className="p-2 rounded-xl bg-amber-50 text-amber-600">
              <BarChart3 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            {summary.section_rank !== null ? (
              <>
                <span className="text-3xl font-black text-slate-900">
                  #{summary.section_rank}
                </span>
                <span className="text-xs font-semibold text-slate-400">
                  of {summary.total_students_in_section} students
                </span>
              </>
            ) : (
              <span className="text-lg font-bold text-amber-600">Partial Grading</span>
            )}
          </div>
          <p className="mt-2 text-xs text-slate-400">Standard competition ranking</p>
        </div>

        {/* Evaluation Status */}
        <div className="bg-white rounded-2xl p-5 border border-slate-200/90 shadow-2xs relative overflow-hidden">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Evaluation Progress
            </span>
            <div
              className={`p-2 rounded-xl ${
                summary.is_evaluation_complete
                  ? "bg-emerald-50 text-emerald-600"
                  : "bg-amber-50 text-amber-600"
              }`}
            >
              {summary.is_evaluation_complete ? (
                <CheckCircle2 className="w-4 h-4" />
              ) : (
                <Clock className="w-4 h-4" />
              )}
            </div>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-black text-slate-900">
              {summary.evaluated_subjects_count}/{summary.total_inherited_subjects}
            </span>
            <span className="text-xs font-semibold text-slate-400">Subjects</span>
          </div>
          <div className="mt-2 text-xs">
            {summary.is_evaluation_complete ? (
              <span className="text-emerald-700 font-bold">100% Evaluation Complete</span>
            ) : (
              <span className="text-amber-700 font-bold">Partial Submission in Progress</span>
            )}
          </div>
        </div>
      </div>

      {/* 3. Class Teacher Homeroom Remarks Card */}
      {summary.homeroom_remarks && summary.homeroom_remarks.remarks_text && (
        <div className="bg-gradient-to-r from-blue-50/60 to-indigo-50/40 border border-blue-200/70 rounded-3xl p-6 sm:p-7 shadow-2xs">
          <div className="flex items-start gap-4">
            <div className="p-3 bg-blue-600 text-white rounded-2xl shadow-xs shrink-0">
              <UserCheck className="w-6 h-6" />
            </div>
            <div className="space-y-1.5 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-black text-slate-900">
                  Class Teacher Homeroom Remarks
                </h4>
                {summary.homeroom_remarks.class_teacher_name && (
                  <span className="text-xs font-semibold text-slate-500">
                    Evaluated by {summary.homeroom_remarks.class_teacher_name}
                  </span>
                )}
              </div>
              <blockquote className="text-sm text-slate-700 italic border-l-3 border-blue-400 pl-3 py-1 font-medium">
                &ldquo;{summary.homeroom_remarks.remarks_text}&rdquo;
              </blockquote>
            </div>
          </div>
        </div>
      )}

      {/* 4. Subject Performance Matrix & Comparator */}
      <div className="bg-white rounded-3xl border border-slate-200/90 shadow-2xs overflow-hidden">
        <div className="p-6 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-black text-slate-900 tracking-tight">
              Subject-Wise Performance &amp; Peer Analytics
            </h2>
            <p className="text-xs text-slate-500">
              Curriculum inherited strictly from Class {data.class_and_section.class_name} with section comparative benchmarks
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-slate-100 text-slate-600 text-xs font-semibold">
              <BookOpen className="w-3.5 h-3.5" />
              {data.subject_results.length} Inherited Subjects
            </span>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50/80 border-b border-slate-200/80 text-[11px] font-black uppercase tracking-wider text-slate-500">
                <th className="py-3.5 px-6">Subject</th>
                <th className="py-3.5 px-4 text-center">Marks</th>
                <th className="py-3.5 px-4 text-center">Score %</th>
                <th className="py-3.5 px-4 text-center">Grade</th>
                <th className="py-3.5 px-4 text-center">Status</th>
                <th className="py-3.5 px-4 text-center">Section Avg</th>
                <th className="py-3.5 px-4 text-center">Section Top</th>
                <th className="py-3.5 px-6 text-center">Peer Delta</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {data.subject_results.map((sub) => {
                const isPass = sub.pass_status === "PASS";
                const delta = sub.delta_vs_section_average;
                const isPositiveDelta = delta !== null && delta >= 0;

                return (
                  <tr
                    key={sub.subject_id}
                    className="hover:bg-slate-50/50 transition-colors group"
                  >
                    <td className="py-4 px-6">
                      <div className="flex items-center gap-3">
                        <div className="w-8 h-8 rounded-xl bg-slate-100 text-slate-600 flex items-center justify-center font-bold text-xs uppercase group-hover:bg-blue-50 group-hover:text-blue-600 transition">
                          {sub.subject_code ? sub.subject_code.slice(0, 3) : "SUB"}
                        </div>
                        <div>
                          <div className="font-bold text-slate-900">{sub.subject_name}</div>
                          <div className="text-[11px] text-slate-400">
                            {sub.subject_code} • {sub.is_core ? "Core Curriculum" : "Elective"}
                            {sub.teacher_name && ` • Faculty: ${sub.teacher_name}`}
                          </div>
                        </div>
                      </div>
                    </td>

                    {/* Marks Obtained */}
                    <td className="py-4 px-4 text-center font-bold text-slate-800">
                      {sub.is_evaluated && sub.marks_obtained !== null ? (
                        <span>
                          {sub.marks_obtained}
                          <span className="text-slate-400 font-normal text-[11px]">
                            /{sub.max_marks}
                          </span>
                        </span>
                      ) : (
                        <span className="text-slate-400 italic">Pending</span>
                      )}
                    </td>

                    {/* Percentage */}
                    <td className="py-4 px-4 text-center font-black text-slate-900">
                      {sub.percentage !== null ? (
                        <span>{sub.percentage.toFixed(1)}%</span>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>

                    {/* Grade */}
                    <td className="py-4 px-4 text-center">
                      <span className="inline-block px-2.5 py-1 rounded-lg bg-indigo-50 border border-indigo-100 text-indigo-700 font-black text-xs">
                        {sub.grade}
                      </span>
                    </td>

                    {/* Status */}
                    <td className="py-4 px-4 text-center">
                      <span
                        className={`inline-block px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                          isPass
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                            : "bg-red-50 text-red-700 border border-red-100"
                        }`}
                      >
                        {sub.pass_status}
                      </span>
                    </td>

                    {/* Section Average */}
                    <td className="py-4 px-4 text-center text-slate-600 font-semibold">
                      {sub.section_subject_average_percentage !== null
                        ? `${sub.section_subject_average_percentage.toFixed(1)}%`
                        : "—"}
                    </td>

                    {/* Section Highest */}
                    <td className="py-4 px-4 text-center text-slate-600 font-semibold">
                      {sub.section_subject_highest_percentage !== null
                        ? `${sub.section_subject_highest_percentage.toFixed(1)}%`
                        : "—"}
                    </td>

                    {/* Peer Delta */}
                    <td className="py-4 px-6 text-center">
                      {delta !== null ? (
                        <span
                          className={`inline-flex items-center gap-1 font-bold text-xs ${
                            isPositiveDelta ? "text-emerald-600" : "text-rose-600"
                          }`}
                        >
                          {isPositiveDelta ? (
                            <TrendingUp className="w-3.5 h-3.5" />
                          ) : (
                            <TrendingDown className="w-3.5 h-3.5" />
                          )}
                          {isPositiveDelta ? `+${delta.toFixed(1)}%` : `${delta.toFixed(1)}%`}
                        </span>
                      ) : (
                        <span className="text-slate-400 text-xs">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* 5. Interactive Target Grade Simulator (MC-S10) */}
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200/90 shadow-2xs space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="p-3 bg-purple-50 text-purple-600 rounded-2xl">
              <Calculator className="w-6 h-6" />
            </div>
            <div>
              <h3 className="text-lg font-black text-slate-900 tracking-tight">
                Target Grade Simulator
              </h3>
              <p className="text-xs text-slate-500">
                Explore hypothetical scenarios and calculate marks needed to achieve your target letter grade
              </p>
            </div>
          </div>

          {/* Target Grade Selector */}
          <div className="flex items-center gap-2">
            <span className="text-xs font-bold text-slate-600">Select Goal:</span>
            <div className="flex gap-1.5 bg-slate-100 p-1 rounded-xl">
              {scale.bands.map((band) => (
                <button
                  key={band.grade}
                  onClick={() => setSimulatorTargetGrade(band.grade)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-black transition ${
                    simulatorTargetGrade === band.grade
                      ? "bg-purple-600 text-white shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {band.grade}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Simulation Output Dashboard */}
        {simulationResults && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
            <div className="p-5 rounded-2xl bg-purple-50/50 border border-purple-100">
              <span className="text-[11px] font-bold uppercase tracking-wider text-purple-700">
                Target Grade Cutoff
              </span>
              <div className="text-2xl font-black text-purple-900 mt-2">
                {simulationResults.targetMinPct}% Required
              </div>
              <p className="text-xs text-purple-600/80 mt-1">
                Grade {simulatorTargetGrade} threshold in official scale
              </p>
            </div>

            <div className="p-5 rounded-2xl bg-slate-50 border border-slate-200">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Current Projected Standing
              </span>
              <div className="text-2xl font-black text-slate-900 mt-2">
                {simulationResults.currentProjectedPct.toFixed(1)}%
              </div>
              <p className="text-xs text-slate-500 mt-1">
                Based on submitted and simulated scores
              </p>
            </div>

            <div
              className={`p-5 rounded-2xl border ${
                simulationResults.isGoalReached
                  ? "bg-emerald-50 border-emerald-200"
                  : "bg-amber-50 border-amber-200"
              }`}
            >
              <span
                className={`text-[11px] font-bold uppercase tracking-wider ${
                  simulationResults.isGoalReached ? "text-emerald-700" : "text-amber-700"
                }`}
              >
                {simulationResults.isGoalReached ? "Target Achieved" : "Mark Deficit"}
              </span>
              <div
                className={`text-2xl font-black mt-2 ${
                  simulationResults.isGoalReached ? "text-emerald-900" : "text-amber-900"
                }`}
              >
                {simulationResults.isGoalReached
                  ? "Goal Met! 🎉"
                  : `+${simulationResults.markDeficit.toFixed(1)} Marks`}
              </div>
              <p
                className={`text-xs mt-1 ${
                  simulationResults.isGoalReached ? "text-emerald-600" : "text-amber-700"
                }`}
              >
                {simulationResults.isGoalReached
                  ? "Maintains designated performance tier"
                  : `Need avg ${simulationResults.reqPerPending} marks in pending topics`}
              </p>
            </div>
          </div>
        )}

        {/* Hypothetical Sliders for Pending Subjects (if any) */}
        {simulationResults && simulationResults.pendingSubjects.length > 0 && (
          <div className="space-y-4 pt-4 border-t border-slate-100">
            <h4 className="text-xs font-black uppercase tracking-wider text-slate-500">
              Simulate Unevaluated Subject Marks
            </h4>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {simulationResults.pendingSubjects.map((sub) => {
                const max = sub.max_marks || 100;
                const currentSim = customSimulatedMarks[sub.subject_id] ?? Math.round(max * 0.8);

                return (
                  <div
                    key={sub.subject_id}
                    className="p-4 rounded-2xl border border-slate-200 bg-slate-50/50 space-y-2"
                  >
                    <div className="flex justify-between items-center text-xs font-bold text-slate-800">
                      <span>{sub.subject_name}</span>
                      <span className="text-purple-600 font-black">
                        {currentSim} / {max}
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={max}
                      value={currentSim}
                      onChange={(e) =>
                        setCustomSimulatedMarks((prev) => ({
                          ...prev,
                          [sub.subject_id]: Number(e.target.value),
                        }))
                      }
                      className="w-full accent-purple-600 cursor-pointer"
                    />
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* 6. Executive Printable Report Card Modal (MC-S10) */}
      {isReportModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs overflow-y-auto">
          <div className="bg-white rounded-3xl w-full max-w-4xl p-6 sm:p-10 shadow-2xl relative my-8 border border-slate-200 max-h-[90vh] overflow-y-auto print:max-h-none print:overflow-visible print:border-none print:shadow-none print:p-0">
            {/* Modal Actions */}
            <div className="flex items-center justify-between pb-6 border-b border-slate-100 print:hidden">
              <div className="flex items-center gap-2">
                <School className="w-5 h-5 text-blue-600" />
                <span className="font-bold text-slate-800 text-sm">
                  Official Printable Term Progress Report
                </span>
              </div>
              <div className="flex items-center gap-3">
                <button
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-1.5 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-xl text-xs font-bold shadow-xs transition cursor-pointer"
                >
                  <Printer className="w-4 h-4" /> Print / Save PDF
                </button>
                <button
                  onClick={() => setIsReportModalOpen(false)}
                  className="p-2 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition cursor-pointer"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {reportCardLoading || !reportCardData ? (
              <div className="py-20 text-center space-y-3">
                <RefreshCw className="w-8 h-8 text-blue-600 animate-spin mx-auto" />
                <p className="text-xs text-slate-500 font-semibold">
                  Compiling institutional assessment broadsheet &amp; attendance ledger...
                </p>
              </div>
            ) : (
              <div className="pt-6 space-y-8 print:pt-0">
                {/* Institutional Header */}
                <div className="text-center pb-6 border-b-2 border-slate-900 space-y-1">
                  <h1 className="text-2xl font-black text-slate-900 uppercase tracking-wide">
                    {reportCardData.school_profile?.name || reportCardData.school.name}
                  </h1>
                  <p className="text-xs text-slate-600 font-medium">
                    {[
                      reportCardData.school_profile?.address_line,
                      reportCardData.school_profile?.city,
                      reportCardData.school_profile?.state,
                    ]
                      .filter(Boolean)
                      .join(", ") || reportCardData.school.address}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Affiliation No:{" "}
                    {reportCardData.school_profile?.affiliation_number ||
                      reportCardData.school.affiliation_number}{" "}
                    • School Code:{" "}
                    {reportCardData.school_profile?.school_code || reportCardData.school.school_code}
                  </p>
                  <div className="pt-2">
                    <span className="inline-block px-4 py-1 bg-slate-900 text-white rounded-md text-xs font-bold uppercase tracking-wider">
                      Progress Report: {reportCardData.term_name} ({reportCardData.academic_year})
                    </span>
                  </div>
                </div>

                {/* Student Demographic Strip */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 bg-slate-50 p-4 rounded-2xl border border-slate-200 text-xs">
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Student Name
                    </span>
                    <span className="font-bold text-slate-900">
                      {reportCardData.student.full_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Admission Number
                    </span>
                    <span className="font-bold text-slate-900">
                      {reportCardData.student.admission_number}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Class &amp; Section
                    </span>
                    <span className="font-bold text-slate-900">
                      Class {reportCardData.student.class_name} - {reportCardData.student.section_name}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] font-bold uppercase">
                      Roll Number
                    </span>
                    <span className="font-bold text-slate-900">
                      {reportCardData.student.roll_number || "—"}
                    </span>
                  </div>
                </div>

                {/* Attendance Summary Strip */}
                <div className="flex flex-wrap items-center justify-between p-4 bg-blue-50/50 rounded-2xl border border-blue-100 text-xs">
                  <div>
                    <span className="text-blue-900 font-black">Term Attendance Summary:</span>{" "}
                    <span className="text-slate-700">
                      Attended {reportCardData.attendance.present_count} of{" "}
                      {reportCardData.attendance.total_sessions} Sessions (
                      {reportCardData.attendance.attendance_percentage.toFixed(1)}%)
                    </span>
                  </div>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                      reportCardData.attendance.standing === "GOOD_STANDING"
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-amber-100 text-amber-800"
                    }`}
                  >
                    {reportCardData.attendance.standing.replace("_", " ")}
                  </span>
                </div>

                {/* Academic Marks Ledger Table */}
                <div className="border border-slate-300 rounded-xl overflow-hidden">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="bg-slate-100 border-b border-slate-300 text-[11px] font-black uppercase text-slate-700">
                        <th className="py-2.5 px-4 border-r border-slate-200">Subject</th>
                        <th className="py-2.5 px-4 text-center border-r border-slate-200">
                          Max Marks
                        </th>
                        <th className="py-2.5 px-4 text-center border-r border-slate-200">
                          Marks Obtained
                        </th>
                        <th className="py-2.5 px-4 text-center border-r border-slate-200">
                          Percentage
                        </th>
                        <th className="py-2.5 px-4 text-center border-r border-slate-200">
                          Grade
                        </th>
                        <th className="py-2.5 px-4 text-center">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      {reportCardData.academics.subjects.map((s, idx) => (
                        <tr key={idx} className="hover:bg-slate-50">
                          <td className="py-2.5 px-4 border-r border-slate-200 font-bold text-slate-900">
                            {s.subject_name}{" "}
                            <span className="text-slate-400 font-normal">({s.subject_code})</span>
                          </td>
                          <td className="py-2.5 px-4 text-center border-r border-slate-200 font-medium">
                            {s.max_marks ?? "—"}
                          </td>
                          <td className="py-2.5 px-4 text-center border-r border-slate-200 font-black text-slate-900">
                            {s.marks_obtained ?? "—"}
                          </td>
                          <td className="py-2.5 px-4 text-center border-r border-slate-200 font-bold">
                            {s.percentage !== null ? `${s.percentage.toFixed(1)}%` : "—"}
                          </td>
                          <td className="py-2.5 px-4 text-center border-r border-slate-200 font-black text-indigo-700">
                            {s.grade}
                          </td>
                          <td className="py-2.5 px-4 text-center font-bold">
                            <span
                              className={
                                s.pass_status === "PASS" ? "text-emerald-700" : "text-red-700"
                              }
                            >
                              {s.pass_status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr className="bg-slate-100 border-t-2 border-slate-300 font-black text-xs text-slate-900">
                        <td className="py-3 px-4 border-r border-slate-200 uppercase">
                          Consolidated Total
                        </td>
                        <td className="py-3 px-4 text-center border-r border-slate-200">
                          {reportCardData.academics.total_max_marks}
                        </td>
                        <td className="py-3 px-4 text-center border-r border-slate-200 text-blue-700 text-sm">
                          {reportCardData.academics.total_marks_obtained}
                        </td>
                        <td className="py-3 px-4 text-center border-r border-slate-200 text-sm">
                          {reportCardData.academics.overall_percentage.toFixed(1)}%
                        </td>
                        <td className="py-3 px-4 text-center border-r border-slate-200 text-indigo-700 text-sm">
                          {reportCardData.academics.overall_grade}
                        </td>
                        <td className="py-3 px-4 text-center text-emerald-700">
                          {reportCardData.academics.overall_percentage >= 33 ? "PASS" : "FAIL"}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>

                {/* Section Rank & Broadsheet Badge */}
                <div className="flex flex-wrap items-center justify-between gap-4 p-4 rounded-xl border border-slate-200 bg-slate-50 text-xs">
                  <div>
                    <span className="font-bold text-slate-700">Section Standing:</span>{" "}
                    {reportCardData.academics.section_rank !== null ? (
                      <span className="font-black text-slate-900">
                        Rank #{reportCardData.academics.section_rank} of{" "}
                        {reportCardData.academics.total_students_in_section} students
                      </span>
                    ) : (
                      <span className="text-slate-500 italic">Partial Evaluation</span>
                    )}
                  </div>
                  <div>
                    <span className="font-bold text-slate-700">Cumulative GPA:</span>{" "}
                    <span className="font-black text-indigo-700">
                      {reportCardData.academics.overall_grade_point.toFixed(1)} / 10.0
                    </span>
                  </div>
                </div>

                {/* Class Teacher Remarks & Signatures */}
                <div className="space-y-4 pt-2">
                  <div className="p-4 rounded-xl border border-blue-200 bg-blue-50/30 text-xs">
                    <span className="font-black text-slate-900 block mb-1">
                      Class Teacher Remarks:
                    </span>
                    <p className="text-slate-700 italic">
                      &ldquo;
                      {reportCardData.academics.homeroom_remarks ||
                        "No remarks recorded."}
                      &rdquo;
                    </p>
                  </div>

                  {/* Signature Blocks */}
                  <div className="grid grid-cols-3 gap-8 pt-10 text-center text-xs">
                    <div className="border-t border-slate-400 pt-2">
                      <p className="font-bold text-slate-800">
                        {reportCardData.student.class_teacher_name || "—"}
                      </p>
                      <p className="text-[10px] text-slate-500">Class Teacher</p>
                    </div>
                    <div className="border-t border-slate-400 pt-2">
                      <p className="font-bold text-slate-800">Controller of Examinations</p>
                      <p className="text-[10px] text-slate-500">Evaluation Board</p>
                    </div>
                    <div className="border-t border-slate-400 pt-2">
                      <p className="font-bold text-slate-800">Principal</p>
                      <p className="text-[10px] text-slate-500">Seal &amp; Signature</p>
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
