"use client";

import React, { useState, useEffect } from "react";
import {
  GraduationCap,
  BookOpen,
  Users,
  Award,
  Calendar,
  ShieldCheck,
  CheckCircle2,
  Clock,
  Sparkles,
  AlertCircle,
  Hash,
  Briefcase,
  Layers,
} from "lucide-react";

interface TeacherContext {
  user_id: string;
  teacher_id: string;
  full_name: string;
  email: string;
  employee_code: string;
  designation: string;
  department: string;
  specialization: string | null;
  must_change_password: boolean;
  academic_session: string;
  is_class_teacher: boolean;
  class_teacher_section: {
    section_id: string;
    section_name: string;
    class_id: string;
    class_name: string;
    student_count: number;
  } | null;
  subject_assignments: Array<{
    assignment_id: string;
    section_id: string;
    section_name: string;
    class_id: string;
    class_name: string;
    subject_id: string;
    subject_name: string;
    subject_code: string;
  }>;
  weekly_workload: number;
}

export default function TeacherOverviewPage() {
  const [context, setContext] = useState<TeacherContext | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadScope() {
      setLoading(true);
      try {
        const res = await fetch("/api/v1/teacher/context");
        if (!res.ok) {
          throw new Error("Failed to load teacher context data.");
        }
        const json = await res.json();
        setContext(json.data || json);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Error fetching teacher context.");
      } finally {
        setLoading(false);
      }
    }
    loadScope();
  }, []);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center p-12 text-slate-500">
        <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin mb-3" />
        <p className="text-xs font-medium">Resolving downstream Principal allocations...</p>
      </div>
    );
  }

  if (error || !context) {
    return (
      <div className="p-6 bg-rose-50 border border-rose-200 rounded-2xl text-rose-700 text-xs flex items-center gap-3">
        <AlertCircle className="w-5 h-5 shrink-0" />
        <span>{error || "Teacher context unavailable."}</span>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Scope Verification Status Banner */}
      <div className="p-5 bg-gradient-to-r from-indigo-900 to-indigo-800 rounded-2xl text-white shadow-sm flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 text-[10px] font-bold uppercase tracking-wider">
              MC-T01 Verified
            </span>
            <span className="text-xs text-indigo-200">PostgreSQL Live Data Scope</span>
          </div>
          <h1 className="text-xl font-bold tracking-tight">Faculty Workspace: {context.full_name}</h1>
          <p className="text-xs text-indigo-200">
            Authoritative dynamic context resolved for Academic Session{" "}
            <span className="font-mono font-semibold text-white">{context.academic_session}</span>.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="px-3.5 py-2 bg-white/10 backdrop-blur-xs rounded-xl border border-white/15 text-right">
            <span className="block text-[10px] uppercase font-bold text-indigo-200">Employee Code</span>
            <span className="text-xs font-mono font-bold text-white">{context.employee_code}</span>
          </div>
          <div className="px-3.5 py-2 bg-white/10 backdrop-blur-xs rounded-xl border border-white/15 text-right">
            <span className="block text-[10px] uppercase font-bold text-indigo-200">Weekly Workload</span>
            <span className="text-xs font-mono font-bold text-white">{context.weekly_workload} Periods</span>
          </div>
        </div>
      </div>

      {/* Scope Verification Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        {/* 1. Profile Verification */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-4">
          <div className="flex items-center gap-2.5">
            <div className="p-2 bg-indigo-50 border border-indigo-100 rounded-lg text-indigo-600">
              <Briefcase className="w-4 h-4" />
            </div>
            <h2 className="font-bold text-slate-900 text-sm">Faculty Profile</h2>
          </div>
          <div className="space-y-2.5 text-xs">
            <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Designation</span>
              <span className="font-semibold text-slate-800">{context.designation}</span>
            </div>
            <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Department</span>
              <span className="font-semibold text-slate-800">{context.department}</span>
            </div>
            <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Specialization</span>
              <span className="font-semibold text-slate-800">{context.specialization || "General"}</span>
            </div>
            <div className="flex items-center justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Email</span>
              <span className="font-mono text-[11px] text-slate-700">{context.email}</span>
            </div>
          </div>
        </div>

        {/* 2. Class Teacher Scope (Strict 1-to-1) */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-4">
          <div className="flex items-center gap-2.5">
            <div className={`p-2 rounded-lg ${context.is_class_teacher ? "bg-purple-50 border border-purple-100 text-purple-600" : "bg-slate-100 text-slate-500"}`}>
              <Award className="w-4 h-4" />
            </div>
            <div>
              <h2 className="font-bold text-slate-900 text-sm">Class Teacher Allocation</h2>
              <span className="text-[10px] text-slate-500 font-medium">Strict 1-to-1 Homeroom Duty</span>
            </div>
          </div>

          {context.is_class_teacher && context.class_teacher_section ? (
            <div className="p-4 bg-purple-50/60 border border-purple-200/80 rounded-xl space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <span className="text-xs font-bold text-purple-950 block">
                    {context.class_teacher_section.class_name} - {context.class_teacher_section.section_name}
                  </span>
                  <span className="text-[10px] text-purple-700 font-medium">
                    Homeroom Section ID: {context.class_teacher_section.section_id}
                  </span>
                </div>
                <span className="px-2 py-0.5 rounded-full bg-purple-200/60 text-purple-900 text-[10px] font-bold">
                  ACTIVE
                </span>
              </div>
              <div className="pt-2 border-t border-purple-200/60 flex items-center justify-between text-xs text-purple-800">
                <span className="text-[11px]">Enrolled Student Roster</span>
                <span className="font-bold font-mono">{context.class_teacher_section.student_count} Students</span>
              </div>
            </div>
          ) : (
            <div className="p-4 bg-slate-50 border border-dashed border-slate-200 rounded-xl text-center space-y-1">
              <span className="text-xs font-semibold text-slate-700 block">No Homeroom Allocated</span>
              <p className="text-[11px] text-slate-500">
                Principal has not designated you as a Class Teacher for the active academic session.
              </p>
            </div>
          )}
        </div>

        {/* 3. Subject Faculty Workload Summary */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-2xs space-y-4">
          <div className="flex items-center gap-2.5">
            <div className="p-2 bg-blue-50 border border-blue-100 rounded-lg text-blue-600">
              <BookOpen className="w-4 h-4" />
            </div>
            <div>
              <h2 className="font-bold text-slate-900 text-sm">Curriculum Allocations</h2>
              <span className="text-[10px] text-slate-500 font-medium">Multi-Section Subject Mappings</span>
            </div>
          </div>

          <div className="space-y-3">
            <div className="p-3 bg-blue-50/60 border border-blue-200/70 rounded-xl flex items-center justify-between">
              <div>
                <span className="text-[10px] uppercase font-bold text-blue-700 block">Subject Assignments</span>
                <span className="text-lg font-bold text-blue-950">{context.subject_assignments.length}</span>
              </div>
              <Layers className="w-6 h-6 text-blue-400" />
            </div>
            <div className="flex items-center justify-between text-xs text-slate-600 px-1">
              <span>Weekly Scheduled Periods</span>
              <span className="font-bold text-slate-900 font-mono">{context.weekly_workload}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Assigned Subject-Section Mappings Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xs overflow-hidden">
        <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="p-1.5 bg-indigo-50 text-indigo-600 rounded-md">
              <BookOpen className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-bold text-slate-900 text-sm">Assigned Subject-Section Mappings</h3>
              <p className="text-[11px] text-slate-500">
                Direct Principal assignments synchronized from master curriculum.
              </p>
            </div>
          </div>
          <span className="text-xs font-mono font-semibold px-2 py-0.5 rounded-md bg-slate-100 text-slate-700">
            {context.subject_assignments.length} Records
          </span>
        </div>

        {context.subject_assignments.length === 0 ? (
          <div className="p-8 text-center text-slate-400 text-xs">
            No subject teaching assignments currently allocated by Principal.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50/75 border-b border-slate-100 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                <tr>
                  <th className="px-6 py-3">Class</th>
                  <th className="px-6 py-3">Section</th>
                  <th className="px-6 py-3">Subject Name</th>
                  <th className="px-6 py-3">Subject Code</th>
                  <th className="px-6 py-3">Assignment ID</th>
                  <th className="px-6 py-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium">
                {context.subject_assignments.map((assignment) => (
                  <tr key={assignment.assignment_id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="px-6 py-3.5 text-slate-900 font-semibold">{assignment.class_name}</td>
                    <td className="px-6 py-3.5 text-slate-700">{assignment.section_name}</td>
                    <td className="px-6 py-3.5 text-indigo-700 font-semibold">{assignment.subject_name}</td>
                    <td className="px-6 py-3.5 font-mono text-slate-500">{assignment.subject_code}</td>
                    <td className="px-6 py-3.5 font-mono text-[10px] text-slate-400">{assignment.assignment_id}</td>
                    <td className="px-6 py-3.5 text-right">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-100 text-[10px] font-semibold">
                        <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                        Active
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
  );
}
