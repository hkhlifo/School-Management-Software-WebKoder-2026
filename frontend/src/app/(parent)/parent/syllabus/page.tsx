"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  ListChecks,
  BookOpen,
  GraduationCap,
  Calendar,
  CheckCircle2,
  Clock,
  AlertTriangle,
  HelpCircle,
  ChevronDown,
  ChevronUp,
  Loader2,
  RefreshCw,
  AlertCircle,
  Smile,
  Meh,
  Frown,
} from "lucide-react";

interface TopicItem {
  id: string;
  unit_number: number;
  unit_title: string;
  topic_covered: string;
  completion_status: "IN_PROGRESS" | "COMPLETED";
  taught_date: string;
  teacher_remarks?: string | null;
  teacher_name?: string | null;
  student_confidence: string;
  student_revision_notes?: string | null;
}

interface SubjectSyllabus {
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
  assigned_teacher?: string | null;
  total_topics: number;
  completed_topics: number;
  in_progress_topics: number;
  completion_percentage: number;
  topics: TopicItem[];
}

interface SyllabusData {
  student_id: string;
  student_name: string;
  class_name: string;
  section_name: string;
  overall_summary: {
    total_subjects: number;
    total_topics_logged: number;
    completed_topics_count: number;
    in_progress_topics_count: number;
    overall_completion_percentage: number;
    confidence_breakdown: {
      confident_count: number;
      needs_practice_count: number;
      struggling_count: number;
    };
  };
  subjects: SubjectSyllabus[];
}

export default function ParentSyllabusPage() {
  const [data, setData] = useState<SyllabusData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedSubjects, setExpandedSubjects] = useState<Record<string, boolean>>({});

  const fetchSyllabus = useCallback(async () => {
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

      const res = await fetch(`/api/v1/parent/syllabus?student_id=${encodeURIComponent(studentId)}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load syllabus progress.");
      }

      const json = await res.json();
      const parsed: SyllabusData = json.data || json;
      setData(parsed);

      // Default expand the first subject
      if (parsed.subjects && parsed.subjects.length > 0) {
        setExpandedSubjects({ [parsed.subjects[0].subject_id]: true });
      }
    } catch (err: any) {
      console.error("Syllabus fetch error", err);
      setError(err.message || "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSyllabus();
  }, [fetchSyllabus]);

  const toggleExpand = (subId: string) => {
    setExpandedSubjects((prev) => ({
      ...prev,
      [subId]: !prev[subId],
    }));
  };

  if (loading && !data) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-slate-500 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
        <p className="text-xs font-semibold">Loading live syllabus progress and confidence overlay...</p>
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
          <h3 className="text-sm font-bold text-slate-800">Syllabus Unavailable</h3>
          <p className="text-xs text-slate-500 mt-1">{error || "Could not retrieve syllabus progress."}</p>
        </div>
        <button
          type="button"
          onClick={() => fetchSyllabus()}
          className="inline-flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition cursor-pointer shadow-xs"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const summary = data.overall_summary;
  const confidence = summary.confidence_breakdown || {
    confident_count: 0,
    needs_practice_count: 0,
    struggling_count: 0,
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header Banner */}
      <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-purple-600 text-white flex items-center justify-center font-bold text-lg shadow-md shadow-purple-500/20">
            <ListChecks className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-slate-900">
                {data.student_name}’s Syllabus & Revision Tracker
              </h1>
              <span className="text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-200 px-2 py-0.5 rounded-full">
                {data.class_name} • {data.section_name}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Live curriculum progress paired with your child’s self-reported understanding
            </p>
          </div>
        </div>

        {/* Confidence Legend */}
        <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold">
          <span className="px-2.5 py-1 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
            <Smile className="w-3 h-3 text-emerald-600" />
            <span>Confident ({confidence.confident_count})</span>
          </span>
          <span className="px-2.5 py-1 rounded-xl bg-amber-50 text-amber-700 border border-amber-200 flex items-center gap-1">
            <Meh className="w-3 h-3 text-amber-600" />
            <span>Needs Practice ({confidence.needs_practice_count})</span>
          </span>
          <span className="px-2.5 py-1 rounded-xl bg-rose-50 text-rose-700 border border-rose-200 flex items-center gap-1">
            <Frown className="w-3 h-3 text-rose-600" />
            <span>Struggling ({confidence.struggling_count})</span>
          </span>
        </div>
      </div>

      {/* Progress Telemetry Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Curriculum Coverage</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {summary.overall_completion_percentage}%
            </span>
            <span className="text-[10px] font-semibold text-slate-500">Taught</span>
          </div>
          <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
            <div
              className="bg-purple-600 h-1.5 rounded-full"
              style={{ width: `${Math.min(100, summary.overall_completion_percentage)}%` }}
            ></div>
          </div>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Chapters / Topics</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-slate-900">
              {summary.total_topics_logged}
            </span>
            <span className="text-[10px] font-bold text-purple-700 bg-purple-50 px-1.5 py-0.5 rounded-md border border-purple-200">
              {summary.completed_topics_count} Completed
            </span>
          </div>
          <p className="text-[11px] text-slate-400">Teacher lesson logs recorded</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Topics Mastered</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-emerald-600">
              {confidence.confident_count}
            </span>
            <span className="text-[10px] font-bold text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded-md border border-emerald-200">
              High Confidence
            </span>
          </div>
          <p className="text-[11px] text-slate-400">Self-reported by student</p>
        </div>

        <div className="bg-white p-5 rounded-3xl border border-slate-200 shadow-xs space-y-1.5">
          <span className="text-xs font-semibold text-slate-400">Revision Focus Areas</span>
          <div className="flex items-baseline gap-2">
            <span className="text-2xl sm:text-3xl font-extrabold text-rose-600">
              {confidence.needs_practice_count + confidence.struggling_count}
            </span>
            {confidence.struggling_count > 0 && (
              <span className="text-[10px] font-bold text-rose-700 bg-rose-50 px-1.5 py-0.5 rounded-md border border-rose-200">
                {confidence.struggling_count} Need Help
              </span>
            )}
          </div>
          <p className="text-[11px] text-slate-400">Target for homework assistance</p>
        </div>
      </div>

      {/* Subjects & Chapter Accordions */}
      <div className="space-y-4">
        {data.subjects.map((sub) => {
          const isExpanded = Boolean(expandedSubjects[sub.subject_id]);
          const strugglingCount = sub.topics.filter((t) =>
            ["STRUGGLING", "DOUBT"].includes(t.student_confidence?.toUpperCase())
          ).length;

          return (
            <div
              key={sub.subject_id}
              className="bg-white rounded-3xl border border-slate-200 shadow-xs overflow-hidden transition"
            >
              {/* Subject Bar Trigger */}
              <button
                type="button"
                onClick={() => toggleExpand(sub.subject_id)}
                className="w-full p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 text-left hover:bg-slate-50/50 transition cursor-pointer"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-slate-900">{sub.subject_name}</h3>
                    {sub.subject_code && (
                      <span className="text-[10px] font-mono font-bold bg-slate-100 text-slate-600 px-1.5 py-0.5 rounded-md">
                        {sub.subject_code}
                      </span>
                    )}
                    {strugglingCount > 0 && (
                      <span className="text-[10px] font-bold text-rose-700 bg-rose-50 border border-rose-200 px-2 py-0.5 rounded-full flex items-center gap-1">
                        <AlertTriangle className="w-3 h-3 text-rose-600" />
                        <span>{strugglingCount} Struggling Topic{strugglingCount > 1 ? "s" : ""}</span>
                      </span>
                    )}
                  </div>
                  {sub.assigned_teacher && (
                    <p className="text-xs text-slate-400 flex items-center gap-1">
                      <GraduationCap className="w-3.5 h-3.5" />
                      <span>Faculty: {sub.assigned_teacher}</span>
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-4 self-end sm:self-auto">
                  <div className="text-right">
                    <span className="text-sm font-extrabold text-slate-900">
                      {sub.completion_percentage}%
                    </span>
                    <span className="text-[10px] text-slate-400 block">
                      {sub.completed_topics} / {sub.total_topics} Topics Done
                    </span>
                  </div>

                  <div className="w-20 bg-slate-100 rounded-full h-2 overflow-hidden">
                    <div
                      className="bg-purple-600 h-2 rounded-full"
                      style={{ width: `${Math.min(100, sub.completion_percentage)}%` }}
                    ></div>
                  </div>

                  <div className="w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center text-slate-500">
                    {isExpanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  </div>
                </div>
              </button>

              {/* Topics Details (when expanded) */}
              {isExpanded && (
                <div className="p-5 border-t border-slate-100 bg-slate-50/30 space-y-3">
                  {sub.topics.length > 0 ? (
                    <div className="divide-y divide-slate-100">
                      {sub.topics.map((topic) => {
                        const confUpper = (topic.student_confidence || "UNMARKED").toUpperCase();
                        const isStruggling = ["STRUGGLING", "DOUBT"].includes(confUpper);
                        const isNeedsPractice = ["NEEDS_PRACTICE", "NEEDS_REVISION"].includes(confUpper);
                        const isConfident = confUpper === "CONFIDENT";

                        return (
                          <div
                            key={topic.id}
                            className="py-3 flex flex-col md:flex-row md:items-start justify-between gap-3"
                          >
                            <div className="space-y-1">
                              <div className="flex items-center gap-2">
                                <span className="text-[10px] font-mono font-bold text-slate-400">
                                  Unit {topic.unit_number}
                                </span>
                                <h4 className="text-xs font-bold text-slate-900">{topic.unit_title}</h4>
                                <span
                                  className={`text-[9px] font-bold px-1.5 py-0.5 rounded-sm uppercase tracking-wider ${
                                    topic.completion_status === "COMPLETED"
                                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                      : "bg-slate-100 text-slate-500"
                                  }`}
                                >
                                  {topic.completion_status}
                                </span>
                              </div>
                              <p className="text-xs text-slate-600 font-medium">{topic.topic_covered}</p>
                              {topic.student_revision_notes && (
                                <p className="text-[11px] text-purple-700 bg-purple-50/80 border border-purple-200/80 p-2 rounded-xl mt-1 max-w-xl">
                                  <strong>Child’s Revision Note:</strong> {topic.student_revision_notes}
                                </p>
                              )}
                            </div>

                            {/* Confidence Overlay Badge */}
                            <div className="self-end md:self-auto shrink-0 flex items-center gap-2">
                              {isConfident ? (
                                <span className="px-2.5 py-1 rounded-xl text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                                  <Smile className="w-3.5 h-3.5" />
                                  <span>Confident</span>
                                </span>
                              ) : isNeedsPractice ? (
                                <span className="px-2.5 py-1 rounded-xl text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 flex items-center gap-1">
                                  <Meh className="w-3.5 h-3.5" />
                                  <span>Needs Practice</span>
                                </span>
                              ) : isStruggling ? (
                                <span className="px-2.5 py-1 rounded-xl text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-300 ring-1 ring-rose-500/20 flex items-center gap-1 animate-pulse">
                                  <Frown className="w-3.5 h-3.5 text-rose-600" />
                                  <span>Struggling</span>
                                </span>
                              ) : (
                                <span className="px-2.5 py-1 rounded-xl text-[11px] font-medium bg-slate-100 text-slate-400">
                                  Unmarked
                                </span>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="py-6 text-center text-xs text-slate-400">
                      No lesson logs recorded yet for this subject.
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
