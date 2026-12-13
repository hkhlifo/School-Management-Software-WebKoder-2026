"use client";

import React, { useState, useEffect, useCallback, useMemo } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import {
  Users,
  Search,
  Filter,
  Download,
  Award,
  BookOpen,
  Calendar,
  AlertTriangle,
  ChevronRight,
  X,
  FileText,
  Phone,
  Mail,
  GraduationCap,
  Percent,
  CheckCircle2,
  Clock,
  ShieldCheck,
  RefreshCw,
  Loader2,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";
import { sanitizeCsvCell } from "@/lib/csv";

interface AuthorizedSection {
  section_id: string;
  section_name: string;
  class_id: string;
  class_name: string;
  display_label: string;
  student_count: number;
  is_class_teacher: boolean;
  role_in_section: "CLASS_TEACHER" | "SUBJECT_TEACHER" | "BOTH";
  subjects_taught: string[];
}

interface StudentItem {
  student_id: string;
  enrollment_id: string;
  admission_number: string;
  roll_number: string;
  full_name: string;
  gender: string;
  date_of_birth: string | null;
  class_id: string;
  class_name: string;
  section_id: string;
  section_name: string;
  is_homeroom: boolean;
  guardian_name: string;
  guardian_phone: string;
  guardian_relation: string;
  attendance_percentage: number;
  is_chronic_absentee: boolean;
  exam_average: number;
}

interface ReportCardData {
  school_profile?: SchoolProfile | null;
  student: {
    student_id: string;
    admission_number: string;
    full_name: string;
    roll_number: string;
    gender: string;
    date_of_birth: string | null;
    class_id: string;
    class_name: string;
    section_id: string;
    section_name: string;
    student_email: string;
    guardian_name: string;
    guardian_phone: string;
    guardian_email: string;
    guardian_relation: string;
  };
  attendance: {
    overall_percentage: number;
    total_days: number;
    present_days: number;
    absent_days: number;
    late_days: number;
    is_chronic_absentee: boolean;
    recent_records: Array<{
      id: string;
      date: string;
      status: string;
      attendance_credit: number;
      remarks: string;
    }>;
  };
  academics: {
    overall_percentage: number;
    total_marks_obtained: number;
    total_max_marks: number;
    records: Array<{
      mark_id: string;
      offering_id: string;
      subject_name: string;
      subject_code: string;
      term_name: string;
      marks_obtained: number;
      max_marks: number;
      percentage: number;
      grade_letter: string;
      is_passing: boolean;
      is_taught_by_me: boolean;
    }>;
  };
}

export default function TeacherStudentsPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialSection = searchParams.get("section_id") || "";

  const [sections, setSections] = useState<AuthorizedSection[]>([]);
  const [selectedSection, setSelectedSection] = useState<string>(initialSection);
  const [students, setStudents] = useState<StudentItem[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [loadingSections, setLoadingSections] = useState(true);
  const [loadingStudents, setLoadingStudents] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Report Card Modal State
  const [selectedStudentId, setSelectedStudentId] = useState<string | null>(null);
  const [reportCard, setReportCard] = useState<ReportCardData | null>(null);
  const [loadingReportCard, setLoadingReportCard] = useState(false);
  const [reportCardError, setReportCardError] = useState<string | null>(null);

  // Fetch Authorized Sections on mount
  useEffect(() => {
    async function fetchSections() {
      setLoadingSections(true);
      setError(null);
      try {
        const res = await fetch("/api/v1/teacher/students/sections");
        if (!res.ok) {
          throw new Error("Failed to load authorized sections.");
        }
        const json = await res.json();
        const secs: AuthorizedSection[] = json.data || [];
        setSections(secs);

        // If URL param matches an authorized section, use it; otherwise default to "" (All Assigned)
        if (initialSection && secs.some((s) => s.section_id === initialSection)) {
          setSelectedSection(initialSection);
        }
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Error loading section directory.");
      } finally {
        setLoadingSections(false);
      }
    }
    fetchSections();
  }, [initialSection]);

  // Fetch Students when selectedSection changes
  const fetchStudents = useCallback(async () => {
    setLoadingStudents(true);
    setError(null);
    try {
      const url = selectedSection
        ? `/api/v1/teacher/students?section_id=${encodeURIComponent(selectedSection)}`
        : "/api/v1/teacher/students";
      const res = await fetch(url);
      if (!res.ok) {
        if (res.status === 403) {
          throw new Error("Access forbidden: You do not teach or manage this section.");
        }
        throw new Error("Failed to fetch student roster.");
      }
      const json = await res.json();
      setStudents(json.data || []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Error fetching students.");
    } finally {
      setLoadingStudents(false);
    }
  }, [selectedSection]);

  useEffect(() => {
    if (!loadingSections) {
      fetchStudents();
    }
  }, [selectedSection, loadingSections, fetchStudents]);

  // Handle section switcher
  const handleSectionChange = (secId: string) => {
    setSelectedSection(secId);
    if (secId) {
      router.replace(`/teacher/students?section_id=${encodeURIComponent(secId)}`);
    } else {
      router.replace("/teacher/students");
    }
  };

  // Filter students by local search query
  const filteredStudents = useMemo(() => {
    if (!searchQuery.trim()) return students;
    const q = searchQuery.toLowerCase().trim();
    return students.filter(
      (s) =>
        s.full_name.toLowerCase().includes(q) ||
        s.admission_number.toLowerCase().includes(q) ||
        s.roll_number.toLowerCase().includes(q) ||
        s.guardian_name.toLowerCase().includes(q)
    );
  }, [students, searchQuery]);

  // CSV Export
  const handleExportCSV = () => {
    if (filteredStudents.length === 0) return;
    const headers = [
      "Roll No",
      "Admission No",
      "Full Name",
      "Class",
      "Section",
      "Homeroom Duty",
      "Guardian Name",
      "Guardian Phone",
      "Attendance %",
      "Chronic Absentee",
      "Academic Avg %",
    ];
    const rows = filteredStudents.map((s) => [
      sanitizeCsvCell(s.roll_number),
      sanitizeCsvCell(s.admission_number),
      sanitizeCsvCell(s.full_name),
      sanitizeCsvCell(s.class_name),
      sanitizeCsvCell(s.section_name),
      sanitizeCsvCell(s.is_homeroom ? "YES" : "NO"),
      sanitizeCsvCell(s.guardian_name),
      sanitizeCsvCell(s.guardian_phone),
      sanitizeCsvCell(`${s.attendance_percentage}%`),
      sanitizeCsvCell(s.is_chronic_absentee ? "YES" : "NO"),
      sanitizeCsvCell(`${s.exam_average}%`),
    ]);
    const csvContent = "data:text/csv;charset=utf-8," + [headers.join(","), ...rows.map((e) => e.join(","))].join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    const secName = selectedSection
      ? sections.find((s) => s.section_id === selectedSection)?.display_label.replace(/\s+/g, "_")
      : "all_assigned";
    link.setAttribute("download", `student_roster_${secName}_${new Date().toISOString().split("T")[0]}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  // Open Student Report Card Modal
  const openReportCard = async (studentId: string) => {
    setSelectedStudentId(studentId);
    setReportCard(null);
    setReportCardError(null);
    setLoadingReportCard(true);
    try {
      const res = await fetch(`/api/v1/teacher/students/${encodeURIComponent(studentId)}/report-card`);
      if (!res.ok) {
        if (res.status === 403) {
          throw new Error("Access forbidden: You do not teach or manage this student.");
        }
        throw new Error("Failed to load student report card.");
      }
      const json = await res.json();
      setReportCard(json.data);
    } catch (err: unknown) {
      setReportCardError(err instanceof Error ? err.message : "Error loading academic report card.");
    } finally {
      setLoadingReportCard(false);
    }
  };

  const closeReportCard = () => {
    setSelectedStudentId(null);
    setReportCard(null);
    setReportCardError(null);
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">Student Roster</h1>
            <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-semibold">
              Scoped Faculty Access
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Authoritative directory for students enrolled in your assigned sections
          </p>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2">
          <button
            onClick={() => fetchStudents()}
            disabled={loadingStudents}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium text-slate-600 bg-white border border-slate-200 rounded-xl hover:bg-slate-50 shadow-2xs transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loadingStudents ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </button>
          <button
            onClick={handleExportCSV}
            disabled={filteredStudents.length === 0}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-xl hover:bg-indigo-700 shadow-xs shadow-indigo-100 disabled:opacity-50 transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Export Roster CSV</span>
          </button>
        </div>
      </div>

      {/* Scope Filtering & Search Matrix */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs space-y-3">
        {/* Section Pills Selector */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-700 uppercase tracking-wider flex items-center gap-1.5">
              <Filter className="w-3.5 h-3.5 text-slate-400" />
              <span>Select Authorized Section</span>
            </span>
            <span className="text-[11px] text-slate-400 font-medium">
              {sections.length} {sections.length === 1 ? "Section" : "Sections"} Assigned
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => handleSectionChange("")}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium transition-all ${
                selectedSection === ""
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              All My Sections
            </button>
            {sections.map((sec) => {
              const isSelected = selectedSection === sec.section_id;
              return (
                <button
                  key={sec.section_id}
                  onClick={() => handleSectionChange(sec.section_id)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-all ${
                    isSelected
                      ? "bg-indigo-600 text-white shadow-xs shadow-indigo-100"
                      : "bg-slate-50 border border-slate-200 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {sec.is_class_teacher ? (
                    <Award className={`w-3.5 h-3.5 ${isSelected ? "text-amber-300" : "text-amber-500"}`} />
                  ) : (
                    <BookOpen className={`w-3.5 h-3.5 ${isSelected ? "text-indigo-200" : "text-slate-400"}`} />
                  )}
                  <span>{sec.display_label}</span>
                  <span
                    className={`text-[10px] px-1.5 py-0.2 rounded-full font-bold ${
                      isSelected ? "bg-white/20 text-white" : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {sec.student_count}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Search Bar */}
        <div className="relative pt-1 border-t border-slate-100">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-4" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search students by name, roll number, or admission number..."
            className="w-full pl-9 pr-4 py-2 text-xs bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all text-slate-800 placeholder-slate-400"
          />
          {searchQuery && (
            <button
              onClick={() => setSearchQuery("")}
              className="absolute right-3 top-4 text-slate-400 hover:text-slate-600 text-xs"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Error Banner */}
      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-2xl text-rose-700 text-xs flex items-center gap-3">
          <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {/* Scoped Student Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xs overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-slate-500" />
            <h2 className="text-sm font-semibold text-slate-800">
              {selectedSection
                ? `Students in ${sections.find((s) => s.section_id === selectedSection)?.display_label || "Selected Section"}`
                : "All Assigned Students"}
            </h2>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-xs font-mono font-medium">
              {filteredStudents.length} {filteredStudents.length === 1 ? "Student" : "Students"}
            </span>
          </div>
          {selectedSection && (
            <span className="text-[11px] font-medium text-slate-500">
              {sections.find((s) => s.section_id === selectedSection)?.is_class_teacher
                ? "Homeroom Section (Class Teacher)"
                : "Subject Section"}
            </span>
          )}
        </div>

        {loadingStudents ? (
          <div className="p-12 flex flex-col items-center justify-center text-slate-400 gap-2">
            <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
            <span className="text-xs">Loading scoped student roster...</span>
          </div>
        ) : filteredStudents.length === 0 ? (
          <div className="p-12 text-center text-slate-400">
            <Users className="w-8 h-8 mx-auto mb-2 opacity-40" />
            <p className="text-xs font-medium text-slate-600">No students found matching your scope or filter.</p>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Verify your Principal section assignments or clear your search query.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50/70 border-b border-slate-200/80 text-[11px] font-semibold text-slate-600 uppercase tracking-wider">
                  <th className="py-3 px-4">Roll No</th>
                  <th className="py-3 px-4">Admission No</th>
                  <th className="py-3 px-4">Student Name</th>
                  <th className="py-3 px-4">Class - Section</th>
                  <th className="py-3 px-4">Guardian Contact</th>
                  <th className="py-3 px-4 text-center">Attendance %</th>
                  <th className="py-3 px-4 text-center">Academic Avg</th>
                  <th className="py-3 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium text-slate-700">
                {filteredStudents.map((student) => {
                  const isChronic = student.is_chronic_absentee;
                  return (
                    <tr
                      key={student.student_id}
                      onClick={() => openReportCard(student.student_id)}
                      className="hover:bg-indigo-50/40 transition-colors cursor-pointer group"
                    >
                      <td className="py-3.5 px-4 font-mono font-bold text-slate-800">
                        {student.roll_number !== "-" ? student.roll_number : "—"}
                      </td>
                      <td className="py-3.5 px-4 font-mono text-slate-500 text-[11px]">
                        {student.admission_number}
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-slate-900 group-hover:text-indigo-600 transition-colors">
                            {student.full_name}
                          </span>
                        </div>
                      </td>
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-1.5">
                          <span>
                            {student.class_name} - {student.section_name}
                          </span>
                          {student.is_homeroom && (
                            <span className="px-1.5 py-0.2 rounded-sm bg-purple-50 text-purple-700 border border-purple-200 text-[10px] font-bold">
                              HR
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-3.5 px-4 text-slate-600">
                        <div>
                          <span className="font-medium text-slate-900 block leading-tight">
                            {student.guardian_name}
                          </span>
                          <span className="text-[11px] text-slate-500 font-mono">
                            {student.guardian_phone}
                          </span>
                        </div>
                      </td>
                      <td className="py-3.5 px-4 text-center">
                        <span
                          className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold ${
                            isChronic
                              ? "bg-rose-50 text-rose-700 border border-rose-200"
                              : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                          }`}
                        >
                          {student.attendance_percentage}%
                          {isChronic && <AlertTriangle className="w-3 h-3 text-rose-600" />}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-center">
                        <span className="font-bold text-slate-800 font-mono">
                          {student.exam_average > 0 ? `${student.exam_average}%` : "—"}
                        </span>
                      </td>
                      <td className="py-3.5 px-4 text-right">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            openReportCard(student.student_id);
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 text-[11px] font-semibold text-indigo-600 bg-indigo-50 hover:bg-indigo-100 rounded-lg transition-colors"
                        >
                          <span>Report Card</span>
                          <ChevronRight className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Interactive Student Academic Profile / Report Card Modal */}
      {selectedStudentId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4 overflow-y-auto">
          <div className="bg-white rounded-2xl max-w-3xl w-full p-6 shadow-2xl border border-slate-100 my-8 animate-in fade-in zoom-in-95 duration-150">
            {/* Modal Header */}
            <div className="flex items-start justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-indigo-50 border border-indigo-100 text-indigo-600 rounded-xl">
                  <GraduationCap className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 text-base tracking-tight">Student Academic Profile</h3>
                  <p className="text-xs text-slate-500">Live academic evaluation & attendance breakdown</p>
                </div>
              </div>
              <button
                onClick={closeReportCard}
                className="p-1.5 text-slate-400 hover:text-slate-600 hover:bg-slate-100 rounded-lg transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Content */}
            {loadingReportCard ? (
              <div className="p-16 flex flex-col items-center justify-center text-slate-400 gap-2">
                <Loader2 className="w-7 h-7 animate-spin text-indigo-600" />
                <span className="text-xs">Loading comprehensive report card...</span>
              </div>
            ) : reportCardError ? (
              <div className="my-6 p-4 bg-rose-50 border border-rose-200 rounded-xl text-rose-700 text-xs flex items-center gap-3">
                <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
                <span>{reportCardError}</span>
              </div>
            ) : reportCard ? (
              <div className="mt-5 space-y-6">
                {reportCard.school_profile && (
                  <div className="text-center pb-3 border-b border-slate-200 space-y-0.5">
                    <h4 className="text-base font-black text-slate-900 uppercase tracking-wide">
                      {reportCard.school_profile.name}
                    </h4>
                    <p className="text-[11px] text-slate-500">
                      {[
                        reportCard.school_profile.school_code &&
                          `School Code: ${reportCard.school_profile.school_code}`,
                        reportCard.school_profile.affiliation_number &&
                          `Affiliation: ${reportCard.school_profile.affiliation_number}`,
                      ]
                        .filter(Boolean)
                        .join(" • ")}
                    </p>
                  </div>
                )}
                {/* Student Personal & Guardian Bio Grid */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {/* Identity Box */}
                  <div className="p-4 bg-slate-50/80 rounded-xl border border-slate-200/80 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-sm text-slate-900">{reportCard.student.full_name}</span>
                      <span className="font-mono text-xs px-2 py-0.5 rounded-sm bg-slate-200 text-slate-700">
                        {reportCard.student.admission_number}
                      </span>
                    </div>
                    <div className="text-xs text-slate-600 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400">Class & Section:</span>
                        <span className="font-semibold text-slate-800">
                          {reportCard.student.class_name} - {reportCard.student.section_name}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400">Roll Number:</span>
                        <span className="font-mono font-bold text-slate-800">{reportCard.student.roll_number}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400">Gender / DOB:</span>
                        <span>
                          {reportCard.student.gender} • {reportCard.student.date_of_birth || "N/A"}
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Guardian Emergency Contact Box */}
                  <div className="p-4 bg-slate-50/80 rounded-xl border border-slate-200/80 space-y-2">
                    <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider block">
                      Primary Guardian Information
                    </span>
                    <div className="text-xs text-slate-700 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400">Guardian Name:</span>
                        <span className="font-semibold text-slate-900">{reportCard.student.guardian_name}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400">Relation:</span>
                        <span className="font-medium text-slate-700">{reportCard.student.guardian_relation}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-slate-400 flex items-center gap-1">
                          <Phone className="w-3 h-3 text-slate-400" /> Phone:
                        </span>
                        <span className="font-mono font-semibold text-indigo-600">
                          {reportCard.student.guardian_phone}
                        </span>
                      </div>
                      {reportCard.student.guardian_email && reportCard.student.guardian_email !== "-" && (
                        <div className="flex items-center justify-between">
                          <span className="text-slate-400 flex items-center gap-1">
                            <Mail className="w-3 h-3 text-slate-400" /> Email:
                          </span>
                          <span className="font-mono text-slate-600 truncate max-w-[180px]">
                            {reportCard.student.guardian_email}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Attendance Telemetry Row */}
                <div className="p-4 bg-indigo-50/40 border border-indigo-100 rounded-xl space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Calendar className="w-4 h-4 text-indigo-600" />
                      <span className="text-xs font-bold text-slate-800">Attendance Telemetry</span>
                    </div>
                    {reportCard.attendance.is_chronic_absentee ? (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 border border-rose-200 text-[10px] font-bold">
                        <AlertTriangle className="w-3 h-3 text-rose-600" />
                        Chronic Absentee (&lt; 75%)
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 border border-emerald-200 text-[10px] font-bold">
                        <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                        Eligible for Exams (&ge; 75%)
                      </span>
                    )}
                  </div>

                  <div className="grid grid-cols-4 gap-2 text-center text-xs">
                    <div className="p-2.5 bg-white rounded-lg border border-slate-200/70">
                      <span className="text-[10px] text-slate-400 block font-medium">Recorded Days</span>
                      <span className="text-sm font-bold text-slate-800 font-mono">
                        {reportCard.attendance.total_days}
                      </span>
                    </div>
                    <div className="p-2.5 bg-white rounded-lg border border-slate-200/70">
                      <span className="text-[10px] text-slate-400 block font-medium">Present Days</span>
                      <span className="text-sm font-bold text-emerald-600 font-mono">
                        {reportCard.attendance.present_days}
                      </span>
                    </div>
                    <div className="p-2.5 bg-white rounded-lg border border-slate-200/70">
                      <span className="text-[10px] text-slate-400 block font-medium">Absent Days</span>
                      <span className="text-sm font-bold text-rose-600 font-mono">
                        {reportCard.attendance.absent_days}
                      </span>
                    </div>
                    <div className="p-2.5 bg-white rounded-lg border border-slate-200/70">
                      <span className="text-[10px] text-slate-400 block font-medium">Overall Rate</span>
                      <span
                        className={`text-sm font-bold font-mono ${
                          reportCard.attendance.is_chronic_absentee ? "text-rose-600" : "text-emerald-600"
                        }`}
                      >
                        {reportCard.attendance.overall_percentage}%
                      </span>
                    </div>
                  </div>
                </div>

                {/* Subject-Wise Assessment Marks & Grades Table */}
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                      <FileText className="w-4 h-4 text-slate-500" />
                      <span>Examination Performance</span>
                    </span>
                    <span className="text-xs font-bold text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-md border border-indigo-100">
                      Overall: {reportCard.academics.overall_percentage}%
                    </span>
                  </div>

                  {reportCard.academics.records.length === 0 ? (
                    <div className="p-6 bg-slate-50 rounded-xl text-center text-slate-400 text-xs">
                      No assessment marks recorded yet for this student in the current session.
                    </div>
                  ) : (
                    <div className="border border-slate-200 rounded-xl overflow-hidden">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="bg-slate-50 border-b border-slate-200 text-[10px] font-semibold text-slate-500 uppercase tracking-wider">
                            <th className="py-2.5 px-3">Subject</th>
                            <th className="py-2.5 px-3">Term</th>
                            <th className="py-2.5 px-3 text-center">Score</th>
                            <th className="py-2.5 px-3 text-center">Max Marks</th>
                            <th className="py-2.5 px-3 text-center">Percentage</th>
                            <th className="py-2.5 px-3 text-center">Grade</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 font-medium text-slate-700">
                          {reportCard.academics.records.map((rec) => (
                            <tr
                              key={rec.mark_id}
                              className={rec.is_taught_by_me ? "bg-indigo-50/30" : ""}
                            >
                              <td className="py-2.5 px-3">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-semibold text-slate-900">{rec.subject_name}</span>
                                  {rec.is_taught_by_me && (
                                    <span className="px-1.5 py-0.2 rounded-sm bg-indigo-100 text-indigo-700 text-[10px] font-bold">
                                      Taught by you
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="py-2.5 px-3 text-slate-600">{rec.term_name}</td>
                              <td className="py-2.5 px-3 text-center font-mono font-bold text-slate-900">
                                {rec.marks_obtained}
                              </td>
                              <td className="py-2.5 px-3 text-center font-mono text-slate-500">
                                {rec.max_marks}
                              </td>
                              <td className="py-2.5 px-3 text-center font-mono">
                                <span
                                  className={`font-bold ${
                                    rec.is_passing ? "text-slate-800" : "text-rose-600"
                                  }`}
                                >
                                  {rec.percentage}%
                                </span>
                              </td>
                              <td className="py-2.5 px-3 text-center">
                                <span
                                  className={`inline-block px-2 py-0.5 rounded text-[10px] font-bold ${
                                    rec.is_passing
                                      ? "bg-slate-100 text-slate-800"
                                      : "bg-rose-100 text-rose-800"
                                  }`}
                                >
                                  {rec.grade_letter}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            ) : null}

            {/* Modal Footer */}
            <div className="mt-6 pt-4 border-t border-slate-100 flex justify-end">
              <button
                onClick={closeReportCard}
                className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold rounded-xl transition-colors"
              >
                Close Report Card
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
