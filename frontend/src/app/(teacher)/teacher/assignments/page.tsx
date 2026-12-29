"use client";

import React, { useState, useEffect, useMemo, useCallback } from "react";
import {
  BookOpen,
  Calendar,
  CheckCircle2,
  AlertCircle,
  Plus,
  Trash2,
  Clock,
  Check,
  RotateCw,
  Sparkles,
  Layers,
  ChevronRight,
  FileText,
  Pencil,
  Bookmark,
  TrendingUp,
  AlertTriangle,
  Loader2,
  Filter,
} from "lucide-react";

interface SubjectAssignmentOption {
  assignment_id: string;
  section_id: string;
  section_name: string;
  class_id: string;
  class_name: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  display_label: string;
}

interface HomeworkItem {
  id: string;
  section_id: string;
  subject_id: string;
  teacher_id: string;
  title: string;
  description: string | null;
  assigned_date: string;
  due_date: string;
  max_score: number;
  status: string;
  is_past_due: boolean;
  class_name: string;
  section_name: string;
  subject_name: string;
  subject_code: string;
  created_at: string | null;
}

interface SyllabusTelemetry {
  total_topics_logged: number;
  completed_topics_count: number;
  in_progress_count: number;
  completion_percentage: number;
}

interface SyllabusLogItem {
  id: string;
  section_id: string;
  subject_id: string;
  teacher_id: string;
  unit_number: number;
  unit_title: string;
  topic_covered: string;
  completion_status: string;
  taught_date: string | null;
  remarks: string | null;
  created_at: string | null;
}

export default function TeacherAssignmentsAndSyllabusPage() {
  const [activeTab, setActiveTab] = useState<"homework" | "syllabus">("homework");
  const [loadingContext, setLoadingContext] = useState(true);
  const [allocations, setAllocations] = useState<SubjectAssignmentOption[]>([]);
  const [selectedAllocationKey, setSelectedAllocationKey] = useState<string>("");

  // Homework State
  const [homeworkList, setHomeworkList] = useState<HomeworkItem[]>([]);
  const [loadingHomework, setLoadingHomework] = useState(false);
  const [isPostModalOpen, setIsPostModalOpen] = useState(false);
  const [postingHomework, setPostingHomework] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [editingHomework, setEditingHomework] = useState<HomeworkItem | null>(null);

  const [hwTitle, setHwTitle] = useState("");
  const [hwDesc, setHwDesc] = useState("");
  const [hwAssignedDate, setHwAssignedDate] = useState(() => new Date().toISOString().split("T")[0]);
  const [hwDueDate, setHwDueDate] = useState(() => new Date().toISOString().split("T")[0]);
  const [hwMaxScore, setHwMaxScore] = useState("10");

  // Syllabus State
  const [syllabusLogs, setSyllabusLogs] = useState<SyllabusLogItem[]>([]);
  const [telemetry, setTelemetry] = useState<SyllabusTelemetry | null>(null);
  const [loadingSyllabus, setLoadingSyllabus] = useState(false);
  const [togglingLogId, setTogglingLogId] = useState<string | null>(null);

  const [logUnitNo, setLogUnitNo] = useState("1");
  const [logUnitTitle, setLogUnitTitle] = useState("");
  const [logTopic, setLogTopic] = useState("");
  const [logStatus, setLogStatus] = useState<"IN_PROGRESS" | "COMPLETED">("IN_PROGRESS");
  const [logTaughtDate, setLogTaughtDate] = useState(() => new Date().toISOString().split("T")[0]);
  const [logNotes, setLogNotes] = useState("");
  const [loggingTopic, setLoggingTopic] = useState(false);

  // Status & Feedback banners
  const [bannerMsg, setBannerMsg] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const showBanner = (type: "success" | "error", text: string) => {
    setBannerMsg({ type, text });
    setTimeout(() => {
      setBannerMsg(null);
    }, 4000);
  };

  // 1. Initial Load: Fetch Teacher Context for Allocations
  useEffect(() => {
    async function init() {
      try {
        setLoadingContext(true);
        const res = await fetch("/api/v1/teacher/context");
        if (res.ok) {
          const body = await res.json();
          const subAssignments = body.data?.subject_assignments || [];
          const opts: SubjectAssignmentOption[] = subAssignments.map((sa: any) => ({
            assignment_id: sa.assignment_id,
            section_id: sa.section_id,
            section_name: sa.section_name,
            class_id: sa.class_id,
            class_name: sa.class_name,
            subject_id: sa.subject_id,
            subject_name: sa.subject_name,
            subject_code: sa.subject_code,
            display_label: `[${sa.class_name} - ${sa.section_name}] ${sa.subject_name} (${sa.subject_code || "CORE"})`,
          }));
          setAllocations(opts);
          if (opts.length > 0) {
            setSelectedAllocationKey(`${opts[0].section_id}::${opts[0].subject_id}`);
          }
        }
      } catch (err) {
        console.error("Failed to load teacher context", err);
      } finally {
        setLoadingContext(false);
      }
    }
    init();
  }, []);

  const activeAllocation = useMemo(() => {
    if (!selectedAllocationKey) return null;
    const [secId, subId] = selectedAllocationKey.split("::");
    return allocations.find((a) => a.section_id === secId && a.subject_id === subId) || null;
  }, [selectedAllocationKey, allocations]);

  // 2. Load Homework
  const fetchHomework = useCallback(async () => {
    if (!activeAllocation) return;
    try {
      setLoadingHomework(true);
      const url = `/api/v1/teacher/assignments?section_id=${activeAllocation.section_id}&subject_id=${activeAllocation.subject_id}`;
      const res = await fetch(url);
      if (res.ok) {
        const json = await res.json();
        setHomeworkList(json.data?.assignments || []);
      } else {
        const errJson = await res.json().catch(() => ({}));
        showBanner("error", errJson.detail || "Failed to load homework assignments.");
      }
    } catch (err) {
      showBanner("error", "Network error while loading homework.");
    } finally {
      setLoadingHomework(false);
    }
  }, [activeAllocation]);

  // 3. Load Syllabus Logs
  const fetchSyllabus = useCallback(async () => {
    if (!activeAllocation) return;
    try {
      setLoadingSyllabus(true);
      const url = `/api/v1/teacher/syllabus/logs?section_id=${activeAllocation.section_id}&subject_id=${activeAllocation.subject_id}`;
      const res = await fetch(url);
      if (res.ok) {
        const json = await res.json();
        setSyllabusLogs(json.data?.logs || []);
        setTelemetry(json.data?.telemetry || null);
      } else {
        const errJson = await res.json().catch(() => ({}));
        showBanner("error", errJson.detail || "Failed to load syllabus tracker.");
      }
    } catch (err) {
      showBanner("error", "Network error while loading syllabus.");
    } finally {
      setLoadingSyllabus(false);
    }
  }, [activeAllocation]);

  // Re-fetch on active tab or allocation change
  useEffect(() => {
    if (!activeAllocation) return;
    if (activeTab === "homework") {
      fetchHomework();
    } else {
      fetchSyllabus();
    }
  }, [activeTab, activeAllocation, fetchHomework, fetchSyllabus]);

  const openHomeworkForm = (item: HomeworkItem | null) => {
    if (!item && !editingHomework) {
      setIsPostModalOpen(true); // keep a draft that was closed without posting
      return;
    }
    const today = new Date().toISOString().split("T")[0];
    setEditingHomework(item);
    setHwTitle(item?.title ?? "");
    setHwDesc(item?.description ?? "");
    setHwAssignedDate(item?.assigned_date ?? today);
    setHwDueDate(item?.due_date ?? today);
    setHwMaxScore(String(item?.max_score ?? 10));
    setIsPostModalOpen(true);
  };

  // Handler: Post or edit homework
  const handlePostHomework = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAllocation) return;

    if (!hwTitle.trim()) {
      showBanner("error", "Assignment Title is required.");
      return;
    }
    if (hwDueDate < hwAssignedDate) {
      showBanner("error", "Due date cannot be earlier than assigned date.");
      return;
    }

    try {
      setPostingHomework(true);
      const details = {
        title: hwTitle.trim(),
        description: hwDesc.trim() || null,
        due_date: hwDueDate,
        max_score: parseFloat(hwMaxScore) || 10.0,
      };
      const res = await fetch(
        editingHomework ? `/api/v1/teacher/assignments/${editingHomework.id}` : "/api/v1/teacher/assignments",
        {
          method: editingHomework ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            editingHomework
              ? details
              : {
                  ...details,
                  section_id: activeAllocation.section_id,
                  subject_id: activeAllocation.subject_id,
                  assigned_date: hwAssignedDate,
                }
          ),
        }
      );

      if (res.ok) {
        showBanner("success", editingHomework ? "Homework updated." : "Homework assignment successfully published!");
        setHwTitle("");
        setHwDesc("");
        setIsPostModalOpen(false);
        await fetchHomework();
      } else {
        const err = await res.json().catch(() => ({}));
        showBanner("error", err.detail || "Failed to create homework.");
      }
    } catch (err) {
      showBanner("error", "Failed to submit homework.");
    } finally {
      setPostingHomework(false);
    }
  };

  // Handler: Delete Homework
  const handleDeleteHomework = async (id: string) => {
    if (!confirm("Are you sure you want to delete this homework assignment?")) return;
    try {
      setDeletingId(id);
      const res = await fetch(`/api/v1/teacher/assignments/${id}`, {
        method: "DELETE",
      });
      if (res.ok) {
        showBanner("success", "Homework assignment deleted.");
        setHomeworkList((prev) => prev.filter((item) => item.id !== id));
      } else {
        const err = await res.json().catch(() => ({}));
        showBanner("error", err.detail || "Failed to delete assignment.");
      }
    } catch (err) {
      showBanner("error", "Network error deleting assignment.");
    } finally {
      setDeletingId(null);
    }
  };

  // Handler: Log Syllabus Lesson
  const handleLogSyllabus = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeAllocation) return;

    const unitNum = parseInt(logUnitNo, 10);
    if (isNaN(unitNum) || unitNum < 1) {
      showBanner("error", "Unit / Chapter Number must be at least 1.");
      return;
    }
    if (!logUnitTitle.trim()) {
      showBanner("error", "Unit Title is required.");
      return;
    }
    if (!logTopic.trim()) {
      showBanner("error", "Topic Covered is required.");
      return;
    }

    try {
      setLoggingTopic(true);
      const res = await fetch("/api/v1/teacher/syllabus/logs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          section_id: activeAllocation.section_id,
          subject_id: activeAllocation.subject_id,
          unit_number: unitNum,
          unit_title: logUnitTitle.trim(),
          topic_covered: logTopic.trim(),
          completion_status: logStatus,
          taught_date: logTaughtDate,
          remarks: logNotes.trim() || null,
        }),
      });

      if (res.ok) {
        showBanner("success", "Syllabus topic logged successfully!");
        setLogTopic("");
        setLogNotes("");
        await fetchSyllabus();
      } else {
        const err = await res.json().catch(() => ({}));
        showBanner("error", err.detail || "Failed to log syllabus topic.");
      }
    } catch (err) {
      showBanner("error", "Network error logging topic.");
    } finally {
      setLoggingTopic(false);
    }
  };

  // Handler: Toggle Topic Status
  const handleToggleLogStatus = async (item: SyllabusLogItem) => {
    const nextStatus = item.completion_status === "COMPLETED" ? "IN_PROGRESS" : "COMPLETED";
    try {
      setTogglingLogId(item.id);
      const res = await fetch(`/api/v1/teacher/syllabus/logs/${item.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ completion_status: nextStatus }),
      });

      if (res.ok) {
        setSyllabusLogs((prev) =>
          prev.map((log) => (log.id === item.id ? { ...log, completion_status: nextStatus } : log))
        );
        // Refresh telemetry
        await fetchSyllabus();
      } else {
        const err = await res.json().catch(() => ({}));
        showBanner("error", err.detail || "Failed to toggle topic status.");
      }
    } catch (err) {
      showBanner("error", "Network error toggling status.");
    } finally {
      setTogglingLogId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200 pb-5">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 flex items-center gap-2">
            <BookOpen className="h-7 w-7 text-indigo-600" />
            Curriculum & Homework Command Center
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Broadcast daily homework assignments and track syllabus progress across your assigned sections.
          </p>
        </div>

        {/* Tab Switcher */}
        <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-lg border border-slate-200 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => setActiveTab("homework")}
            className={`flex items-center gap-2 px-3 py-1.5 text-xs font-semibold rounded-md transition-colors ${
              activeTab === "homework"
                ? "bg-white text-indigo-700 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Calendar className="h-4 w-4" />
            Homework Broadcast
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("syllabus")}
            className={`flex items-center gap-2 px-3 py-1.5 text-xs font-semibold rounded-md transition-colors ${
              activeTab === "syllabus"
                ? "bg-white text-indigo-700 shadow-sm"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <TrendingUp className="h-4 w-4" />
            Syllabus Tracker & Diary
          </button>
        </div>
      </div>

      {/* Global Toast / Banner */}
      {bannerMsg && (
        <div
          className={`flex items-center justify-between p-3.5 rounded-lg text-sm font-medium ${
            bannerMsg.type === "success"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "bg-rose-50 text-rose-800 border border-rose-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {bannerMsg.type === "success" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            ) : (
              <AlertCircle className="h-4 w-4 text-rose-600" />
            )}
            <span>{bannerMsg.text}</span>
          </div>
        </div>
      )}

      {/* Subject-Section Scope Selector Bar */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-lg">
            <Layers className="h-5 w-5" />
          </div>
          <div>
            <div className="text-xs font-bold text-slate-500 uppercase tracking-wider">
              Teaching Scope Selector
            </div>
            {loadingContext ? (
              <div className="flex items-center gap-2 text-sm text-slate-500 mt-1">
                <Loader2 className="h-4 w-4 animate-spin text-indigo-600" /> Loading assignments...
              </div>
            ) : allocations.length === 0 ? (
              <div className="text-sm font-medium text-amber-600 mt-0.5">
                No active subject teacher allocations found.
              </div>
            ) : (
              <select
                value={selectedAllocationKey}
                onChange={(e) => setSelectedAllocationKey(e.target.value)}
                className="mt-1 block w-full rounded-md border-slate-300 shadow-sm focus:border-indigo-500 focus:ring-indigo-500 text-sm font-medium text-slate-800 py-1.5"
              >
                {allocations.map((a) => (
                  <option key={`${a.section_id}::${a.subject_id}`} value={`${a.section_id}::${a.subject_id}`}>
                    {a.display_label}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {activeAllocation && (
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-indigo-100 text-indigo-800">
              {activeAllocation.class_name} - {activeAllocation.section_name}
            </span>
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800">
              {activeAllocation.subject_name}
            </span>
            <button
              onClick={() => (activeTab === "homework" ? fetchHomework() : fetchSyllabus())}
              title="Refresh Data"
              className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600 transition"
            >
              <RotateCw className="h-4 w-4" />
            </button>
          </div>
        )}
      </div>

      {/* ========================================================================= */}
      {/* TAB 1: Digital Homework Broadcast & Feed                                 */}
      {/* ========================================================================= */}
      {activeTab === "homework" && (
        <div className="space-y-6">
          {/* Post New Homework Modal Trigger & Counter */}
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-lg font-bold text-slate-900">Digital Homework Board</h2>
              <p className="text-xs text-slate-500">
                {homeworkList.length} assignments posted for {activeAllocation?.subject_name || "selected subject"}
              </p>
            </div>
            <button
              type="button"
              onClick={() => openHomeworkForm(null)}
              disabled={!activeAllocation}
              className="inline-flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg shadow-sm hover:bg-indigo-700 disabled:opacity-50 transition"
            >
              <Plus className="h-4 w-4" />
              Post New Homework
            </button>
          </div>

          {/* Homework Post Modal */}
          {isPostModalOpen && (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm p-4">
              <div className="bg-white rounded-xl shadow-xl border border-slate-200 w-full max-w-lg p-6 space-y-4">
                <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                  <div className="flex items-center gap-2">
                    <FileText className="h-5 w-5 text-indigo-600" />
                    <h3 className="font-bold text-slate-900">
                      {editingHomework ? "Edit Homework" : "Broadcast Homework Assignment"}
                    </h3>
                  </div>
                  <button
                    onClick={() => setIsPostModalOpen(false)}
                    className="text-slate-400 hover:text-slate-600 text-sm font-semibold"
                  >
                    ✕
                  </button>
                </div>

                <form onSubmit={handlePostHomework} className="space-y-4">
                  <div>
                    <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                      Assignment Title *
                    </label>
                    <input
                      type="text"
                      required
                      placeholder="e.g. Chapter 4 Trigonometry Exercises 1 to 15"
                      value={hwTitle}
                      onChange={(e) => setHwTitle(e.target.value)}
                      className="block w-full rounded-md border-slate-300 text-sm shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                      Detailed Instructions / Questions
                    </label>
                    <textarea
                      rows={3}
                      placeholder="Enter detailed problem set, page numbers, or submission guidelines..."
                      value={hwDesc}
                      onChange={(e) => setHwDesc(e.target.value)}
                      className="block w-full rounded-md border-slate-300 text-sm shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                    />
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                        Assigned Date *
                      </label>
                      <input
                        type="date"
                        required
                        disabled={editingHomework !== null}
                        value={hwAssignedDate}
                        onChange={(e) => setHwAssignedDate(e.target.value)}
                        className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                        Submission Due Date *
                      </label>
                      <input
                        type="date"
                        required
                        min={hwAssignedDate}
                        value={hwDueDate}
                        onChange={(e) => setHwDueDate(e.target.value)}
                        className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                      />
                    </div>

                    <div>
                      <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                        Max Marks
                      </label>
                      <input
                        type="number"
                        min="1"
                        max="500"
                        value={hwMaxScore}
                        onChange={(e) => setHwMaxScore(e.target.value)}
                        className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                      />
                    </div>
                  </div>

                  <div className="flex items-center justify-end gap-3 pt-4 border-t border-slate-100">
                    <button
                      type="button"
                      onClick={() => setIsPostModalOpen(false)}
                      className="px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 rounded-lg transition"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={postingHomework}
                      className="inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg shadow hover:bg-indigo-700 disabled:opacity-50 transition"
                    >
                      {postingHomework ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
                      {editingHomework ? "Save Changes" : "Publish Homework"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* Homework Feed Cards */}
          {loadingHomework ? (
            <div className="flex flex-col items-center justify-center py-12 bg-white rounded-xl border border-slate-200">
              <Loader2 className="h-8 w-8 animate-spin text-indigo-600 mb-2" />
              <div className="text-sm font-medium text-slate-500">Fetching homework items...</div>
            </div>
          ) : homeworkList.length === 0 ? (
            <div className="text-center py-12 bg-white rounded-xl border border-dashed border-slate-300 p-6 space-y-3">
              <div className="mx-auto w-12 h-12 rounded-full bg-indigo-50 flex items-center justify-center text-indigo-600">
                <FileText className="h-6 w-6" />
              </div>
              <h3 className="text-sm font-bold text-slate-800">No Homework Posted Yet</h3>
              <p className="text-xs text-slate-500 max-w-sm mx-auto">
                No active or past homework has been posted for {activeAllocation?.display_label || "this section"}.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {homeworkList.map((hw) => (
                <div
                  key={hw.id}
                  className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm hover:shadow-md transition flex flex-col justify-between space-y-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-100">
                          {hw.class_name} - {hw.section_name}
                        </span>
                        <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-slate-100 text-slate-700">
                          {hw.subject_name}
                        </span>
                        {hw.is_past_due ? (
                          <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 flex items-center gap-1">
                            <Clock className="h-3 w-3" /> Past Due
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                            <Check className="h-3 w-3" /> Active
                          </span>
                        )}
                      </div>

                      <div className="flex">
                        <button
                          onClick={() => openHomeworkForm(hw)}
                          title="Edit Homework"
                          className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition"
                        >
                          <Pencil className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => handleDeleteHomework(hw.id)}
                          disabled={deletingId === hw.id}
                          title="Delete Homework"
                          className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition"
                        >
                          {deletingId === hw.id ? (
                            <Loader2 className="h-4 w-4 animate-spin text-rose-600" />
                          ) : (
                            <Trash2 className="h-4 w-4" />
                          )}
                        </button>
                      </div>
                    </div>

                    <h3 className="font-bold text-slate-900 text-base leading-snug">{hw.title}</h3>
                    {hw.description && (
                      <p className="text-xs text-slate-600 line-clamp-3 whitespace-pre-wrap">{hw.description}</p>
                    )}
                  </div>

                  <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
                    <div className="flex items-center gap-4">
                      <span>
                        <strong className="text-slate-700">Assigned:</strong> {hw.assigned_date}
                      </span>
                      <span>
                        <strong className="text-slate-700">Due:</strong> {hw.due_date}
                      </span>
                    </div>
                    <span className="font-semibold text-slate-700 bg-slate-100 px-2 py-0.5 rounded">
                      {hw.max_score} pts
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ========================================================================= */}
      {/* TAB 2: Syllabus Progress Tracker & Daily Lesson Diary                    */}
      {/* ========================================================================= */}
      {activeTab === "syllabus" && (
        <div className="space-y-6">
          {/* Syllabus Telemetry Card */}
          <div className="bg-gradient-to-r from-indigo-900 to-indigo-800 text-white rounded-xl p-6 shadow-md">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
              <div>
                <span className="inline-block px-2.5 py-0.5 bg-indigo-700/60 rounded text-xs font-semibold uppercase tracking-wider mb-2">
                  Academic Session 2026-2027
                </span>
                <h2 className="text-xl font-bold tracking-tight">
                  Curriculum Progress: {activeAllocation?.subject_name || "Subject"}
                </h2>
                <p className="text-xs text-indigo-200 mt-0.5">
                  Section: {activeAllocation?.class_name} - {activeAllocation?.section_name}
                </p>
              </div>

              {telemetry && (
                <div className="flex items-center gap-6 self-start md:self-auto bg-indigo-950/40 p-3 rounded-lg border border-indigo-700/50">
                  <div className="text-center">
                    <div className="text-2xl font-black text-white">{telemetry.completion_percentage}%</div>
                    <div className="text-[11px] font-medium text-indigo-200">Syllabus Covered</div>
                  </div>
                  <div className="h-8 w-px bg-indigo-700/60" />
                  <div className="text-center">
                    <div className="text-xl font-bold text-emerald-300">{telemetry.completed_topics_count}</div>
                    <div className="text-[11px] font-medium text-indigo-200">Completed</div>
                  </div>
                  <div className="h-8 w-px bg-indigo-700/60" />
                  <div className="text-center">
                    <div className="text-xl font-bold text-amber-300">{telemetry.in_progress_count}</div>
                    <div className="text-[11px] font-medium text-indigo-200">In Progress</div>
                  </div>
                </div>
              )}
            </div>

            {/* Progress Bar */}
            {telemetry && (
              <div className="mt-5 space-y-1.5">
                <div className="flex justify-between text-xs text-indigo-200 font-medium">
                  <span>Progress Overview</span>
                  <span>
                    {telemetry.completed_topics_count} of {telemetry.total_topics_logged} topics completed
                  </span>
                </div>
                <div className="w-full bg-indigo-950/60 rounded-full h-3 overflow-hidden border border-indigo-700/40">
                  <div
                    className="bg-emerald-400 h-full rounded-full transition-all duration-500"
                    style={{ width: `${Math.min(100, telemetry.completion_percentage)}%` }}
                  />
                </div>
              </div>
            )}
          </div>

          {/* Quick Log Form Card */}
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
            <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
              <Bookmark className="h-5 w-5 text-indigo-600" />
              <h3 className="font-bold text-slate-900 text-sm">Log Daily Lesson / Topic Covered</h3>
            </div>

            <form onSubmit={handleLogSyllabus} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                <div className="sm:col-span-1">
                  <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                    Unit / Chapter # *
                  </label>
                  <input
                    type="number"
                    min="1"
                    required
                    value={logUnitNo}
                    onChange={(e) => setLogUnitNo(e.target.value)}
                    className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                  />
                </div>

                <div className="sm:col-span-3">
                  <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                    Unit / Chapter Title *
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Unit 3: Linear Equations in Two Variables"
                    value={logUnitTitle}
                    onChange={(e) => setLogUnitTitle(e.target.value)}
                    className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                  Topic Covered in Class *
                </label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Graphical Method of Solution of a Pair of Linear Equations (Ex 3.1 & 3.2)"
                  value={logTopic}
                  onChange={(e) => setLogTopic(e.target.value)}
                  className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                    Date Taught *
                  </label>
                  <input
                    type="date"
                    required
                    value={logTaughtDate}
                    onChange={(e) => setLogTaughtDate(e.target.value)}
                    className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                    Status *
                  </label>
                  <select
                    value={logStatus}
                    onChange={(e) => setLogStatus(e.target.value as any)}
                    className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                  >
                    <option value="IN_PROGRESS">In Progress</option>
                    <option value="COMPLETED">Completed</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1">
                    Lesson Notes / Remarks
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. Completed till theorem 3.2"
                    value={logNotes}
                    onChange={(e) => setLogNotes(e.target.value)}
                    className="block w-full rounded-md border-slate-300 text-xs shadow-sm focus:border-indigo-500 focus:ring-indigo-500"
                  />
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  type="submit"
                  disabled={loggingTopic}
                  className="inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold text-white bg-indigo-600 rounded-lg shadow hover:bg-indigo-700 disabled:opacity-50 transition"
                >
                  {loggingTopic ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                  Save Lesson Log
                </button>
              </div>
            </form>
          </div>

          {/* Chronological Lesson Diary Table */}
          <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
            <div className="p-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
              <div className="font-bold text-sm text-slate-800">Chronological Lesson Diary</div>
              <div className="text-xs text-slate-500 font-medium">
                {syllabusLogs.length} topics logged for this subject
              </div>
            </div>

            {loadingSyllabus ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-6 w-6 animate-spin text-indigo-600 mr-2" />
                <span className="text-xs text-slate-500">Loading syllabus logs...</span>
              </div>
            ) : syllabusLogs.length === 0 ? (
              <div className="text-center py-12 p-6 space-y-2">
                <div className="text-xs text-slate-500">
                  No syllabus topics logged yet. Use the form above to log your first lesson.
                </div>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-100/70 text-slate-600 font-bold uppercase tracking-wider text-[11px]">
                      <th className="py-3 px-4">Unit #</th>
                      <th className="py-3 px-4">Chapter Title</th>
                      <th className="py-3 px-4">Topic Covered</th>
                      <th className="py-3 px-4">Date Taught</th>
                      <th className="py-3 px-4">Status</th>
                      <th className="py-3 px-4">Remarks</th>
                      <th className="py-3 px-4 text-right">Quick Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {syllabusLogs.map((log) => {
                      const isComplete = log.completion_status === "COMPLETED";
                      return (
                        <tr key={log.id} className="hover:bg-slate-50 transition">
                          <td className="py-3 px-4 font-bold text-indigo-900">Unit {log.unit_number}</td>
                          <td className="py-3 px-4 font-semibold text-slate-900">{log.unit_title}</td>
                          <td className="py-3 px-4 text-slate-700">{log.topic_covered}</td>
                          <td className="py-3 px-4 text-slate-500 whitespace-nowrap">{log.taught_date || "—"}</td>
                          <td className="py-3 px-4 whitespace-nowrap">
                            {isComplete ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
                                <Check className="h-3 w-3" /> Completed
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold bg-amber-50 text-amber-700 border border-amber-200">
                                <Clock className="h-3 w-3" /> In Progress
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-slate-500 italic">{log.remarks || "—"}</td>
                          <td className="py-3 px-4 text-right whitespace-nowrap">
                            <button
                              onClick={() => handleToggleLogStatus(log)}
                              disabled={togglingLogId === log.id}
                              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded text-[11px] font-semibold transition ${
                                isComplete
                                  ? "bg-slate-100 text-slate-700 hover:bg-slate-200"
                                  : "bg-emerald-600 text-white hover:bg-emerald-700"
                              }`}
                            >
                              {togglingLogId === log.id ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : isComplete ? (
                                "Mark In Progress"
                              ) : (
                                "Mark Complete ✓"
                              )}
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
        </div>
      )}
    </div>
  );
}
