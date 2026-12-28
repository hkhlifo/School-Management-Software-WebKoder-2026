"use client";

import React, { useEffect, useState } from "react";
import {
  HelpCircle,
  MessageSquare,
  Plus,
  BookOpen,
  UserCheck,
  CheckCircle2,
  Clock,
  AlertCircle,
  Filter,
  X,
  RefreshCw,
  Send,
  Sparkles,
  Tag,
  ChevronRight,
  ShieldAlert,
} from "lucide-react";

interface InheritedSubject {
  id: string;
  name: string;
  code: string;
  is_core: boolean;
  teacher_name: string;
}

interface SyllabusTopic {
  id: string;
  subject_id: string;
  unit_number: number;
  unit_title: string;
  topic_covered: string;
  completion_status: string;
}

interface AcademicQueryItem {
  id: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  syllabus_log_id: string | null;
  syllabus_topic: string | null;
  assigned_teacher_id: string | null;
  assigned_teacher_name: string | null;
  question_title: string;
  question_body: string;
  status: "OPEN" | "RESOLVED" | "CLOSED" | string;
  teacher_reply: string | null;
  replied_at: string | null;
  is_published_to_section_faq: boolean;
  created_at: string;
  updated_at: string;
  is_own_query: boolean;
}

interface QueriesResponse {
  view_mode: "MY_QUERIES" | "SECTION_FAQ";
  class_name: string;
  section_name: string;
  queries: AcademicQueryItem[];
  inherited_subjects: InheritedSubject[];
  syllabus_topics: SyllabusTopic[];
}

export default function StudentAcademicQueriesPage() {
  const [data, setData] = useState<QueriesResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [viewMode, setViewMode] = useState<"MY_QUERIES" | "SECTION_FAQ">("MY_QUERIES");
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>("");

  // Raise Query Modal State
  const [isModalOpen, setIsModalOpen] = useState<boolean>(false);
  const [formSubjectId, setFormSubjectId] = useState<string>("");
  const [formTopicId, setFormTopicId] = useState<string>("");
  const [formTitle, setFormTitle] = useState<string>("");
  const [formBody, setFormBody] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [formError, setFormError] = useState<string | null>(null);

  const fetchQueries = async (mode = viewMode, subId = selectedSubjectId) => {
    try {
      setLoading(true);
      setError(null);
      const params = new URLSearchParams();
      params.append("view_mode", mode);
      if (subId) params.append("subject_id", subId);

      const res = await fetch(`/api/v1/student/queries?${params.toString()}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load academic queries.");
      }
      const json: QueriesResponse = await res.json();
      setData(json);

      // Default modal subject if not set
      if (json.inherited_subjects?.length > 0 && !formSubjectId) {
        setFormSubjectId(json.inherited_subjects[0].id);
      }
    } catch (err: any) {
      setError(err.message || "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchQueries(viewMode, selectedSubjectId);
  }, [viewMode, selectedSubjectId]);

  // Handle Close Query
  const handleCloseQuery = async (queryId: string) => {
    if (!confirm("Are you sure you want to mark this academic doubt as resolved and closed?")) {
      return;
    }
    try {
      const res = await fetch(`/api/v1/student/queries/${encodeURIComponent(queryId)}/close`, {
        method: "PATCH",
      });
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to close query.");
      }
      await fetchQueries();
    } catch (err: any) {
      alert(err.message || "Unable to close query.");
    }
  };

  // Submit Query
  const handleSubmitQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formSubjectId || formTitle.trim().length < 5 || formBody.trim().length < 10) {
      setFormError("Title must be at least 5 characters and body at least 10 characters.");
      return;
    }

    try {
      setSubmitting(true);
      setFormError(null);
      const res = await fetch("/api/v1/student/queries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject_id: formSubjectId,
          syllabus_log_id: formTopicId || null,
          question_title: formTitle.trim(),
          question_body: formBody.trim(),
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to post academic doubt.");
      }

      setIsModalOpen(false);
      setFormTitle("");
      setFormBody("");
      setFormTopicId("");
      await fetchQueries();
    } catch (err: any) {
      setFormError(err.message || "Failed to post academic doubt.");
    } finally {
      setSubmitting(false);
    }
  };

  const selectedSubjectTeacher = data?.inherited_subjects.find(
    (s) => s.id === formSubjectId
  )?.teacher_name;

  const filteredTopics = (data?.syllabus_topics || []).filter(
    (t) => !formSubjectId || t.subject_id === formSubjectId
  );

  return (
    <div className="space-y-6">
      {/* 1. Header */}
      <div className="bg-white rounded-3xl p-6 sm:p-8 border border-slate-200/90 shadow-2xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-purple-50 border border-purple-100/80 text-purple-700 text-xs font-semibold mb-3">
              <HelpCircle className="w-3.5 h-3.5" />
              Direct Subject Faculty Assistance
            </div>
            <h1 className="text-2xl sm:text-3xl font-black text-slate-900 tracking-tight">
              Academic Doubts &amp; Section FAQ
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Class {data?.class_name || "—"} • Section {data?.section_name || "—"} • Curriculum Doubts &amp; Peer Knowledge Base
            </p>
          </div>

          <button
            onClick={() => {
              setFormError(null);
              setIsModalOpen(true);
            }}
            className="inline-flex items-center gap-2 px-4 py-2.5 bg-purple-600 hover:bg-purple-700 text-white rounded-xl text-xs font-bold shadow-xs hover:shadow-md transition active:scale-95 cursor-pointer self-start sm:self-auto"
          >
            <Plus className="w-4 h-4" />
            <span>Ask Subject Teacher</span>
          </button>
        </div>

        {/* View Mode Tabs & Subject Filter */}
        <div className="mt-6 pt-6 border-t border-slate-100 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-2 bg-slate-100 p-1 rounded-xl">
            <button
              onClick={() => setViewMode("MY_QUERIES")}
              className={`px-4 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
                viewMode === "MY_QUERIES"
                  ? "bg-white text-slate-900 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              My Doubts
            </button>
            <button
              onClick={() => setViewMode("SECTION_FAQ")}
              className={`px-4 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
                viewMode === "SECTION_FAQ"
                  ? "bg-white text-slate-900 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Section FAQ &amp; Key Discussions
            </button>
          </div>

          {/* Subject Filter */}
          <div className="flex items-center gap-2">
            <Filter className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={selectedSubjectId}
              onChange={(e) => setSelectedSubjectId(e.target.value)}
              className="px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-700 focus:outline-none focus:ring-2 focus:ring-purple-500"
            >
              <option value="">All Inherited Subjects</option>
              {(data?.inherited_subjects || []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.code || "SUB"})
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* 2. Queries Thread List */}
      {loading && !data ? (
        <div className="space-y-4 animate-pulse">
          <div className="h-36 bg-slate-100 rounded-3xl" />
          <div className="h-36 bg-slate-100 rounded-3xl" />
        </div>
      ) : error ? (
        <div className="p-8 bg-red-50 border border-red-200 rounded-3xl text-center space-y-3">
          <AlertCircle className="w-8 h-8 text-red-500 mx-auto" />
          <p className="text-sm font-bold text-red-900">{error}</p>
          <button
            onClick={() => fetchQueries()}
            className="px-4 py-2 bg-red-600 text-white rounded-xl text-xs font-bold"
          >
            Retry
          </button>
        </div>
      ) : (data?.queries || []).length === 0 ? (
        <div className="bg-white rounded-3xl p-16 text-center border border-slate-200/90 shadow-2xs space-y-3">
          <MessageSquare className="w-10 h-10 text-slate-300 mx-auto" />
          <h3 className="text-base font-bold text-slate-800">
            {viewMode === "MY_QUERIES"
              ? "No Academic Doubts Raised Yet"
              : "No Section FAQ Topics Published"}
          </h3>
          <p className="text-xs text-slate-400 max-w-sm mx-auto">
            {viewMode === "MY_QUERIES"
              ? "Have a question regarding classroom lectures, derivations, or assignments? Ask your subject teacher."
              : "Teachers publish common conceptual questions here for the entire section to learn from."}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {data?.queries.map((q) => {
            const isResolved = q.status === "RESOLVED";
            const isClosed = q.status === "CLOSED";

            return (
              <div
                key={q.id}
                className="bg-white rounded-3xl p-6 sm:p-7 border border-slate-200/90 shadow-2xs space-y-4"
              >
                {/* Thread Top Meta */}
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-3 py-1 rounded-full bg-purple-50 border border-purple-100 text-purple-700 text-xs font-black">
                      {q.subject_name}
                    </span>
                    {q.syllabus_topic && (
                      <span className="px-3 py-1 rounded-full bg-slate-100 text-slate-600 text-xs font-semibold">
                        {q.syllabus_topic}
                      </span>
                    )}
                    {q.is_published_to_section_faq && (
                      <span className="px-2.5 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-black uppercase">
                        ★ Section FAQ
                      </span>
                    )}
                  </div>

                  {/* Status Badge & Close Action */}
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-3 py-1 rounded-full text-xs font-black ${
                        isClosed
                          ? "bg-slate-100 text-slate-600"
                          : isResolved
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                          : "bg-blue-50 text-blue-700 border border-blue-100"
                      }`}
                    >
                      {isClosed ? "CLOSED" : isResolved ? "ANSWERED" : "OPEN"}
                    </span>

                    {q.is_own_query && q.status !== "CLOSED" && (
                      <button
                        onClick={() => handleCloseQuery(q.id)}
                        className="px-3 py-1 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg text-xs font-semibold transition cursor-pointer"
                      >
                        Mark Resolved
                      </button>
                    )}
                  </div>
                </div>

                {/* Question Details */}
                <div>
                  <h3 className="text-base font-bold text-slate-900">{q.question_title}</h3>
                  <p className="text-xs text-slate-600 mt-1.5 leading-relaxed whitespace-pre-wrap">
                    {q.question_body}
                  </p>
                  <div className="flex items-center gap-3 mt-3 text-[11px] text-slate-400">
                    <span>
                      Asked on{" "}
                      {new Date(q.created_at).toLocaleDateString("en-IN", {
                        day: "2-digit",
                        month: "short",
                        year: "numeric",
                      })}
                    </span>
                    <span>•</span>
                    <span>Routed to: {q.assigned_teacher_name || "Subject Faculty"}</span>
                  </div>
                </div>

                {/* Faculty Response Box */}
                {q.teacher_reply ? (
                  <div className="p-4 sm:p-5 bg-gradient-to-r from-purple-50/60 to-indigo-50/40 rounded-2xl border border-purple-200/60 space-y-2">
                    <div className="flex items-center justify-between text-xs font-bold text-purple-900">
                      <div className="flex items-center gap-2">
                        <UserCheck className="w-4 h-4 text-purple-600" />
                        <span>Teacher Response from {q.assigned_teacher_name}</span>
                      </div>
                      {q.replied_at && (
                        <span className="text-[10px] text-purple-600/80 font-normal">
                          {new Date(q.replied_at).toLocaleDateString("en-IN", {
                            day: "2-digit",
                            month: "short",
                          })}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-700 leading-relaxed italic pl-3 border-l-2 border-purple-400">
                      &ldquo;{q.teacher_reply}&rdquo;
                    </p>
                  </div>
                ) : (
                  <div className="p-3 bg-slate-50 rounded-xl text-xs text-slate-500 flex items-center gap-2 font-medium">
                    <Clock className="w-4 h-4 text-slate-400" />
                    <span>Awaiting reply from assigned subject faculty.</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 3. Raise Academic Query Modal */}
      {isModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white rounded-3xl w-full max-w-lg p-6 sm:p-8 shadow-2xl relative border border-slate-200">
            <div className="flex items-center justify-between pb-4 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <div className="p-2 bg-purple-50 text-purple-600 rounded-xl">
                  <HelpCircle className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-slate-900 text-sm">Ask Subject Teacher</h3>
                  <p className="text-xs text-slate-500">
                    Direct academic doubt routing to allocated faculty
                  </p>
                </div>
              </div>
              <button
                onClick={() => setIsModalOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-xl hover:bg-slate-100 transition cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSubmitQuery} className="py-5 space-y-4">
              {formError && (
                <div className="p-3 bg-red-50 border border-red-200 text-red-700 text-xs rounded-xl flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{formError}</span>
                </div>
              )}

              {/* Subject Selection */}
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-700">Subject</label>
                <select
                  value={formSubjectId}
                  onChange={(e) => {
                    setFormSubjectId(e.target.value);
                    setFormTopicId("");
                  }}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-bold text-slate-800 focus:outline-none focus:ring-2 focus:ring-purple-500 cursor-pointer"
                  required
                >
                  {(data?.inherited_subjects || []).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.code || "SUB"})
                    </option>
                  ))}
                </select>
                {selectedSubjectTeacher && (
                  <p className="text-[11px] text-purple-700 font-semibold pt-0.5">
                    Assigned Faculty: {selectedSubjectTeacher}
                  </p>
                )}
              </div>

              {/* Optional Syllabus Topic Link */}
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-700">
                  Link Taught Topic (Optional)
                </label>
                <select
                  value={formTopicId}
                  onChange={(e) => setFormTopicId(e.target.value)}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-purple-500 cursor-pointer"
                >
                  <option value="">-- General Subject Doubt --</option>
                  {filteredTopics.map((t) => (
                    <option key={t.id} value={t.id}>
                      Unit {t.unit_number}: {t.topic_covered}
                    </option>
                  ))}
                </select>
              </div>

              {/* Question Title */}
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-700">Doubt Summary / Title</label>
                <input
                  type="text"
                  placeholder="e.g. Clarification on Newton's Second Law derivation"
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-semibold text-slate-900 focus:outline-none focus:ring-2 focus:ring-purple-500"
                  required
                  minLength={5}
                />
              </div>

              {/* Question Body */}
              <div className="space-y-1">
                <label className="text-xs font-bold text-slate-700">Detailed Description</label>
                <textarea
                  rows={4}
                  placeholder="Explain exactly which step or concept requires clarification..."
                  value={formBody}
                  onChange={(e) => setFormBody(e.target.value)}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-purple-500"
                  required
                  minLength={10}
                />
              </div>

              <div className="pt-2 flex items-center justify-end gap-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsModalOpen(false)}
                  className="px-4 py-2.5 text-xs font-bold text-slate-600 hover:bg-slate-100 rounded-xl transition cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex items-center gap-2 px-5 py-2.5 bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white text-xs font-bold rounded-xl shadow-xs transition active:scale-95 cursor-pointer"
                >
                  {submitting ? (
                    <>
                      <RefreshCw className="w-4 h-4 animate-spin" />
                      <span>Submitting...</span>
                    </>
                  ) : (
                    <>
                      <Send className="w-4 h-4" />
                      <span>Post Doubt</span>
                    </>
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
