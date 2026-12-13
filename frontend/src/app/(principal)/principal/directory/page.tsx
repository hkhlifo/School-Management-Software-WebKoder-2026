"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  Users,
  UserCheck,
  Search,
  Filter,
  Loader2,
  AlertCircle,
  GraduationCap,
  Briefcase,
  Phone,
  Mail,
  BookOpen,
  Calendar,
  Percent,
  X,
  FileText,
  Clock,
  TrendingUp,
  ShieldAlert,
  CheckCircle2,
  ChevronRight,
  RotateCcw,
  Edit2,
  UserPlus,
  UserMinus,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface StudentRecord {
  id: string;
  admission_number: string;
  name: string;
  email: string;
  class_id: string | null;
  class_name: string;
  section_id: string | null;
  section_name: string;
  roll_number: string;
  guardian_name: string;
  guardian_phone: string;
  status: string;
  attendance_pct: number;
  average_marks_pct: number;
}

interface TeacherRecord {
  id: string;
  user_id: string;
  employee_code: string;
  name: string;
  email: string;
  designation: string;
  department: string;
  employment_status: string;
  assigned_class_teacher_section: string | null;
  assigned_class_teacher_section_id: string | null;
  assigned_subjects_count: number;
  weekly_periods_load: number;
}

interface ClassOption {
  id: string;
  name: string;
  order_index: number;
  sections: Array<{ id: string; name: string }>;
}

interface StudentReportCardData {
  school_profile?: SchoolProfile | null;
  student: {
    id: string;
    admission_number: string;
    name: string;
    email: string;
    phone: string;
    class_id: string | null;
    class_name: string;
    section_id: string | null;
    section_name: string;
    roll_number: string;
    guardian_name: string;
    guardian_phone: string;
    guardian_email: string;
    status: string;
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
  report_card: {
    overall_average_pct: number;
    overall_grade: string;
    total_subjects: number;
    marks: Array<{
      id: string;
      offering_id: string;
      subject_name: string;
      term_name: string;
      marks_obtained: number;
      max_marks: number;
      percentage: number;
      grade_letter: string;
      grade_point: number | null;
    }>;
  };
}

export default function DirectoryPage() {
  const [activeTab, setActiveTab] = useState<"students" | "teachers">("students");

  // Classes & Sections hierarchy for filtering
  const [classesList, setClassesList] = useState<ClassOption[]>([]);
  const [selectedClassId, setSelectedClassId] = useState("");
  const [selectedSectionId, setSelectedSectionId] = useState("");

  // Students state
  const [students, setStudents] = useState<StudentRecord[]>([]);
  const [studentsTotal, setStudentsTotal] = useState(0);
  const [studentSearch, setStudentSearch] = useState("");
  const [isStudentsLoading, setIsStudentsLoading] = useState(false);
  const [studentsError, setStudentsError] = useState<string | null>(null);

  // Student Report Card Modal state
  const [selectedStudentId, setSelectedStudentId] = useState<string | null>(null);
  const [reportCardData, setReportCardData] = useState<StudentReportCardData | null>(null);
  const [isReportCardLoading, setIsReportCardLoading] = useState(false);
  const [reportCardError, setReportCardError] = useState<string | null>(null);

  // Teachers state
  const [teachers, setTeachers] = useState<TeacherRecord[]>([]);
  const [teachersTotal, setTeachersTotal] = useState(0);
  const [teacherSearch, setTeacherSearch] = useState("");
  const [teacherStatus, setTeacherStatus] = useState("ACTIVE");
  const [isTeachersLoading, setIsTeachersLoading] = useState(false);
  const [teachersError, setTeachersError] = useState<string | null>(null);

  // Teacher Class Assignment Modal state
  const [selectedTeacherForAllocation, setSelectedTeacherForAllocation] = useState<TeacherRecord | null>(null);
  const [teacherAssignClassId, setTeacherAssignClassId] = useState("");
  const [teacherAssignSectionId, setTeacherAssignSectionId] = useState("");
  const [isSavingTeacherAssign, setIsSavingTeacherAssign] = useState(false);
  const [teacherAssignError, setTeacherAssignError] = useState<string | null>(null);
  const [teacherAssignSuccess, setTeacherAssignSuccess] = useState<string | null>(null);

  // Open teacher allocation modal
  const handleOpenTeacherAssignModal = (teacher: TeacherRecord) => {
    setSelectedTeacherForAllocation(teacher);
    setTeacherAssignClassId("");
    setTeacherAssignSectionId(teacher.assigned_class_teacher_section_id || "");
    setTeacherAssignError(null);
    setTeacherAssignSuccess(null);

    // If teacher already has an assigned section, try to preselect its class
    if (teacher.assigned_class_teacher_section_id) {
      for (const cls of classesList) {
        const found = cls.sections.find((s) => s.id === teacher.assigned_class_teacher_section_id);
        if (found) {
          setTeacherAssignClassId(cls.id);
          break;
        }
      }
    }
  };

  const handleSaveTeacherAllocation = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!selectedTeacherForAllocation) return;
    if (!teacherAssignSectionId) {
      setTeacherAssignError("Please select a target class and section.");
      return;
    }

    setIsSavingTeacherAssign(true);
    setTeacherAssignError(null);
    setTeacherAssignSuccess(null);

    try {
      const res = await fetch("/api/v1/principal/allocations/class-teacher", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: teacherAssignSectionId,
          teacher_id: selectedTeacherForAllocation.user_id,
        }),
      });

      const resData = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(resData?.detail || "Failed to assign teacher as Class Teacher.");
      }

      setTeacherAssignSuccess("Class teacher successfully assigned.");
      await fetchTeachers();

      setTimeout(() => {
        setSelectedTeacherForAllocation(null);
        setTeacherAssignSuccess(null);
      }, 900);
    } catch (err: unknown) {
      setTeacherAssignError(
        err instanceof Error ? err.message : "Error assigning class teacher."
      );
    } finally {
      setIsSavingTeacherAssign(false);
    }
  };

  const handleUnassignTeacherAllocation = async () => {
    if (!selectedTeacherForAllocation || !selectedTeacherForAllocation.assigned_class_teacher_section_id) return;

    setIsSavingTeacherAssign(true);
    setTeacherAssignError(null);
    setTeacherAssignSuccess(null);

    try {
      const res = await fetch(
        `/api/v1/principal/allocations/class-teacher/${selectedTeacherForAllocation.assigned_class_teacher_section_id}`,
        { method: "DELETE" }
      );
      if (!res.ok) {
        throw new Error("Failed to unassign class teacher.");
      }

      setTeacherAssignSuccess("Class teacher unassigned successfully.");
      await fetchTeachers();

      setTimeout(() => {
        setSelectedTeacherForAllocation(null);
        setTeacherAssignSuccess(null);
      }, 900);
    } catch (err: unknown) {
      setTeacherAssignError(
        err instanceof Error ? err.message : "Error unassigning teacher."
      );
    } finally {
      setIsSavingTeacherAssign(false);
    }
  };

  // Fetch Classes & Sections hierarchy
  useEffect(() => {
    fetch("/api/v1/principal/directory/classes-sections")
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data?.classes) {
          setClassesList(data.classes);
        }
      })
      .catch(() => {});
  }, []);

  // Fetch Students
  const fetchStudents = useCallback(async () => {
    setIsStudentsLoading(true);
    setStudentsError(null);
    try {
      const params = new URLSearchParams();
      if (studentSearch.trim()) params.append("search", studentSearch.trim());
      if (selectedClassId) params.append("class_id", selectedClassId);
      if (selectedSectionId) params.append("section_id", selectedSectionId);

      const res = await fetch(`/api/v1/principal/directory/students?${params.toString()}`);
      if (!res.ok) {
        const errData = await res.json().catch(() => null);
        throw new Error(errData?.detail || "Failed to load students roster.");
      }
      const data = await res.json();
      setStudents(data.students || []);
      setStudentsTotal(data.total || 0);
    } catch (err: unknown) {
      setStudentsError(err instanceof Error ? err.message : "Error loading students.");
    } finally {
      setIsStudentsLoading(false);
    }
  }, [studentSearch, selectedClassId, selectedSectionId]);

  // Fetch Teachers
  const fetchTeachers = useCallback(async () => {
    setIsTeachersLoading(true);
    setTeachersError(null);
    try {
      const params = new URLSearchParams();
      if (teacherSearch.trim()) params.append("search", teacherSearch.trim());
      if (teacherStatus && teacherStatus !== "ALL") params.append("employment_status", teacherStatus);

      const res = await fetch(`/api/v1/principal/directory/teachers?${params.toString()}`);
      if (!res.ok) {
        const errData = await res.json().catch(() => null);
        throw new Error(errData?.detail || "Failed to load faculty roster.");
      }
      const data = await res.json();
      setTeachers(data.teachers || []);
      setTeachersTotal(data.total || 0);
    } catch (err: unknown) {
      setTeachersError(err instanceof Error ? err.message : "Error loading teachers.");
    } finally {
      setIsTeachersLoading(false);
    }
  }, [teacherSearch, teacherStatus]);

  useEffect(() => {
    if (activeTab === "students") {
      fetchStudents();
    } else {
      fetchTeachers();
    }
  }, [activeTab, fetchStudents, fetchTeachers]);

  // Handle student click to inspect Report Card
  const handleOpenStudentReport = async (studentId: string) => {
    setSelectedStudentId(studentId);
    setReportCardData(null);
    setIsReportCardLoading(true);
    setReportCardError(null);

    try {
      const res = await fetch(`/api/v1/principal/directory/students/${studentId}/report-card`);
      if (!res.ok) {
        const err = await res.json().catch(() => null);
        throw new Error(err?.detail || "Failed to load student report card.");
      }
      const data = await res.json();
      setReportCardData(data);
    } catch (err: unknown) {
      setReportCardError(
        err instanceof Error ? err.message : "Error retrieving student records."
      );
    } finally {
      setIsReportCardLoading(false);
    }
  };

  // Find sections for the currently selected class
  const availableSections =
    classesList.find((c) => c.id === selectedClassId)?.sections || [];

  return (
    <div className="space-y-6">
      {/* Page Title & Navigation Tabs */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-2 border-b border-slate-200/80">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Institutional Directory
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Authoritative read-only rosters of active students and faculty registered by the Registrar.
          </p>
        </div>

        {/* Tab Controls */}
        <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-xl border border-slate-200/60 self-start sm:self-auto">
          <button
            onClick={() => setActiveTab("students")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
              activeTab === "students"
                ? "bg-white text-indigo-700 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Users className="w-4 h-4" />
            <span>Students Roster</span>
            <span className="ml-1 px-1.5 py-0.2 bg-slate-200 text-slate-700 rounded-full text-[10px]">
              {studentsTotal}
            </span>
          </button>
          <button
            onClick={() => setActiveTab("teachers")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
              activeTab === "teachers"
                ? "bg-white text-indigo-700 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <UserCheck className="w-4 h-4" />
            <span>Faculty Roster</span>
            <span className="ml-1 px-1.5 py-0.2 bg-slate-200 text-slate-700 rounded-full text-[10px]">
              {teachersTotal}
            </span>
          </button>
        </div>
      </div>

      {/* ===================== TAB 1: STUDENTS ===================== */}
      {activeTab === "students" && (
        <div className="space-y-4">
          {/* Enhanced Filter Bar: Search + Class Selector + Section Selector */}
          <div className="flex flex-col md:flex-row items-center justify-between gap-3 bg-white p-3.5 rounded-2xl border border-slate-200/80 shadow-xs">
            <div className="flex flex-col sm:flex-row items-center gap-2.5 w-full md:w-auto flex-1">
              {/* Search Bar */}
              <div className="relative w-full sm:w-64">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5 pointer-events-none" />
                <input
                  type="text"
                  value={studentSearch}
                  onChange={(e) => setStudentSearch(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && fetchStudents()}
                  placeholder="Search by name, admission #..."
                  className="w-full pl-9 pr-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              {/* Class Dropdown */}
              <div className="w-full sm:w-44">
                <select
                  value={selectedClassId}
                  onChange={(e) => {
                    setSelectedClassId(e.target.value);
                    setSelectedSectionId(""); // Reset section when class changes
                  }}
                  className="w-full px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 font-medium focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                >
                  <option value="">All Classes</option>
                  {classesList.map((cls) => (
                    <option key={cls.id} value={cls.id}>
                      {cls.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Section Dropdown */}
              <div className="w-full sm:w-40">
                <select
                  value={selectedSectionId}
                  onChange={(e) => setSelectedSectionId(e.target.value)}
                  disabled={!selectedClassId}
                  className="w-full px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 font-medium focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 disabled:opacity-50"
                >
                  <option value="">All Sections</option>
                  {availableSections.map((sec) => (
                    <option key={sec.id} value={sec.id}>
                      {sec.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Reset Filters */}
              {(selectedClassId || selectedSectionId || studentSearch) && (
                <button
                  onClick={() => {
                    setSelectedClassId("");
                    setSelectedSectionId("");
                    setStudentSearch("");
                  }}
                  className="p-1.5 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-xl transition-colors cursor-pointer"
                  title="Reset Filters"
                >
                  <RotateCcw className="w-4 h-4" />
                </button>
              )}
            </div>

            <div className="flex items-center gap-2 w-full md:w-auto justify-end">
              <span className="text-xs text-slate-400 font-medium">
                Click any student row to view Report Card
              </span>
              <button
                onClick={fetchStudents}
                disabled={isStudentsLoading}
                className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5 shadow-xs disabled:opacity-60 cursor-pointer"
              >
                {isStudentsLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>Apply</span>
              </button>
            </div>
          </div>

          {/* Error Notice */}
          {studentsError && (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{studentsError}</span>
            </div>
          )}

          {/* Table */}
          <div className="bg-white border border-slate-200/80 rounded-2xl shadow-xs overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm text-slate-600">
                <thead className="bg-slate-50/70 border-b border-slate-100 text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
                  <tr>
                    <th className="px-5 py-3">Admission #</th>
                    <th className="px-5 py-3">Student Name</th>
                    <th className="px-5 py-3">Class & Section</th>
                    <th className="px-5 py-3 text-center">Roll #</th>
                    <th className="px-5 py-3">Guardian</th>
                    <th className="px-5 py-3 text-center">Attendance</th>
                    <th className="px-5 py-3 text-center">Exam Avg</th>
                    <th className="px-5 py-3 text-center">Status</th>
                    <th className="px-5 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {students.map((st) => (
                    <tr
                      key={st.id}
                      onClick={() => handleOpenStudentReport(st.id)}
                      className="hover:bg-indigo-50/40 transition-colors cursor-pointer group"
                    >
                      <td className="px-5 py-3 font-mono font-medium text-slate-900 group-hover:text-indigo-600">
                        {st.admission_number}
                      </td>
                      <td className="px-5 py-3">
                        <div className="font-semibold text-slate-900 group-hover:text-indigo-700">
                          {st.name}
                        </div>
                        {st.email && <div className="text-[11px] text-slate-400">{st.email}</div>}
                      </td>
                      <td className="px-5 py-3">
                        <span className="font-medium text-slate-800">{st.class_name}</span>
                        {st.section_name && st.section_name !== "-" && (
                          <span className="ml-1.5 px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-mono text-[10px]">
                            {st.section_name}
                          </span>
                        )}
                      </td>
                      <td className="px-5 py-3 text-center font-mono text-slate-700">
                        {st.roll_number}
                      </td>
                      <td className="px-5 py-3">
                        <div className="text-slate-800">{st.guardian_name}</div>
                        {st.guardian_phone !== "-" && (
                          <div className="text-[11px] text-slate-400 font-mono">
                            {st.guardian_phone}
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-3 text-center">
                        <span
                          className={`font-semibold ${
                            st.attendance_pct >= 75
                              ? "text-emerald-700"
                              : "text-rose-600 font-bold"
                          }`}
                        >
                          {st.attendance_pct}%
                        </span>
                      </td>
                      <td className="px-5 py-3 text-center">
                        <span className="font-semibold text-purple-700">
                          {st.average_marks_pct}%
                        </span>
                      </td>
                      <td className="px-5 py-3 text-center">
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-100">
                          {st.status}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right">
                        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-indigo-600 group-hover:text-indigo-800 bg-indigo-50/60 px-2.5 py-1 rounded-lg">
                          <FileText className="w-3.5 h-3.5" />
                          <span>Report Card</span>
                        </span>
                      </td>
                    </tr>
                  ))}
                  {students.length === 0 && !isStudentsLoading && (
                    <tr>
                      <td colSpan={9} className="px-5 py-8 text-center text-xs text-slate-400">
                        No student records match the selected class, section, or search criteria.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ===================== TAB 2: FACULTY ===================== */}
      {activeTab === "teachers" && (
        <div className="space-y-4">
          {/* Filter Bar */}
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 bg-white p-3.5 rounded-2xl border border-slate-200/80 shadow-xs">
            <div className="relative w-full sm:w-80">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5 pointer-events-none" />
              <input
                type="text"
                value={teacherSearch}
                onChange={(e) => setTeacherSearch(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && fetchTeachers()}
                placeholder="Search faculty by name, code, dept..."
                className="w-full pl-9 pr-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
              />
            </div>

            <div className="flex items-center gap-2 w-full sm:w-auto">
              <select
                value={teacherStatus}
                onChange={(e) => setTeacherStatus(e.target.value)}
                className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
              >
                <option value="ACTIVE">Status: Active</option>
                <option value="ON_LEAVE">Status: On Leave</option>
                <option value="ALL">Status: All Records</option>
              </select>

              <button
                onClick={fetchTeachers}
                disabled={isTeachersLoading}
                className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5 shadow-xs disabled:opacity-60 cursor-pointer"
              >
                {isTeachersLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>Filter</span>
              </button>
            </div>
          </div>

          {/* Error Notice */}
          {teachersError && (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
              <span>{teachersError}</span>
            </div>
          )}

          {/* Table */}
          <div className="bg-white border border-slate-200/80 rounded-2xl shadow-xs overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm text-slate-600">
                <thead className="bg-slate-50/70 border-b border-slate-100 text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
                  <tr>
                    <th className="px-5 py-3">Employee Code</th>
                    <th className="px-5 py-3">Faculty Name</th>
                    <th className="px-5 py-3">Designation & Dept</th>
                    <th className="px-5 py-3">Class Teacher Section</th>
                    <th className="px-5 py-3 text-center">Assigned Subjects</th>
                    <th className="px-5 py-3 text-center">Weekly Load</th>
                    <th className="px-5 py-3 text-center">Status</th>
                    <th className="px-5 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {teachers.map((t) => (
                    <tr key={t.id} className="hover:bg-slate-50/60 transition-colors">
                      <td className="px-5 py-3 font-mono font-medium text-slate-900">
                        {t.employee_code}
                      </td>
                      <td className="px-5 py-3">
                        <div className="font-semibold text-slate-900">{t.name}</div>
                        {t.email && <div className="text-[11px] text-slate-400">{t.email}</div>}
                      </td>
                      <td className="px-5 py-3">
                        <div className="font-medium text-slate-800">{t.designation}</div>
                        <div className="text-[11px] text-slate-400">{t.department}</div>
                      </td>
                      <td className="px-5 py-3">
                        {t.assigned_class_teacher_section ? (
                          <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100">
                            {t.assigned_class_teacher_section}
                          </span>
                        ) : (
                          <span className="text-slate-400 italic text-[11px]">Unassigned</span>
                        )}
                      </td>
                      <td className="px-5 py-3 text-center font-bold text-slate-800">
                        {t.assigned_subjects_count}
                      </td>
                      <td className="px-5 py-3 text-center">
                        <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-slate-100 text-slate-700 font-mono">
                          {t.weekly_periods_load} periods
                        </span>
                      </td>
                      <td className="px-5 py-3 text-center">
                        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-100">
                          {t.employment_status}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right">
                        {t.assigned_class_teacher_section ? (
                          <button
                            onClick={() => handleOpenTeacherAssignModal(t)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-indigo-50 hover:text-indigo-700 text-slate-700 transition-colors border border-slate-200/80 cursor-pointer"
                          >
                            <Edit2 className="w-3.5 h-3.5 text-slate-500" />
                            <span>Edit Section</span>
                          </button>
                        ) : (
                          <button
                            onClick={() => handleOpenTeacherAssignModal(t)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-50 hover:bg-indigo-100 text-indigo-700 transition-colors border border-indigo-200 cursor-pointer"
                          >
                            <UserPlus className="w-3.5 h-3.5 text-indigo-600" />
                            <span>Assign Class</span>
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {teachers.length === 0 && !isTeachersLoading && (
                    <tr>
                      <td colSpan={8} className="px-5 py-8 text-center text-xs text-slate-400">
                        No faculty records found.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ===================== TEACHER CLASS ALLOCATION MODAL ===================== */}
      {selectedTeacherForAllocation && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-xl border border-slate-200 p-6 relative">
            <button
              onClick={() => setSelectedTeacherForAllocation(null)}
              className="absolute top-4 right-4 text-slate-400 hover:text-slate-600 p-1 cursor-pointer"
              aria-label="Close"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center gap-3 mb-4">
              <div className="p-2.5 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600">
                <UserCheck className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-semibold text-slate-900 text-base">
                  {selectedTeacherForAllocation.assigned_class_teacher_section
                    ? "Edit Class Teacher Assignment"
                    : "Assign as Class Teacher"}
                </h3>
                <p className="text-xs text-slate-500">
                  Faculty: <span className="font-semibold text-slate-800">{selectedTeacherForAllocation.name}</span> ({selectedTeacherForAllocation.employee_code} • {selectedTeacherForAllocation.department})
                </p>
              </div>
            </div>

            {teacherAssignError && (
              <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 shrink-0 text-rose-600" />
                <span>{teacherAssignError}</span>
              </div>
            )}

            {teacherAssignSuccess && (
              <div className="mb-4 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-700 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                <span>{teacherAssignSuccess}</span>
              </div>
            )}

            <form onSubmit={handleSaveTeacherAllocation} className="space-y-4">
              {/* Current Status banner */}
              <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/70 text-xs text-slate-600 flex items-center justify-between">
                <span>Current Section:</span>
                <span className="font-semibold text-slate-900">
                  {selectedTeacherForAllocation.assigned_class_teacher_section || "None (Unassigned)"}
                </span>
              </div>

              {/* Class Selector */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5 uppercase tracking-wider">
                  Select Target Class
                </label>
                <select
                  value={teacherAssignClassId}
                  onChange={(e) => {
                    setTeacherAssignClassId(e.target.value);
                    setTeacherAssignSectionId("");
                  }}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                >
                  <option value="">-- Choose Class --</option>
                  {classesList.map((cls) => (
                    <option key={cls.id} value={cls.id}>
                      {cls.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* Section Selector */}
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5 uppercase tracking-wider">
                  Select Target Section
                </label>
                <select
                  value={teacherAssignSectionId}
                  onChange={(e) => setTeacherAssignSectionId(e.target.value)}
                  disabled={!teacherAssignClassId}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 disabled:opacity-50"
                >
                  <option value="">-- Choose Section --</option>
                  {(classesList.find((c) => c.id === teacherAssignClassId)?.sections || []).map((sec) => (
                    <option key={sec.id} value={sec.id}>
                      {sec.name}
                    </option>
                  ))}
                </select>
                <p className="text-[11px] text-slate-400 mt-1.5">
                  Designating this teacher as Class Teacher maps them to the selected section for Session 2026-2027.
                </p>
              </div>

              {/* Action Buttons */}
              <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-3">
                {selectedTeacherForAllocation.assigned_class_teacher_section ? (
                  <button
                    type="button"
                    onClick={handleUnassignTeacherAllocation}
                    disabled={isSavingTeacherAssign}
                    className="px-3.5 py-2 text-xs font-semibold text-rose-600 hover:bg-rose-50 rounded-xl border border-rose-200 flex items-center gap-1.5 transition-colors disabled:opacity-50 cursor-pointer"
                  >
                    <UserMinus className="w-3.5 h-3.5" />
                    <span>Unassign</span>
                  </button>
                ) : (
                  <div />
                )}

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedTeacherForAllocation(null)}
                    disabled={isSavingTeacherAssign}
                    className="px-4 py-2 border border-slate-200 text-slate-700 rounded-xl text-xs font-semibold hover:bg-slate-50 cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isSavingTeacherAssign || !teacherAssignSectionId}
                    className="px-5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center gap-2 disabled:opacity-50 shadow-xs cursor-pointer"
                  >
                    {isSavingTeacherAssign && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    <span>{isSavingTeacherAssign ? "Saving..." : "Confirm Assignment"}</span>
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ===================== STUDENT DOSSIER & REPORT CARD MODAL ===================== */}
      {selectedStudentId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-2xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden relative max-h-[90vh] flex flex-col">
            {/* Modal Header */}
            <div className="p-6 border-b border-slate-100 flex items-center justify-between bg-slate-50/60">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600">
                  <GraduationCap className="w-6 h-6" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    {reportCardData?.student.name || "Student Report Card"}
                  </h3>
                  <p className="text-xs text-slate-500">
                    Admission #: <span className="font-mono font-semibold">{reportCardData?.student.admission_number || "..."}</span> • Class: <span className="font-semibold text-slate-700">{reportCardData?.student.class_name} - {reportCardData?.student.section_name}</span> (Roll #{reportCardData?.student.roll_number})
                  </p>
                </div>
              </div>
              <button
                onClick={() => setSelectedStudentId(null)}
                className="text-slate-400 hover:text-slate-600 p-1.5 rounded-lg hover:bg-slate-100 transition-colors cursor-pointer"
                aria-label="Close"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-6 overflow-y-auto space-y-6 flex-1">
              {isReportCardLoading && (
                <div className="flex flex-col items-center justify-center py-12 text-slate-400">
                  <Loader2 className="w-8 h-8 animate-spin text-indigo-600 mb-3" />
                  <p className="text-xs font-medium">Loading live attendance and examination cards...</p>
                </div>
              )}

              {reportCardError && (
                <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
                  <ShieldAlert className="w-4 h-4 shrink-0 text-rose-600" />
                  <span>{reportCardError}</span>
                </div>
              )}

              {reportCardData && (
                <>
                  {reportCardData.school_profile && (
                    <div className="p-3.5 bg-indigo-50/70 rounded-xl border border-indigo-200/80 flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-xs font-extrabold uppercase tracking-wider text-indigo-950 truncate">
                          {reportCardData.school_profile.name}
                        </p>
                        <p className="text-[11px] font-medium text-indigo-700 truncate">
                          Code: {reportCardData.school_profile.school_code}
                          {reportCardData.school_profile.affiliation_number
                            ? ` • Affil: ${reportCardData.school_profile.affiliation_number}`
                            : ''}
                        </p>
                      </div>
                    </div>
                  )}

                  {/* Guardian / Contact Snapshot */}
                  <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200/70 text-xs flex flex-wrap items-center justify-between gap-3 text-slate-600">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-slate-800">Primary Guardian:</span>
                      <span>{reportCardData.student.guardian_name}</span>
                    </div>
                    {reportCardData.student.guardian_phone !== "-" && (
                      <div className="flex items-center gap-1.5 font-mono text-slate-700">
                        <Phone className="w-3.5 h-3.5 text-slate-400" />
                        <span>{reportCardData.student.guardian_phone}</span>
                      </div>
                    )}
                    {reportCardData.student.email && (
                      <div className="flex items-center gap-1.5 text-slate-500">
                        <Mail className="w-3.5 h-3.5 text-slate-400" />
                        <span>{reportCardData.student.email}</span>
                      </div>
                    )}
                  </div>

                  {/* Section 1: Live Attendance Metric Card */}
                  <div className="bg-white border border-slate-200/80 rounded-xl p-4 shadow-xs">
                    <div className="flex items-center justify-between mb-3">
                      <div className="flex items-center gap-2">
                        <Clock className="w-4 h-4 text-indigo-600" />
                        <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                          Live Session Attendance
                        </h4>
                      </div>
                      {reportCardData.attendance.is_chronic_absentee ? (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-rose-50 text-rose-700 border border-rose-200 animate-pulse">
                          Chronic Absentee (&lt;75%)
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
                          Good Standing (≥75%)
                        </span>
                      )}
                    </div>

                    <div className="grid grid-cols-3 gap-3 mb-4">
                      <div className="p-3 bg-slate-50 rounded-xl border border-slate-100 text-center">
                        <div className="text-[11px] text-slate-400 font-medium">Overall Attendance</div>
                        <div
                          className={`text-xl font-bold mt-0.5 ${
                            reportCardData.attendance.overall_percentage >= 75
                              ? "text-emerald-700"
                              : "text-rose-600"
                          }`}
                        >
                          {reportCardData.attendance.overall_percentage}%
                        </div>
                      </div>
                      <div className="p-3 bg-slate-50 rounded-xl border border-slate-100 text-center">
                        <div className="text-[11px] text-slate-400 font-medium">Days Present</div>
                        <div className="text-xl font-bold text-slate-900 mt-0.5">
                          {reportCardData.attendance.present_days}
                        </div>
                      </div>
                      <div className="p-3 bg-slate-50 rounded-xl border border-slate-100 text-center">
                        <div className="text-[11px] text-slate-400 font-medium">Days Absent</div>
                        <div className="text-xl font-bold text-rose-600 mt-0.5">
                          {reportCardData.attendance.absent_days}
                        </div>
                      </div>
                    </div>

                    {/* Recent Attendance Log Snippet */}
                    <div>
                      <div className="text-[11px] font-semibold text-slate-600 mb-2">
                        Recent Attendance Activity (Last 10 Records):
                      </div>
                      <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
                        {reportCardData.attendance.recent_records.slice(0, 10).map((rec) => (
                          <div
                            key={rec.id}
                            className={`px-2 py-1 rounded text-[10px] font-mono font-medium border flex items-center gap-1.5 ${
                              rec.status === "PRESENT"
                                ? "bg-emerald-50/70 border-emerald-200 text-emerald-700"
                                : rec.status === "ABSENT"
                                ? "bg-rose-50 border-rose-200 text-rose-700"
                                : "bg-amber-50 border-amber-200 text-amber-700"
                            }`}
                          >
                            <span>{rec.date}</span>
                            <span className="font-bold">{rec.status}</span>
                          </div>
                        ))}
                        {reportCardData.attendance.recent_records.length === 0 && (
                          <div className="text-xs text-slate-400 italic">No attendance records logged yet.</div>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Section 2: Examination Marks & Report Card */}
                  <div className="bg-white border border-slate-200/80 rounded-xl p-4 shadow-xs">
                    <div className="flex items-center justify-between mb-3">
                      <div className="flex items-center gap-2">
                        <TrendingUp className="w-4 h-4 text-purple-600" />
                        <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                          Examination Marks & Report Card
                        </h4>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-slate-500">Overall GPA:</span>
                        <span className="px-2.5 py-0.5 bg-purple-50 text-purple-700 font-bold text-xs rounded-full border border-purple-200">
                          {reportCardData.report_card.overall_average_pct}% (Grade {reportCardData.report_card.overall_grade})
                        </span>
                      </div>
                    </div>

                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 border-b border-slate-100 text-[10px] uppercase text-slate-500 font-semibold">
                          <tr>
                            <th className="px-3 py-2">Subject</th>
                            <th className="px-3 py-2">Assessment Term</th>
                            <th className="px-3 py-2 text-center">Marks Obtained</th>
                            <th className="px-3 py-2 text-center">Max Marks</th>
                            <th className="px-3 py-2 text-center">Percentage</th>
                            <th className="px-3 py-2 text-right">Grade</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {reportCardData.report_card.marks.map((m) => (
                            <tr key={m.id} className="hover:bg-slate-50/60">
                              <td className="px-3 py-2 font-medium text-slate-900">{m.subject_name}</td>
                              <td className="px-3 py-2 text-slate-500 font-mono">{m.term_name}</td>
                              <td className="px-3 py-2 text-center font-bold text-slate-800">
                                {m.marks_obtained}
                              </td>
                              <td className="px-3 py-2 text-center text-slate-500 font-mono">
                                {m.max_marks}
                              </td>
                              <td className="px-3 py-2 text-center font-semibold text-purple-700">
                                {m.percentage}%
                              </td>
                              <td className="px-3 py-2 text-right">
                                <span className="inline-flex items-center px-2 py-0.5 rounded font-mono font-bold text-[10px] bg-slate-100 text-slate-700">
                                  {m.grade_letter}
                                </span>
                              </td>
                            </tr>
                          ))}
                          {reportCardData.report_card.marks.length === 0 && (
                            <tr>
                              <td colSpan={6} className="px-3 py-6 text-center text-xs text-slate-400">
                                No assessment marks records logged for this student in the current session.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Modal Footer */}
            <div className="p-4 border-t border-slate-100 flex items-center justify-end bg-slate-50/40">
              <button
                onClick={() => setSelectedStudentId(null)}
                className="px-5 py-2 bg-slate-800 hover:bg-slate-900 text-white rounded-xl text-xs font-semibold cursor-pointer"
              >
                Close Report
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
