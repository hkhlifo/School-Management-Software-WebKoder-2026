"use client";

import React, { useEffect, useState, useCallback } from "react";
import {
  Users,
  UserCheck,
  BookOpen,
  Calendar,
  Percent,
  TrendingUp,
  AlertCircle,
  Loader2,
  CheckCircle2,
  Clock,
  ShieldAlert,
  Edit2,
  UserPlus,
  X,
  UserMinus,
} from "lucide-react";

interface DashboardStats {
  academic_session: {
    id: string;
    name: string;
  };
  kpis: {
    students: number;
    teachers: number;
    classes: number;
    sections: number;
    sections_with_class_teacher: number;
    total_sections: number;
    class_teacher_allocation_rate: number;
    timetable_slots_scheduled: number;
    overall_attendance_average_pct: number;
    overall_performance_average_pct: number;
  };
  section_breakdown: Array<{
    class_id: string;
    class_name: string;
    section_id: string;
    section_name: string;
    class_teacher_id: string | null;
    class_teacher_name: string;
    is_assigned: boolean;
    enrolled_students: number;
  }>;
  recent_audits: Array<{
    id: string;
    action: string;
    target_type: string;
    target_id: string | null;
    created_at: string | null;
  }>;
}

interface TeacherOption {
  user_id: string;
  name: string;
  employee_code: string;
  department: string;
  designation?: string;
  current_class_teacher_section?: string | null;
}

export default function PrincipalDashboardPage() {
  const [data, setData] = useState<DashboardStats | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Allocation modal & teachers state
  const [teachersList, setTeachersList] = useState<TeacherOption[]>([]);
  const [isTeachersLoading, setIsTeachersLoading] = useState(false);
  const [selectedSection, setSelectedSection] = useState<{
    section_id: string;
    section_name: string;
    class_name: string;
    class_teacher_id: string | null;
    class_teacher_name: string;
    is_assigned: boolean;
  } | null>(null);
  const [chosenTeacherId, setChosenTeacherId] = useState<string>("");
  const [isSavingAssignment, setIsSavingAssignment] = useState(false);
  const [assignmentError, setAssignmentError] = useState<string | null>(null);
  const [assignmentSuccess, setAssignmentSuccess] = useState<string | null>(null);

  const fetchStats = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/principal/dashboard/stats");
      if (!res.ok) {
        const errData = await res.json().catch(() => null);
        throw new Error(errData?.detail || "Failed to load dashboard metrics.");
      }
      const json = await res.json();
      setData(json);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Error fetching dashboard data.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  const fetchTeachersList = useCallback(async () => {
    setIsTeachersLoading(true);
    try {
      const res = await fetch("/api/v1/principal/allocations/teachers-list");
      if (res.ok) {
        const json = await res.json();
        setTeachersList(json.teachers || []);
      }
    } catch {
      // Non-fatal fallback
    } finally {
      setIsTeachersLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStats();
    fetchTeachersList();
  }, [fetchStats, fetchTeachersList]);

  const handleOpenAssignModal = (section: {
    section_id: string;
    section_name: string;
    class_name: string;
    class_teacher_id: string | null;
    class_teacher_name: string;
    is_assigned: boolean;
  }) => {
    setSelectedSection(section);
    setChosenTeacherId(section.class_teacher_id || "");
    setAssignmentError(null);
    setAssignmentSuccess(null);
  };

  const handleSaveAssignment = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!selectedSection) return;

    setIsSavingAssignment(true);
    setAssignmentError(null);
    setAssignmentSuccess(null);

    try {
      const res = await fetch("/api/v1/principal/allocations/class-teacher", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: selectedSection.section_id,
          teacher_id: chosenTeacherId || null,
        }),
      });

      const resData = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(resData?.detail || "Failed to assign class teacher.");
      }

      setAssignmentSuccess(
        chosenTeacherId
          ? "Class teacher assigned successfully."
          : "Class teacher unassigned successfully."
      );

      // Re-fetch stats & teacher assignments in background
      await Promise.all([fetchStats(), fetchTeachersList()]);

      setTimeout(() => {
        setSelectedSection(null);
        setAssignmentSuccess(null);
      }, 900);
    } catch (err: unknown) {
      setAssignmentError(
        err instanceof Error ? err.message : "Error saving assignment."
      );
    } finally {
      setIsSavingAssignment(false);
    }
  };

  const handleUnassignDirectly = async () => {
    if (!selectedSection) return;
    setChosenTeacherId("");
    setIsSavingAssignment(true);
    setAssignmentError(null);
    setAssignmentSuccess(null);

    try {
      const res = await fetch(
        `/api/v1/principal/allocations/class-teacher/${selectedSection.section_id}`,
        { method: "DELETE" }
      );
      if (!res.ok) {
        throw new Error("Failed to unassign class teacher.");
      }

      setAssignmentSuccess("Class teacher unassigned successfully.");
      await Promise.all([fetchStats(), fetchTeachersList()]);

      setTimeout(() => {
        setSelectedSection(null);
        setAssignmentSuccess(null);
      }, 900);
    } catch (err: unknown) {
      setAssignmentError(
        err instanceof Error ? err.message : "Error unassigning teacher."
      );
    } finally {
      setIsSavingAssignment(false);
    }
  };

  if (isLoading && !data) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] text-slate-500">
        <Loader2 className="w-8 h-8 animate-spin text-indigo-600 mb-3" />
        <p className="text-sm font-medium">Aggregating live academic metrics...</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="p-6 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800">
        <div className="flex items-center gap-3 mb-2">
          <AlertCircle className="w-5 h-5 text-rose-600" />
          <h2 className="font-semibold text-base">Dashboard Error</h2>
        </div>
        <p className="text-sm">{error || "Unable to display dashboard metrics."}</p>
        <button
          onClick={fetchStats}
          className="mt-4 px-4 py-2 bg-rose-600 text-white rounded-lg text-xs font-semibold hover:bg-rose-700"
        >
          Retry
        </button>
      </div>
    );
  }

  const { kpis, section_breakdown, academic_session } = data;

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-2 border-b border-slate-200/80">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Academic Operations Overview
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Live operational status for Session {academic_session.name}. Direct Class Teacher allocation & PostgreSQL updates.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-3 py-1 bg-emerald-50 border border-emerald-200 text-emerald-700 rounded-lg text-xs font-semibold flex items-center gap-1.5">
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
            Session Synchronized
          </span>
        </div>
      </div>

      {/* KPI Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Total Students */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Active Students
            </span>
            <div className="p-2 bg-indigo-50 text-indigo-600 rounded-xl">
              <Users className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900">{kpis.students}</div>
          <p className="text-xs text-slate-500 mt-1">Enrolled & Active</p>
        </div>

        {/* Total Teachers */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Active Faculty
            </span>
            <div className="p-2 bg-emerald-50 text-emerald-600 rounded-xl">
              <UserCheck className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900">{kpis.teachers}</div>
          <p className="text-xs text-slate-500 mt-1">Verified Teaching Staff</p>
        </div>

        {/* Attendance Avg */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Attendance Avg
            </span>
            <div className="p-2 bg-amber-50 text-amber-600 rounded-xl">
              <Percent className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {kpis.overall_attendance_average_pct}%
          </div>
          <p className="text-xs text-slate-500 mt-1">Active Session Aggregate</p>
        </div>

        {/* Performance Avg */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-3">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Exam Performance Avg
            </span>
            <div className="p-2 bg-purple-50 text-purple-600 rounded-xl">
              <TrendingUp className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {kpis.overall_performance_average_pct}%
          </div>
          <p className="text-xs text-slate-500 mt-1">Assessment Marks Score</p>
        </div>
      </div>

      {/* Secondary Readiness Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Class Teacher Allocation Readiness */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-700">Class Teacher Readiness</span>
            <span className="text-xs font-bold text-indigo-600">
              {kpis.class_teacher_allocation_rate}%
            </span>
          </div>
          <div className="text-lg font-bold text-slate-900 mb-2">
            {kpis.sections_with_class_teacher} / {kpis.total_sections} Sections
          </div>
          <div className="w-full bg-slate-100 rounded-full h-2 overflow-hidden">
            <div
              className="bg-indigo-600 h-2 rounded-full transition-all duration-300"
              style={{ width: `${Math.min(kpis.class_teacher_allocation_rate, 100)}%` }}
            />
          </div>
          <p className="text-[11px] text-slate-400 mt-2">
            {kpis.total_sections - kpis.sections_with_class_teacher} sections require Class Teacher assignment.
          </p>
        </div>

        {/* Timetable Coverage */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-700">Scheduled Slots</span>
            <div className="p-1 bg-sky-50 text-sky-600 rounded-lg">
              <Calendar className="w-3.5 h-3.5" />
            </div>
          </div>
          <div className="text-lg font-bold text-slate-900 mb-2">
            {kpis.timetable_slots_scheduled} Slots Scheduled
          </div>
          <p className="text-[11px] text-slate-500">
            Across {kpis.classes} distinct classes and {kpis.sections} active sections.
          </p>
        </div>

        {/* Active Academic Framework */}
        <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-700">Academic Framework</span>
            <div className="p-1 bg-emerald-50 text-emerald-600 rounded-lg">
              <BookOpen className="w-3.5 h-3.5" />
            </div>
          </div>
          <div className="text-lg font-bold text-slate-900 mb-2">
            {kpis.classes} Classes • {kpis.sections} Sections
          </div>
          <p className="text-[11px] text-slate-500">
            Master records authored by Registrar & Admin.
          </p>
        </div>
      </div>

      {/* Classes & Sections Status Matrix (Interactive Directly Editable) */}
      <div className="bg-white border border-slate-200/80 rounded-2xl shadow-xs overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-bold text-slate-900">Class & Section Readiness Matrix</h2>
            <p className="text-xs text-slate-400">
              Directly assign, reassign, or edit Class Teachers for each class and section.
            </p>
          </div>
          <span className="text-xs font-semibold px-2.5 py-1 bg-slate-100 text-slate-700 rounded-lg">
            {section_breakdown.length} Total Sections
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm text-slate-600">
            <thead className="bg-slate-50/70 border-b border-slate-100 text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
              <tr>
                <th className="px-6 py-3">Class</th>
                <th className="px-6 py-3">Section</th>
                <th className="px-6 py-3">Class Teacher</th>
                <th className="px-6 py-3 text-center">Status</th>
                <th className="px-6 py-3 text-center">Enrolled Students</th>
                <th className="px-6 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {section_breakdown.map((row) => (
                <tr key={row.section_id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="px-6 py-3.5 font-medium text-slate-900">{row.class_name}</td>
                  <td className="px-6 py-3.5">
                    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-slate-100 text-slate-700">
                      {row.section_name}
                    </span>
                  </td>
                  <td className="px-6 py-3.5 text-slate-800">
                    <div className="flex items-center gap-2">
                      {row.is_assigned ? (
                        <span className="font-semibold text-indigo-700">
                          {row.class_teacher_name}
                        </span>
                      ) : (
                        <span className="text-slate-400 italic">Unassigned</span>
                      )}
                    </div>
                  </td>
                  <td className="px-6 py-3.5 text-center">
                    {row.is_assigned ? (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-100">
                        Assigned
                      </span>
                    ) : (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200">
                        Pending
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-3.5 text-center font-semibold text-slate-900">
                    {row.enrolled_students}
                  </td>
                  <td className="px-6 py-3.5 text-right">
                    {row.is_assigned ? (
                      <button
                        onClick={() => handleOpenAssignModal(row)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-indigo-50 hover:text-indigo-700 text-slate-700 transition-colors border border-slate-200/80 cursor-pointer"
                      >
                        <Edit2 className="w-3.5 h-3.5 text-slate-500" />
                        <span>Edit</span>
                      </button>
                    ) : (
                      <button
                        onClick={() => handleOpenAssignModal(row)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-50 hover:bg-indigo-100 text-indigo-700 transition-colors border border-indigo-200 cursor-pointer"
                      >
                        <UserPlus className="w-3.5 h-3.5 text-indigo-600" />
                        <span>Assign</span>
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {section_breakdown.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-6 py-8 text-center text-xs text-slate-400">
                    No classes or sections configured for this active session.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Class Teacher Direct Assignment / Edit Modal */}
      {selectedSection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-lg bg-white rounded-2xl shadow-xl border border-slate-200 p-6 relative">
            <button
              onClick={() => setSelectedSection(null)}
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
                  {selectedSection.is_assigned ? "Edit Class Teacher" : "Assign Class Teacher"}
                </h3>
                <p className="text-xs text-slate-500">
                  Target: <span className="font-semibold text-slate-800">{selectedSection.class_name} — {selectedSection.section_name}</span>
                </p>
              </div>
            </div>

            {assignmentError && (
              <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 shrink-0 text-rose-600" />
                <span>{assignmentError}</span>
              </div>
            )}

            {assignmentSuccess && (
              <div className="mb-4 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-700 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                <span>{assignmentSuccess}</span>
              </div>
            )}

            <form onSubmit={handleSaveAssignment} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5 uppercase tracking-wider">
                  Select Faculty Member
                </label>
                {isTeachersLoading ? (
                  <div className="flex items-center gap-2 text-xs text-slate-400 py-2">
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>Loading faculty roster...</span>
                  </div>
                ) : (
                  <select
                    value={chosenTeacherId}
                    onChange={(e) => setChosenTeacherId(e.target.value)}
                    className="w-full px-3 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                  >
                    <option value="">-- Unassigned / Clear Class Teacher --</option>
                    {teachersList
                      .filter(
                        (t) =>
                          !t.current_class_teacher_section ||
                          t.user_id === selectedSection.class_teacher_id
                      )
                      .map((t) => (
                        <option key={t.user_id} value={t.user_id}>
                          {t.name} ({t.employee_code} • {t.department})
                        </option>
                      ))}
                  </select>
                )}
                <p className="text-[11px] text-slate-400 mt-1.5">
                  Assigning a faculty member establishes them as the primary Class Teacher for this section in the active session.
                </p>
              </div>

              {/* Action Buttons */}
              <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-3">
                {selectedSection.is_assigned ? (
                  <button
                    type="button"
                    onClick={handleUnassignDirectly}
                    disabled={isSavingAssignment}
                    className="px-3.5 py-2 text-xs font-semibold text-rose-600 hover:bg-rose-50 rounded-xl border border-rose-200 flex items-center gap-1.5 transition-colors disabled:opacity-50 cursor-pointer"
                  >
                    <UserMinus className="w-3.5 h-3.5" />
                    <span>Unassign Teacher</span>
                  </button>
                ) : (
                  <div />
                )}

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedSection(null)}
                    disabled={isSavingAssignment}
                    className="px-4 py-2 border border-slate-200 text-slate-700 rounded-xl text-xs font-semibold hover:bg-slate-50 cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isSavingAssignment}
                    className="px-5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center gap-2 disabled:opacity-50 shadow-xs cursor-pointer"
                  >
                    {isSavingAssignment && <Loader2 className="w-4 h-4 animate-spin" />}
                    <span>{isSavingAssignment ? "Saving..." : "Confirm Assignment"}</span>
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
