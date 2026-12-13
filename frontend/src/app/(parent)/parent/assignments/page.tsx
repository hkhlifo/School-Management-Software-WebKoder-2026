"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  BookOpen,
  Calendar,
  Clock,
  CheckCircle2,
  AlertTriangle,
  FileText,
  ExternalLink,
  Filter,
  User,
  X,
  Eye,
  Loader2,
  RefreshCw,
  AlertCircle,
  ShieldAlert,
} from "lucide-react";

interface SubjectFilterItem {
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
}

interface SubmissionDetail {
  id: string;
  submission_text: string;
  attachment_url?: string | null;
  submitted_at?: string | null;
  is_late: boolean;
  teacher_feedback?: string | null;
  status: string;
}

interface AssignmentItem {
  id: string;
  assignment_id: string;
  title: string;
  description?: string | null;
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
  assigned_date?: string | null;
  due_date: string;
  max_marks: number;
  teacher_name?: string | null;
  attachment_url?: string | null;
  computed_status: "PENDING" | "SUBMITTED" | "OVERDUE";
  status: "PENDING" | "SUBMITTED" | "OVERDUE";
  submission?: SubmissionDetail | null;
}

interface AssignmentsData {
  student_id: string;
  student_name: string;
  class_name: string;
  section_name: string;
  summary: {
    total_assignments: number;
    pending_count: number;
    submitted_count: number;
    overdue_count: number;
  };
  subjects_filter_list: SubjectFilterItem[];
  assignments: AssignmentItem[];
}

export default function ParentAssignmentsPage() {
  const [data, setData] = useState<AssignmentsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedSubject, setSelectedSubject] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [inspectAssignment, setInspectAssignment] = useState<AssignmentItem | null>(null);

  const fetchAssignments = useCallback(
    async (subj: string, st: string) => {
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

        let url = `/api/v1/parent/assignments?student_id=${encodeURIComponent(studentId)}`;
        if (subj !== "ALL") {
          url += `&subject_id=${encodeURIComponent(subj)}`;
        }
        if (st !== "ALL") {
          url += `&status=${encodeURIComponent(st)}`;
        }

        const res = await fetch(url);
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || "Failed to load assignments.");
        }

        const json = await res.json();
        setData(json.data || json);
      } catch (err: any) {
        console.error("Assignments fetch error", err);
        setError(err.message || "An unexpected error occurred.");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    fetchAssignments(selectedSubject, statusFilter);
  }, [selectedSubject, statusFilter, fetchAssignments]);

  if (loading && !data) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-slate-500 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
        <p className="text-xs font-semibold">Loading coursework oversight board...</p>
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
          <h3 className="text-sm font-bold text-slate-800">Homework Unavailable</h3>
          <p className="text-xs text-slate-500 mt-1">{error || "Could not retrieve assignments."}</p>
        </div>
        <button
          type="button"
          onClick={() => fetchAssignments(selectedSubject, statusFilter)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition cursor-pointer shadow-xs"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const assignments = data.assignments || [];

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header Banner */}
      <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-blue-600 text-white flex items-center justify-center font-bold text-lg shadow-md shadow-blue-500/20">
            <BookOpen className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-slate-900">
                {data.student_name}’s Homework Oversight
              </h1>
              <span className="text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-200 px-2 py-0.5 rounded-full">
                {data.class_name} • {data.section_name}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Read-only guardian supervision into assigned tasks, due dates, and child submissions
            </p>
          </div>
        </div>

        {/* Read-Only Notice Badge */}
        <div className="px-3.5 py-2 bg-slate-50 rounded-2xl border border-slate-200 text-slate-600 text-xs flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-slate-400" />
          <span className="text-[11px] font-medium">
            Read-only mode. Submissions are authored strictly by students.
          </span>
        </div>
      </div>

      {/* KPI Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Total Coursework</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {data.summary.total_assignments}
            </span>
            <span className="text-[10px] font-semibold text-slate-500">Tasks</span>
          </div>
          <p className="text-[11px] text-slate-400">Section broadcast assignments</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Submitted Work</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-emerald-600">
              {data.summary.submitted_count}
            </span>
            <span className="text-[10px] font-bold text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded-md border border-emerald-200">
              Turned In
            </span>
          </div>
          <p className="text-[11px] text-slate-400">Completed coursework tasks</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Pending Submissions</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-amber-600">
              {data.summary.pending_count}
            </span>
            <span className="text-[10px] font-bold text-amber-700 bg-amber-50 px-1.5 py-0.5 rounded-md border border-amber-200">
              Action Due
            </span>
          </div>
          <p className="text-[11px] text-slate-400">Awaiting student completion</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Overdue Tasks</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-rose-600">
              {data.summary.overdue_count}
            </span>
            {data.summary.overdue_count > 0 && (
              <span className="text-[10px] font-bold text-rose-700 bg-rose-50 px-1.5 py-0.5 rounded-md border border-rose-200">
                Past Deadline
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">Unsubmitted overdue assignments</p>
        </div>
      </div>

      {/* Filter Toolbar */}
      <div className="bg-white rounded-3xl border border-slate-200 p-4 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-3">
        {/* Status Filter Tabs */}
        <div className="flex flex-wrap items-center gap-1.5">
          {[
            { id: "ALL", label: "All Tasks" },
            { id: "PENDING", label: `Pending (${data.summary.pending_count})` },
            { id: "SUBMITTED", label: `Submitted (${data.summary.submitted_count})` },
            { id: "OVERDUE", label: `Overdue (${data.summary.overdue_count})` },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setStatusFilter(tab.id)}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                statusFilter === tab.id
                  ? "bg-slate-900 text-white shadow-xs"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Subject Dropdown Filter */}
        <div className="flex items-center gap-2">
          <Filter className="w-4 h-4 text-slate-400" />
          <select
            value={selectedSubject}
            onChange={(e) => setSelectedSubject(e.target.value)}
            className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-bold text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500/20 cursor-pointer"
          >
            <option value="ALL">All Inherited Subjects</option>
            {data.subjects_filter_list.map((s) => (
              <option key={s.subject_id} value={s.subject_id}>
                {s.subject_name} {s.subject_code ? `(${s.subject_code})` : ""}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Assignments List */}
      {assignments.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {assignments.map((item) => {
            const isSubmitted = item.computed_status === "SUBMITTED";
            const isOverdue = item.computed_status === "OVERDUE";
            const isPending = item.computed_status === "PENDING";

            return (
              <div
                key={item.id}
                className="bg-white rounded-3xl border border-slate-200 p-5 shadow-xs hover:border-slate-300 transition space-y-3 flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-bold font-mono px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 border border-blue-200">
                        {item.subject_name}
                      </span>
                      {item.subject_code && (
                        <span className="text-[9px] font-mono text-slate-400">
                          {item.subject_code}
                        </span>
                      )}
                    </div>

                    <span
                      className={`text-[10px] font-extrabold px-2 py-0.5 rounded-md uppercase tracking-wide ${
                        isSubmitted
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                          : isOverdue
                          ? "bg-rose-50 text-rose-700 border border-rose-200"
                          : "bg-amber-50 text-amber-700 border border-amber-200"
                      }`}
                    >
                      {item.computed_status}
                    </span>
                  </div>

                  <h3 className="text-sm font-bold text-slate-900 mt-2">{item.title}</h3>
                  {item.description && (
                    <p className="text-xs text-slate-500 mt-1 line-clamp-2">{item.description}</p>
                  )}
                </div>

                <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-1.5 text-slate-500 text-[11px]">
                      <Calendar className="w-3.5 h-3.5 text-slate-400" />
                      <span>Due: <strong className="text-slate-800">{item.due_date}</strong></span>
                    </div>
                    {item.teacher_name && (
                      <div className="flex items-center gap-1 text-[10px] text-slate-400">
                        <User className="w-3 h-3 text-slate-300" />
                        <span>Teacher: {item.teacher_name}</span>
                      </div>
                    )}
                  </div>

                  {/* Submission Inspector Button */}
                  {isSubmitted && item.submission ? (
                    <button
                      type="button"
                      onClick={() => setInspectAssignment(item)}
                      className="px-3 py-1.5 bg-blue-50 hover:bg-blue-100 text-blue-700 border border-blue-200 rounded-xl text-xs font-bold transition flex items-center gap-1.5 cursor-pointer shadow-xs"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>Inspect Child’s Work</span>
                    </button>
                  ) : isOverdue ? (
                    <span className="text-[11px] font-bold text-rose-600 bg-rose-50 px-2.5 py-1 rounded-xl border border-rose-200">
                      Unsubmitted
                    </span>
                  ) : (
                    <span className="text-[11px] font-semibold text-amber-600 bg-amber-50 px-2.5 py-1 rounded-xl border border-amber-200">
                      Pending Work
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center text-slate-400 space-y-2">
          <BookOpen className="w-10 h-10 mx-auto text-slate-300" />
          <h3 className="text-sm font-bold text-slate-700">No Assignments Found</h3>
          <p className="text-xs text-slate-400 max-w-sm mx-auto">
            No homework matching the selected filters in {data.class_name} {data.section_name}.
          </p>
        </div>
      )}

      {/* Child Work Inspection Modal */}
      {inspectAssignment && inspectAssignment.submission && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-in fade-in duration-150">
          <div className="bg-white rounded-3xl max-w-xl w-full p-6 space-y-4 shadow-2xl border border-slate-200 animate-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
                  <CheckCircle2 className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {data.student_name}’s Submission
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {inspectAssignment.subject_name} • {inspectAssignment.title}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setInspectAssignment(null)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Submission Info Bar */}
            <div className="p-3 bg-slate-50 rounded-2xl border border-slate-100 flex items-center justify-between text-xs">
              <div>
                <span className="text-[10px] text-slate-400 block font-medium">Turned In At</span>
                <span className="font-bold text-slate-800">
                  {inspectAssignment.submission.submitted_at
                    ? new Date(inspectAssignment.submission.submitted_at).toLocaleString()
                    : "Submitted"}
                </span>
              </div>
              {inspectAssignment.submission.is_late && (
                <span className="text-[10px] font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-md border border-amber-200">
                  Late Submission
                </span>
              )}
            </div>

            {/* Submission Content Text */}
            <div className="space-y-1">
              <label className="text-xs font-bold text-slate-600">Student Solution / Response</label>
              <div className="p-4 bg-slate-50/80 rounded-2xl border border-slate-200 text-xs text-slate-800 whitespace-pre-wrap font-sans max-h-60 overflow-y-auto">
                {inspectAssignment.submission.submission_text || "No written notes provided."}
              </div>
            </div>

            {/* Attached Work Link */}
            {inspectAssignment.submission.attachment_url && (
              <div className="p-3 bg-blue-50 rounded-2xl border border-blue-200 flex items-center justify-between text-xs">
                <div className="flex items-center gap-2 text-blue-900 font-semibold truncate max-w-sm">
                  <FileText className="w-4 h-4 text-blue-600 shrink-0" />
                  <span className="truncate">{inspectAssignment.submission.attachment_url}</span>
                </div>
                <a
                  href={inspectAssignment.submission.attachment_url?.startsWith("http") ? inspectAssignment.submission.attachment_url : "#"}
                  target="_blank"
                  rel="noreferrer"
                  className="px-2.5 py-1 bg-white hover:bg-blue-100 text-blue-700 rounded-lg text-[11px] font-bold border border-blue-300 transition flex items-center gap-1 shrink-0"
                >
                  <span>Open</span>
                  <ExternalLink className="w-3 h-3" />
                </a>
              </div>
            )}

            {/* Teacher Remarks / Feedback */}
            {inspectAssignment.submission.teacher_feedback && (
              <div className="p-3 bg-emerald-50 rounded-2xl border border-emerald-200 text-xs space-y-1">
                <span className="font-bold text-emerald-800">Teacher Evaluation Feedback:</span>
                <p className="text-emerald-900">{inspectAssignment.submission.teacher_feedback}</p>
              </div>
            )}

            <div className="pt-2 flex justify-end">
              <button
                type="button"
                onClick={() => setInspectAssignment(null)}
                className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-xl text-xs font-bold transition cursor-pointer"
              >
                Close Oversight
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
