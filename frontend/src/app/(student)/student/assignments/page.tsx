"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  BookOpen,
  Calendar,
  Clock,
  AlertTriangle,
  CheckCircle2,
  AlertCircle,
  FileText,
  UploadCloud,
  ChevronRight,
  Filter,
  X,
  ExternalLink,
  MessageSquare,
  Sparkles,
  Info,
} from "lucide-react";

interface SubmissionData {
  submission_id: string;
  submission_text: string;
  attachment_url: string | null;
  status: "SUBMITTED" | "SUBMITTED_LATE" | "RESUBMITTED";
  is_late: boolean;
  teacher_feedback: string | null;
  submitted_at: string;
}

interface AssignmentItem {
  assignment_id: string;
  title: string;
  description: string | null;
  subject_id: string;
  subject_name: string;
  subject_code: string | null;
  teacher_id: string;
  teacher_name: string;
  assigned_date: string;
  due_date: string;
  is_past_due: boolean;
  computed_bucket: "SUBMITTED" | "DUE_SOON" | "UPCOMING" | "PAST_DUE";
  submission: SubmissionData | null;
}

interface SubjectFilterOption {
  subject_id: string;
  subject_name: string;
  subject_code: string | null;
}

interface AssignmentsResponse {
  summary: {
    total_assignments: number;
    pending_count: number;
    due_soon_count: number;
    past_due_unsubmitted_count: number;
    submitted_count: number;
  };
  subjects_filter_list: SubjectFilterOption[];
  assignments: AssignmentItem[];
}

export default function StudentAssignmentsPage() {
  const [data, setData] = useState<AssignmentsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedSubject, setSelectedSubject] = useState<string>("ALL");
  const [selectedStatus, setSelectedStatus] = useState<string>("ALL");

  // Modal / Drawer state
  const [activeAssignment, setActiveAssignment] = useState<AssignmentItem | null>(null);
  const [submissionText, setSubmissionText] = useState("");
  const [attachmentUrl, setAttachmentUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const fetchAssignments = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (selectedSubject !== "ALL") params.append("subject_id", selectedSubject);
      if (selectedStatus !== "ALL") params.append("status_filter", selectedStatus);

      const res = await fetch(`/api/v1/student/assignments?${params.toString()}`);
      if (res.ok) {
        const json: AssignmentsResponse = await res.json();
        setData(json);
      } else {
        console.error("Failed to load assignments", await res.text());
      }
    } catch (err) {
      console.error("Error fetching assignments:", err);
    } finally {
      setLoading(false);
    }
  }, [selectedSubject, selectedStatus]);

  useEffect(() => {
    fetchAssignments();
  }, [fetchAssignments]);

  const openSubmissionModal = (assignment: AssignmentItem) => {
    setActiveAssignment(assignment);
    setErrorMsg(null);
    setSuccessMsg(null);
    if (assignment.submission) {
      setSubmissionText(assignment.submission.submission_text || "");
      setAttachmentUrl(assignment.submission.attachment_url || "");
    } else {
      setSubmissionText("");
      setAttachmentUrl("");
    }
  };

  const closeSubmissionModal = () => {
    setActiveAssignment(null);
    setErrorMsg(null);
    setSuccessMsg(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAssignment) return;

    if (!submissionText.trim() || submissionText.trim().length < 5) {
      setErrorMsg("Please provide submission text of at least 5 characters.");
      return;
    }

    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await fetch(
        `/api/v1/student/assignments/${activeAssignment.assignment_id}/submit`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            submission_text: submissionText.trim(),
            attachment_url: attachmentUrl.trim() || null,
          }),
        }
      );

      if (res.ok) {
        setSuccessMsg("Homework submitted successfully!");
        await fetchAssignments();
        setTimeout(() => {
          closeSubmissionModal();
        }, 1200);
      } else {
        const errJson = await res.json().catch(() => ({}));
        setErrorMsg(errJson.detail || "Failed to submit assignment.");
      }
    } catch (err) {
      console.error("Submission failed:", err);
      setErrorMsg("Network error during submission. Please try again.");
    } finally {
      setSubmitting(false);
    }
  };

  const summary = data?.summary || {
    total_assignments: 0,
    pending_count: 0,
    due_soon_count: 0,
    past_due_unsubmitted_count: 0,
    submitted_count: 0,
  };

  return (
    <div className="space-y-6">
      {/* Page Title & Context Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 flex items-center gap-2.5">
            <BookOpen className="w-6 h-6 text-blue-600" />
            Homework &amp; Assignments
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Track daily coursework, submit exercises, and view teacher feedback
          </p>
        </div>
      </div>

      {/* 1. Assignment KPI Header */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {/* Total Assigned */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Total Assigned
            </span>
            <div className="p-2 bg-blue-50 text-blue-600 rounded-xl">
              <FileText className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-extrabold text-slate-900">
            {summary.total_assignments}
          </div>
          <p className="text-[11px] text-slate-400 mt-0.5">Active curriculum tasks</p>
        </div>

        {/* Due Soon (<48h) */}
        <div className="bg-white p-5 rounded-2xl border border-amber-200/90 bg-amber-50/20 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-amber-600">
              Due Soon (&lt;48h)
            </span>
            <div className="p-2 bg-amber-100 text-amber-700 rounded-xl">
              <Clock className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-extrabold text-amber-700">
            {summary.due_soon_count}
          </div>
          <p className="text-[11px] text-amber-600 mt-0.5">Immediate submission queue</p>
        </div>

        {/* Past Due */}
        <div className="bg-white p-5 rounded-2xl border border-rose-200/90 bg-rose-50/20 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-rose-600">
              Past Due
            </span>
            <div className="p-2 bg-rose-100 text-rose-700 rounded-xl">
              <AlertTriangle className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-extrabold text-rose-700">
            {summary.past_due_unsubmitted_count}
          </div>
          <p className="text-[11px] text-rose-600 mt-0.5">Submissions marked late</p>
        </div>

        {/* Completed / Submitted */}
        <div className="bg-white p-5 rounded-2xl border border-emerald-200/90 bg-emerald-50/20 shadow-2xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-600">
              Submitted
            </span>
            <div className="p-2 bg-emerald-100 text-emerald-700 rounded-xl">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 text-2xl font-extrabold text-emerald-700">
            {summary.submitted_count}
          </div>
          <p className="text-[11px] text-emerald-600 mt-0.5">Completed homework</p>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/90 shadow-2xs flex flex-col md:flex-row items-stretch md:items-center justify-between gap-4">
        {/* Status Pills */}
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 md:pb-0 scrollbar-none">
          {[
            { id: "ALL", label: "All Tasks" },
            { id: "PENDING", label: `Pending (${summary.pending_count})` },
            { id: "DUE_SOON", label: `Due Soon (${summary.due_soon_count})` },
            { id: "PAST_DUE", label: `Past Due (${summary.past_due_unsubmitted_count})` },
            { id: "SUBMITTED", label: `Submitted (${summary.submitted_count})` },
          ].map((pill) => {
            const isSel = selectedStatus === pill.id;
            return (
              <button
                key={pill.id}
                onClick={() => setSelectedStatus(pill.id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold whitespace-nowrap transition cursor-pointer ${
                  isSel
                    ? "bg-blue-600 text-white shadow-xs shadow-blue-500/20"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200/80"
                }`}
              >
                {pill.label}
              </button>
            );
          })}
        </div>

        {/* Subject Dropdown */}
        <div className="flex items-center gap-2 shrink-0">
          <Filter className="w-4 h-4 text-slate-400" />
          <select
            value={selectedSubject}
            onChange={(e) => setSelectedSubject(e.target.value)}
            className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5 font-medium text-slate-700 focus:outline-hidden focus:ring-2 focus:ring-blue-500/30"
          >
            <option value="ALL">All Subjects</option>
            {data?.subjects_filter_list?.map((s) => (
              <option key={s.subject_id} value={s.subject_id}>
                {s.subject_name} {s.subject_code ? `(${s.subject_code})` : ""}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* 2. Assignment Card List */}
      {loading ? (
        <div className="py-20 bg-white rounded-2xl border border-slate-200 text-center">
          <div className="inline-block w-8 h-8 border-3 border-blue-600 border-t-transparent rounded-full animate-spin mb-2" />
          <p className="text-xs font-medium text-slate-400">Loading assignments board...</p>
        </div>
      ) : !data?.assignments || data.assignments.length === 0 ? (
        <div className="py-16 bg-white rounded-2xl border border-slate-200 text-center p-8">
          <div className="w-12 h-12 bg-slate-100 rounded-2xl flex items-center justify-center mx-auto text-slate-400 mb-3">
            <BookOpen className="w-6 h-6" />
          </div>
          <h3 className="text-sm font-bold text-slate-800">No Assignments Found</h3>
          <p className="text-xs text-slate-500 mt-1 max-w-sm mx-auto">
            {selectedStatus !== "ALL" || selectedSubject !== "ALL"
              ? "No homework assignments match the selected filters."
              : "Your subject teachers have not posted any homework assignments for your section yet."}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {data.assignments.map((item) => {
            const isSubmitted = item.computed_bucket === "SUBMITTED";
            const isLateSubmission = item.submission?.is_late;
            const isPastDue = item.computed_bucket === "PAST_DUE";
            const isDueSoon = item.computed_bucket === "DUE_SOON";

            return (
              <div
                key={item.assignment_id}
                className={`bg-white rounded-2xl p-5 border transition shadow-2xs hover:shadow-md flex flex-col justify-between ${
                  isPastDue
                    ? "border-rose-200/90"
                    : isDueSoon
                    ? "border-amber-200/90"
                    : isSubmitted
                    ? "border-emerald-200/90"
                    : "border-slate-200/90"
                }`}
              >
                <div>
                  {/* Top Subject & Bucket Badges */}
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <span className="px-2.5 py-1 bg-slate-100 text-slate-700 rounded-lg text-[11px] font-bold">
                      {item.subject_name}
                      {item.subject_code && (
                        <span className="text-slate-400 font-mono ml-1 font-normal">
                          {item.subject_code}
                        </span>
                      )}
                    </span>

                    {/* Status Badge */}
                    {isSubmitted ? (
                      <span
                        className={`px-2.5 py-1 rounded-lg text-[11px] font-bold flex items-center gap-1 ${
                          isLateSubmission
                            ? "bg-amber-100 text-amber-800"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        <CheckCircle2 className="w-3 h-3" />
                        {isLateSubmission ? "Submitted Late" : "Submitted"}
                      </span>
                    ) : isPastDue ? (
                      <span className="px-2.5 py-1 bg-rose-100 text-rose-800 rounded-lg text-[11px] font-bold flex items-center gap-1">
                        <AlertTriangle className="w-3 h-3" />
                        Past Due
                      </span>
                    ) : isDueSoon ? (
                      <span className="px-2.5 py-1 bg-amber-100 text-amber-800 rounded-lg text-[11px] font-bold flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        Due Soon
                      </span>
                    ) : (
                      <span className="px-2.5 py-1 bg-blue-50 text-blue-700 rounded-lg text-[11px] font-bold flex items-center gap-1">
                        Upcoming
                      </span>
                    )}
                  </div>

                  {/* Title & Description */}
                  <h3 className="text-base font-bold text-slate-900 leading-snug">
                    {item.title}
                  </h3>
                  {item.description && (
                    <p className="text-xs text-slate-600 mt-2 line-clamp-3 leading-relaxed whitespace-pre-line">
                      {item.description}
                    </p>
                  )}

                  {/* Teacher & Metadata */}
                  <div className="mt-4 pt-3 border-t border-slate-100 grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <span className="text-slate-400 block font-medium">Faculty</span>
                      <span className="font-semibold text-slate-700 truncate block">
                        {item.teacher_name}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400 block font-medium">Due Date</span>
                      <span
                        className={`font-semibold block ${
                          isPastDue ? "text-rose-600 font-bold" : "text-slate-700"
                        }`}
                      >
                        {item.due_date}
                      </span>
                    </div>
                  </div>

                  {/* Submission Preview Card if Submitted */}
                  {item.submission && (
                    <div className="mt-3.5 bg-slate-50 rounded-xl p-3 border border-slate-200/80 text-xs">
                      <div className="flex items-center justify-between text-[11px] text-slate-500 mb-1">
                        <span className="font-semibold text-slate-600">Your Submission</span>
                        <span>
                          {new Date(item.submission.submitted_at).toLocaleDateString()}
                        </span>
                      </div>
                      <p className="text-slate-700 line-clamp-2 italic">
                        &quot;{item.submission.submission_text}&quot;
                      </p>
                      {item.submission.attachment_url && (
                        <a
                          href={item.submission.attachment_url?.startsWith("http") ? item.submission.attachment_url : "#"}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-2 text-blue-600 hover:underline flex items-center gap-1 text-[11px] font-medium"
                        >
                          <ExternalLink className="w-3 h-3" />
                          View Attached File
                        </a>
                      )}
                      {item.submission.teacher_feedback && (
                        <div className="mt-2 pt-2 border-t border-slate-200 flex items-start gap-1.5 text-emerald-800 bg-emerald-50/60 p-2 rounded-lg">
                          <MessageSquare className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                          <div>
                            <span className="font-bold text-[10px] uppercase block">
                              Teacher Feedback
                            </span>
                            <span>{item.submission.teacher_feedback}</span>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Card Action Button */}
                <div className="mt-5">
                  <button
                    onClick={() => openSubmissionModal(item)}
                    className={`w-full py-2.5 px-4 rounded-xl text-xs font-bold transition flex items-center justify-center gap-2 cursor-pointer ${
                      isSubmitted
                        ? "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        : isPastDue
                        ? "bg-rose-600 text-white hover:bg-rose-700 shadow-xs shadow-rose-500/20"
                        : "bg-blue-600 text-white hover:bg-blue-700 shadow-xs shadow-blue-500/20"
                    }`}
                  >
                    {isSubmitted ? (
                      <>
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                        <span>View / Update Submission</span>
                      </>
                    ) : (
                      <>
                        <UploadCloud className="w-4 h-4" />
                        <span>Submit Homework</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* 3. Assignment Submission Drawer / Modal */}
      {activeAssignment && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4">
          <div className="bg-white rounded-3xl max-w-xl w-full p-6 shadow-2xl border border-slate-200 max-h-[90vh] overflow-y-auto">
            {/* Modal Header */}
            <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
              <div>
                <span className="px-2.5 py-0.5 bg-blue-50 text-blue-700 rounded-md text-[11px] font-bold">
                  {activeAssignment.subject_name}
                </span>
                <h2 className="text-lg font-bold text-slate-900 mt-1">
                  {activeAssignment.title}
                </h2>
                <p className="text-xs text-slate-500">
                  Assigned by {activeAssignment.teacher_name} • Due:{" "}
                  <span className="font-semibold text-slate-700">
                    {activeAssignment.due_date}
                  </span>
                </p>
              </div>
              <button
                onClick={closeSubmissionModal}
                className="p-1.5 text-slate-400 hover:text-slate-600 hover:bg-slate-100 rounded-xl"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Assignment Prompt Details */}
            {activeAssignment.description && (
              <div className="mt-4 p-4 bg-slate-50 rounded-2xl border border-slate-200/80 text-xs text-slate-700 leading-relaxed whitespace-pre-line">
                <span className="font-bold text-slate-900 block mb-1">
                  Assignment Instructions:
                </span>
                {activeAssignment.description}
              </div>
            )}

            {/* Overdue Alert Banner if submitting past deadline */}
            {activeAssignment.is_past_due && !activeAssignment.submission && (
              <div className="mt-4 p-3.5 bg-amber-50 border border-amber-200 rounded-2xl flex items-start gap-2.5 text-xs text-amber-800">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <span className="font-bold block">Past Due Deadline</span>
                  Submitting now will mark your work as{" "}
                  <span className="font-mono font-bold text-amber-900">
                    SUBMITTED_LATE
                  </span>
                  .
                </div>
              </div>
            )}

            {/* Error / Success Alerts */}
            {errorMsg && (
              <div className="mt-4 p-3 bg-rose-50 border border-rose-200 rounded-xl flex items-center gap-2 text-xs text-rose-700">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{errorMsg}</span>
              </div>
            )}
            {successMsg && (
              <div className="mt-4 p-3 bg-emerald-50 border border-emerald-200 rounded-xl flex items-center gap-2 text-xs text-emerald-700">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>{successMsg}</span>
              </div>
            )}

            {/* Submission Form */}
            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Submission Answers &amp; Working Steps <span className="text-rose-500">*</span>
                </label>
                <textarea
                  value={submissionText}
                  onChange={(e) => setSubmissionText(e.target.value)}
                  placeholder="Explain your solutions, working steps, or summary here (minimum 5 characters)..."
                  rows={5}
                  required
                  className="w-full text-xs p-3.5 bg-slate-50 border border-slate-200 rounded-2xl focus:bg-white focus:outline-hidden focus:ring-2 focus:ring-blue-500/30 text-slate-800 placeholder:text-slate-400"
                />
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Attachment Link (Optional)
                </label>
                <input
                  type="url"
                  value={attachmentUrl}
                  onChange={(e) => setAttachmentUrl(e.target.value)}
                  placeholder="https://storage.webkoder.in/submissions/my-assignment.pdf"
                  className="w-full text-xs p-3 bg-slate-50 border border-slate-200 rounded-xl focus:bg-white focus:outline-hidden focus:ring-2 focus:ring-blue-500/30 text-slate-800 placeholder:text-slate-400"
                />
                <span className="text-[10px] text-slate-400 mt-1 block">
                  Link to your Google Drive, PDF, or cloud document
                </span>
              </div>

              {/* Form Buttons */}
              <div className="mt-6 flex items-center justify-end gap-3 pt-4 border-t border-slate-100">
                <button
                  type="button"
                  onClick={closeSubmissionModal}
                  disabled={submitting}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 transition cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-blue-600 hover:bg-blue-700 text-white transition shadow-xs shadow-blue-500/20 flex items-center gap-2 cursor-pointer disabled:opacity-50"
                >
                  {submitting ? (
                    <>
                      <div className="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin" />
                      <span>Submitting...</span>
                    </>
                  ) : activeAssignment.submission ? (
                    <span>Update Submission</span>
                  ) : (
                    <span>Confirm &amp; Submit</span>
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
