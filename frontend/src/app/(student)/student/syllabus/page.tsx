"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  BookOpen,
  CheckCircle2,
  Clock,
  Sparkles,
  HelpCircle,
  AlertCircle,
  Save,
  ChevronDown,
  ChevronUp,
  Bookmark,
  Check,
  Search,
  BookMarked,
  GraduationCap,
  ListChecks,
} from "lucide-react";

interface StudentRevision {
  confidence_level: "CONFIDENT" | "NEEDS_REVISION" | "DOUBT";
  personal_notes: string | null;
  updated_at: string;
}

interface SyllabusLogItem {
  log_id: string;
  unit_or_chapter: string;
  topic_title: string;
  lesson_notes: string | null;
  teacher_status: "IN_PROGRESS" | "COMPLETED";
  logged_date: string;
  student_revision: StudentRevision | null;
}

interface SubjectSyllabusData {
  subject_id: string;
  subject_name: string;
  subject_code: string | null;
  teacher_name: string | null;
  total_topics: number;
  completed_topics: number;
  completion_percentage: number;
  logs: SyllabusLogItem[];
}

interface SyllabusResponse {
  overall_summary: {
    total_subjects: number;
    total_topics_logged: number;
    completed_topics_count: number;
    in_progress_topics_count: number;
    overall_completion_percentage: number;
    revision_breakdown: {
      confident_count: number;
      needs_revision_count: number;
      doubt_count: number;
      unmarked_count: number;
    };
  };
  subjects: SubjectSyllabusData[];
}

export default function StudentSyllabusPage() {
  const [data, setData] = useState<SyllabusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeSubjectId, setActiveSubjectId] = useState<string>("ALL");
  const [expandedSubjects, setExpandedSubjects] = useState<Record<string, boolean>>({});

  // Editing notes state per log
  const [editingNotes, setEditingNotes] = useState<Record<string, string>>({});
  const [savingLogId, setSavingLogId] = useState<string | null>(null);
  const [feedbackMsg, setFeedbackMsg] = useState<{ logId: string; text: string } | null>(null);

  const fetchSyllabus = useCallback(async () => {
    setLoading(true);
    try {
      const url =
        activeSubjectId !== "ALL"
          ? `/api/v1/student/syllabus?subject_id=${activeSubjectId}`
          : "/api/v1/student/syllabus";
      const res = await fetch(url);
      if (res.ok) {
        const json: SyllabusResponse = await res.json();
        setData(json);
        // Expand all subjects by default if not set
        setExpandedSubjects((prev) => {
          const next = { ...prev };
          json.subjects.forEach((s) => {
            if (next[s.subject_id] === undefined) {
              next[s.subject_id] = true;
            }
          });
          return next;
        });
      }
    } catch (err) {
      console.error("Failed to load syllabus", err);
    } finally {
      setLoading(false);
    }
  }, [activeSubjectId]);

  useEffect(() => {
    fetchSyllabus();
  }, [fetchSyllabus]);

  const toggleSubject = (subjId: string) => {
    setExpandedSubjects((prev) => ({
      ...prev,
      [subjId]: !prev[subjId],
    }));
  };

  const handleUpdateRevision = async (
    logId: string,
    confidence: "CONFIDENT" | "NEEDS_REVISION" | "DOUBT",
    notes?: string
  ) => {
    setSavingLogId(logId);
    setFeedbackMsg(null);
    try {
      const currentNotes =
        notes !== undefined ? notes : editingNotes[logId] ?? "";

      const res = await fetch(`/api/v1/student/syllabus/logs/${logId}/revision`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confidence_level: confidence,
          personal_notes: currentNotes.trim() || null,
        }),
      });

      if (res.ok) {
        setFeedbackMsg({ logId, text: "Revision tag saved!" });
        // Optimistic UI update
        setData((prev) => {
          if (!prev) return prev;
          let newConfident = 0;
          let newNeedsRev = 0;
          let newDoubt = 0;

          const updatedSubjects = prev.subjects.map((subj) => ({
            ...subj,
            logs: subj.logs.map((l) => {
              if (l.log_id === logId) {
                return {
                  ...l,
                  student_revision: {
                    confidence_level: confidence,
                    personal_notes: currentNotes.trim() || null,
                    updated_at: new Date().toISOString(),
                  },
                };
              }
              return l;
            }),
          }));

          // Recalculate breakdown
          updatedSubjects.forEach((s) => {
            s.logs.forEach((l) => {
              if (l.student_revision?.confidence_level === "CONFIDENT") newConfident++;
              else if (l.student_revision?.confidence_level === "NEEDS_REVISION") newNeedsRev++;
              else if (l.student_revision?.confidence_level === "DOUBT") newDoubt++;
            });
          });

          const totalLogged = prev.overall_summary.total_topics_logged;
          const unmarked = Math.max(0, totalLogged - (newConfident + newNeedsRev + newDoubt));

          return {
            ...prev,
            overall_summary: {
              ...prev.overall_summary,
              revision_breakdown: {
                confident_count: newConfident,
                needs_revision_count: newNeedsRev,
                doubt_count: newDoubt,
                unmarked_count: unmarked,
              },
            },
            subjects: updatedSubjects,
          };
        });

        setTimeout(() => setFeedbackMsg(null), 2000);
      }
    } catch (err) {
      console.error("Failed to update revision", err);
    } finally {
      setSavingLogId(null);
    }
  };

  const summary = data?.overall_summary || {
    total_subjects: 0,
    total_topics_logged: 0,
    completed_topics_count: 0,
    in_progress_topics_count: 0,
    overall_completion_percentage: 0,
    revision_breakdown: {
      confident_count: 0,
      needs_revision_count: 0,
      doubt_count: 0,
      unmarked_count: 0,
    },
  };

  return (
    <div className="space-y-6">
      {/* Title Header */}
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 flex items-center gap-2.5">
          <ListChecks className="w-6 h-6 text-blue-600" />
          Syllabus Progress &amp; Revision Tracker
        </h1>
        <p className="text-xs text-slate-500 mt-1">
          Monitor topics taught in class, rate your understanding, and organize personal exam revision
        </p>
      </div>

      {/* 1. Syllabus Overview Header & Confidence Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Overall Completion Card */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs md:col-span-1 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                Curriculum Covered
              </span>
              <span className="text-sm font-bold text-blue-600">
                {summary.completed_topics_count} / {summary.total_topics_logged} Topics
              </span>
            </div>
            <div className="mt-3 flex items-baseline gap-2">
              <span className="text-3xl font-extrabold text-slate-900">
                {summary.overall_completion_percentage}%
              </span>
              <span className="text-xs text-slate-500 font-medium">Completed</span>
            </div>

            {/* Progress Bar */}
            <div className="w-full bg-slate-100 rounded-full h-3 mt-3 overflow-hidden">
              <div
                className="bg-blue-600 h-full rounded-full transition-all duration-500"
                style={{ width: `${Math.min(100, summary.overall_completion_percentage)}%` }}
              />
            </div>
          </div>

          <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-500">
            <span>{summary.total_subjects} Enrolled Subjects</span>
            <span>{summary.in_progress_topics_count} in Progress</span>
          </div>
        </div>

        {/* Revision Confidence Breakdown */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs md:col-span-2 flex flex-col justify-between">
          <div>
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400 block mb-3">
              Your Personal Revision Confidence
            </span>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {/* Confident */}
              <div className="bg-emerald-50 border border-emerald-200/80 rounded-xl p-3.5">
                <div className="flex items-center gap-1.5 text-emerald-800 text-[11px] font-bold">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                  Confident
                </div>
                <div className="text-2xl font-extrabold text-emerald-900 mt-1">
                  {summary.revision_breakdown.confident_count}
                </div>
                <span className="text-[10px] text-emerald-700 block mt-0.5">Exam ready</span>
              </div>

              {/* Needs Revision */}
              <div className="bg-amber-50 border border-amber-200/80 rounded-xl p-3.5">
                <div className="flex items-center gap-1.5 text-amber-800 text-[11px] font-bold">
                  <Clock className="w-3.5 h-3.5 text-amber-600" />
                  Needs Revision
                </div>
                <div className="text-2xl font-extrabold text-amber-900 mt-1">
                  {summary.revision_breakdown.needs_revision_count}
                </div>
                <span className="text-[10px] text-amber-700 block mt-0.5">Review before test</span>
              </div>

              {/* Doubt */}
              <div className="bg-rose-50 border border-rose-200/80 rounded-xl p-3.5">
                <div className="flex items-center gap-1.5 text-rose-800 text-[11px] font-bold">
                  <HelpCircle className="w-3.5 h-3.5 text-rose-600" />
                  Doubt
                </div>
                <div className="text-2xl font-extrabold text-rose-900 mt-1">
                  {summary.revision_breakdown.doubt_count}
                </div>
                <span className="text-[10px] text-rose-700 block mt-0.5">Ask faculty</span>
              </div>

              {/* Unmarked */}
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                <div className="flex items-center gap-1.5 text-slate-700 text-[11px] font-bold">
                  <Sparkles className="w-3.5 h-3.5 text-slate-400" />
                  Untagged
                </div>
                <div className="text-2xl font-extrabold text-slate-800 mt-1">
                  {summary.revision_breakdown.unmarked_count}
                </div>
                <span className="text-[10px] text-slate-500 block mt-0.5">Not yet rated</span>
              </div>
            </div>
          </div>

          <p className="text-[11px] text-slate-400 mt-3 pt-2 border-t border-slate-100">
            Click on confidence tags beside any chapter or topic below to bookmark your study priority.
          </p>
        </div>
      </div>

      {/* Filter Tabs by Subject */}
      <div className="bg-white p-3 rounded-2xl border border-slate-200/90 shadow-2xs flex items-center gap-2 overflow-x-auto scrollbar-none">
        <button
          onClick={() => setActiveSubjectId("ALL")}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-bold whitespace-nowrap transition cursor-pointer ${
            activeSubjectId === "ALL"
              ? "bg-blue-600 text-white shadow-xs"
              : "bg-slate-100 text-slate-600 hover:bg-slate-200"
          }`}
        >
          All Subjects ({data?.subjects?.length || 0})
        </button>
        {data?.subjects?.map((s) => (
          <button
            key={s.subject_id}
            onClick={() => setActiveSubjectId(s.subject_id)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-bold whitespace-nowrap transition cursor-pointer ${
              activeSubjectId === s.subject_id
                ? "bg-blue-600 text-white shadow-xs"
                : "bg-slate-100 text-slate-600 hover:bg-slate-200"
            }`}
          >
            {s.subject_name} ({s.completion_percentage}%)
          </button>
        ))}
      </div>

      {/* 2. Subject Syllabus Accordion & Topic List */}
      {loading ? (
        <div className="py-20 bg-white rounded-2xl border border-slate-200 text-center">
          <div className="inline-block w-8 h-8 border-3 border-blue-600 border-t-transparent rounded-full animate-spin mb-2" />
          <p className="text-xs font-medium text-slate-400">Loading syllabus logs...</p>
        </div>
      ) : !data?.subjects || data.subjects.length === 0 ? (
        <div className="py-16 bg-white rounded-2xl border border-slate-200 text-center p-8">
          <BookOpen className="w-10 h-10 text-slate-300 mx-auto mb-2" />
          <h3 className="text-sm font-bold text-slate-800">No Curriculum Subjects Found</h3>
          <p className="text-xs text-slate-500 mt-1">
            Subjects have not been assigned to your class yet.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {data.subjects.map((subject) => {
            const isExpanded = expandedSubjects[subject.subject_id] ?? true;

            return (
              <div
                key={subject.subject_id}
                className="bg-white rounded-2xl border border-slate-200/90 shadow-2xs overflow-hidden transition"
              >
                {/* Subject Accordion Header */}
                <div
                  onClick={() => toggleSubject(subject.subject_id)}
                  className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 cursor-pointer hover:bg-slate-50/80 transition"
                >
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center font-bold text-sm shrink-0">
                      {subject.subject_name.slice(0, 2).toUpperCase()}
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <h2 className="text-base font-bold text-slate-900">
                          {subject.subject_name}
                        </h2>
                        {subject.subject_code && (
                          <span className="px-2 py-0.5 bg-slate-100 text-slate-500 rounded text-[10px] font-mono">
                            {subject.subject_code}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">
                        {subject.teacher_name ? `Faculty: ${subject.teacher_name}` : "Faculty Assigned"}
                        {" • "}
                        {subject.total_topics} topics logged
                      </p>
                    </div>
                  </div>

                  {/* Progress & Chevron */}
                  <div className="flex items-center gap-4 sm:justify-end">
                    <div className="text-right">
                      <span className="text-xs font-bold text-slate-900 block">
                        {subject.completed_topics} / {subject.total_topics} Completed
                      </span>
                      <div className="w-32 bg-slate-100 rounded-full h-2 mt-1 overflow-hidden">
                        <div
                          className="bg-blue-600 h-full rounded-full"
                          style={{ width: `${Math.min(100, subject.completion_percentage)}%` }}
                        />
                      </div>
                    </div>
                    <button className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg">
                      {isExpanded ? (
                        <ChevronUp className="w-5 h-5" />
                      ) : (
                        <ChevronDown className="w-5 h-5" />
                      )}
                    </button>
                  </div>
                </div>

                {/* Topics List Body */}
                {isExpanded && (
                  <div className="border-t border-slate-100 divide-y divide-slate-100">
                    {subject.logs.length === 0 ? (
                      <div className="p-6 text-center text-xs text-slate-400">
                        The subject teacher has not posted any lesson diary or syllabus entries for this section yet.
                      </div>
                    ) : (
                      subject.logs.map((log) => {
                        const currentConf = log.student_revision?.confidence_level;
                        const isSaving = savingLogId === log.log_id;
                        const isCompleted = log.teacher_status === "COMPLETED";

                        return (
                          <div
                            key={log.log_id}
                            className="p-5 hover:bg-slate-50/50 transition flex flex-col md:flex-row md:items-start justify-between gap-4"
                          >
                            {/* Topic Details */}
                            <div className="flex-1">
                              <div className="flex items-center gap-2 mb-1">
                                <span className="text-[11px] font-bold text-blue-700 bg-blue-50 px-2 py-0.5 rounded">
                                  {log.unit_or_chapter}
                                </span>
                                {isCompleted ? (
                                  <span className="text-[10px] font-bold text-emerald-800 bg-emerald-100 px-2 py-0.5 rounded flex items-center gap-1">
                                    <Check className="w-3 h-3" />
                                    Taught
                                  </span>
                                ) : (
                                  <span className="text-[10px] font-bold text-amber-800 bg-amber-100 px-2 py-0.5 rounded flex items-center gap-1">
                                    <Clock className="w-3 h-3" />
                                    In Progress
                                  </span>
                                )}
                                {log.logged_date && (
                                  <span className="text-[11px] text-slate-400 ml-1">
                                    {log.logged_date}
                                  </span>
                                )}
                              </div>

                              <h3 className="text-sm font-bold text-slate-900 mt-1">
                                {log.topic_title}
                              </h3>

                              {log.lesson_notes && (
                                <p className="text-xs text-slate-600 mt-1.5 leading-relaxed bg-slate-50 p-2.5 rounded-xl border border-slate-100">
                                  <span className="font-semibold text-slate-700">Teacher Note: </span>
                                  {log.lesson_notes}
                                </p>
                              )}

                              {/* Personal Study Notes Input */}
                              <div className="mt-3 flex items-center gap-2">
                                <input
                                  type="text"
                                  placeholder="Add personal revision reminder (e.g. review formulas, practice Q4)..."
                                  value={
                                    editingNotes[log.log_id] !== undefined
                                      ? editingNotes[log.log_id]
                                      : log.student_revision?.personal_notes || ""
                                  }
                                  onChange={(e) =>
                                    setEditingNotes((prev) => ({
                                      ...prev,
                                      [log.log_id]: e.target.value,
                                    }))
                                  }
                                  className="text-xs bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5 flex-1 text-slate-800 placeholder:text-slate-400 focus:bg-white focus:outline-hidden focus:ring-1 focus:ring-blue-500/30"
                                />
                                <button
                                  type="button"
                                  disabled={isSaving}
                                  onClick={() =>
                                    handleUpdateRevision(
                                      log.log_id,
                                      currentConf || "NEEDS_REVISION",
                                      editingNotes[log.log_id]
                                    )
                                  }
                                  className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold flex items-center gap-1 transition cursor-pointer"
                                >
                                  <Save className="w-3.5 h-3.5" />
                                  <span>Save</span>
                                </button>
                              </div>

                              {feedbackMsg?.logId === log.log_id && (
                                <span className="text-[10px] text-emerald-600 font-bold block mt-1">
                                  ✓ {feedbackMsg.text}
                                </span>
                              )}
                            </div>

                            {/* Revision Confidence Selector Buttons */}
                            <div className="shrink-0 flex sm:flex-col gap-1.5 items-end justify-center">
                              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider block">
                                Revision Status
                              </span>
                              <div className="flex items-center gap-1">
                                {/* Confident Button */}
                                <button
                                  type="button"
                                  disabled={isSaving}
                                  onClick={() => handleUpdateRevision(log.log_id, "CONFIDENT")}
                                  className={`px-2.5 py-1.5 rounded-xl text-[11px] font-bold transition flex items-center gap-1 cursor-pointer ${
                                    currentConf === "CONFIDENT"
                                      ? "bg-emerald-600 text-white shadow-xs"
                                      : "bg-slate-100 text-slate-600 hover:bg-emerald-50 hover:text-emerald-700"
                                  }`}
                                >
                                  <CheckCircle2 className="w-3 h-3" />
                                  <span>Confident</span>
                                </button>

                                {/* Needs Revision Button */}
                                <button
                                  type="button"
                                  disabled={isSaving}
                                  onClick={() => handleUpdateRevision(log.log_id, "NEEDS_REVISION")}
                                  className={`px-2.5 py-1.5 rounded-xl text-[11px] font-bold transition flex items-center gap-1 cursor-pointer ${
                                    currentConf === "NEEDS_REVISION"
                                      ? "bg-amber-500 text-white shadow-xs"
                                      : "bg-slate-100 text-slate-600 hover:bg-amber-50 hover:text-amber-700"
                                  }`}
                                >
                                  <Clock className="w-3 h-3" />
                                  <span>Revision</span>
                                </button>

                                {/* Doubt Button */}
                                <button
                                  type="button"
                                  disabled={isSaving}
                                  onClick={() => handleUpdateRevision(log.log_id, "DOUBT")}
                                  className={`px-2.5 py-1.5 rounded-xl text-[11px] font-bold transition flex items-center gap-1 cursor-pointer ${
                                    currentConf === "DOUBT"
                                      ? "bg-rose-600 text-white shadow-xs"
                                      : "bg-slate-100 text-slate-600 hover:bg-rose-50 hover:text-rose-700"
                                  }`}
                                >
                                  <HelpCircle className="w-3 h-3" />
                                  <span>Doubt</span>
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
