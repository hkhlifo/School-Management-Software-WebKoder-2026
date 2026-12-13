"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  MessageSquare,
  Calendar,
  Send,
  User,
  CheckCircle2,
  AlertTriangle,
  Clock,
  X,
  Plus,
  Loader2,
  RefreshCw,
  AlertCircle,
  ShieldCheck,
  Check,
} from "lucide-react";

interface AllocatedTeacher {
  teacher_id: string;
  teacher_name: string;
  role_description: string;
  subject_id?: string | null;
  subject_name?: string | null;
}

interface InquiryItem {
  id: string;
  student_id: string;
  teacher_id: string;
  teacher_name: string;
  subject_id?: string | null;
  subject_name?: string | null;
  category: "ACADEMIC_PROGRESS" | "ATTENDANCE_HEALTH" | "PTM_REQUEST" | "GENERAL_QUERY" | string;
  title: string;
  message: string;
  status: "OPEN" | "CLOSED" | string;
  teacher_reply?: string | null;
  replied_at?: string | null;
  created_at: string;
  updated_at?: string | null;
}

interface HomeroomRemark {
  id: string;
  term_name: string;
  teacher_name?: string | null;
  remarks: string;
  conduct_grade?: string | null;
  parent_acknowledged: boolean;
  parent_acknowledged_at?: string | null;
  created_at: string;
}

export default function ParentCommunicationsPage() {
  const [inquiries, setInquiries] = useState<InquiryItem[]>([]);
  const [allocatedTeachers, setAllocatedTeachers] = useState<AllocatedTeacher[]>([]);
  const [remarks, setRemarks] = useState<HomeroomRemark[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<"INQUIRIES" | "REMARKS">("INQUIRIES");

  // New Inquiry Modal State
  const [showNewModal, setShowNewModal] = useState(false);
  const [formTeacherId, setFormTeacherId] = useState("");
  const [formCategory, setFormCategory] = useState("ACADEMIC_PROGRESS");
  const [formTitle, setFormTitle] = useState("");
  const [formMessage, setFormMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  // Acknowledgment loading
  const [acknowledgingId, setAcknowledgingId] = useState<string | null>(null);

  const fetchCommunicationsData = useCallback(async () => {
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

      // 1. Fetch Communications & Allocated Teachers
      const commsRes = await fetch(
        `/api/v1/parent/communications?student_id=${encodeURIComponent(studentId)}`
      );
      if (commsRes.ok) {
        const commsJson = await commsRes.json();
        setInquiries(commsJson.inquiries || []);
        setAllocatedTeachers(commsJson.allocated_teachers || []);
        if (commsJson.allocated_teachers && commsJson.allocated_teachers.length > 0 && !formTeacherId) {
          setFormTeacherId(commsJson.allocated_teachers[0].teacher_id);
        }
      }

      // 2. Fetch Homeroom Remarks
      const remRes = await fetch(`/api/v1/parent/remarks?student_id=${encodeURIComponent(studentId)}`);
      if (remRes.ok) {
        const remJson = await remRes.json();
        setRemarks(remJson.remarks || remJson.data || []);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load communications.");
    } finally {
      setLoading(false);
    }
  }, [formTeacherId]);

  useEffect(() => {
    fetchCommunicationsData();
  }, [fetchCommunicationsData]);

  const handleCreateInquiry = async (e: React.FormEvent) => {
    e.preventDefault();
    setModalError(null);

    const studentId =
      typeof window !== "undefined"
        ? localStorage.getItem("educore_parent_active_ward_id")
        : null;

    if (!studentId) {
      setModalError("Student profile not found.");
      return;
    }

    if (!formTeacherId) {
      setModalError("Please select an allocated teacher.");
      return;
    }

    if (!formTitle.trim() || !formMessage.trim()) {
      setModalError("Title and message cannot be empty.");
      return;
    }

    const selectedTeacher = allocatedTeachers.find((t) => t.teacher_id === formTeacherId);

    try {
      setSubmitting(true);
      const res = await fetch("/api/v1/parent/communications", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          student_id: studentId,
          teacher_id: formTeacherId,
          subject_id: selectedTeacher?.subject_id || null,
          category: formCategory,
          title: formTitle.trim(),
          message: formMessage.trim(),
        }),
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Failed to post inquiry (HTTP ${res.status})`);
      }

      // Success: reset form and refetch
      setFormTitle("");
      setFormMessage("");
      setShowNewModal(false);
      await fetchCommunicationsData();
    } catch (err: unknown) {
      setModalError(err instanceof Error ? err.message : "Failed to submit inquiry.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCloseThread = async (inquiryId: string) => {
    if (!confirm("Are you sure you want to mark this inquiry thread as CLOSED?")) return;
    try {
      const res = await fetch(`/api/v1/parent/communications/${encodeURIComponent(inquiryId)}/close`, {
        method: "PATCH",
      });
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        alert(errJson.detail || "Failed to close inquiry thread.");
        return;
      }
      await fetchCommunicationsData();
    } catch (err) {
      console.error(err);
    }
  };

  const handleAcknowledgeRemark = async (remarkId: string) => {
    try {
      setAcknowledgingId(remarkId);
      const res = await fetch(
        `/api/v1/parent/remarks/${encodeURIComponent(remarkId)}/acknowledge`,
        { method: "POST" }
      );
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        alert(errJson.detail || "Failed to acknowledge homeroom remark.");
        return;
      }
      await fetchCommunicationsData();
    } catch (err) {
      console.error(err);
    } finally {
      setAcknowledgingId(null);
    }
  };

  const openInquiriesCount = inquiries.filter((i) => i.status === "OPEN").length;
  const pendingRemarksCount = remarks.filter((r) => !r.parent_acknowledged).length;

  return (
    <div className="space-y-6 max-w-5xl mx-auto pb-12">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-emerald-50 text-emerald-600 flex items-center justify-center border border-emerald-100 shadow-sm">
            <MessageSquare className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-900">Parent–Teacher Communications</h1>
            <p className="text-xs text-slate-500 font-medium">
              Direct structured inquiries, PTM slot requests, and official homeroom appraisals
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowNewModal(true)}
            className="flex items-center gap-1.5 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-2xl text-xs font-bold transition shadow-sm"
          >
            <Plus className="w-4 h-4" />
            <span>New Inquiry / PTM</span>
          </button>
        </div>
      </div>

      {/* Navigation Tabs */}
      <div className="flex items-center gap-2 border-b border-slate-200 pb-2">
        <button
          onClick={() => setActiveTab("INQUIRIES")}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition ${
            activeTab === "INQUIRIES"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "text-slate-500 hover:text-slate-900"
          }`}
        >
          <MessageSquare className="w-4 h-4" />
          <span>Inquiries & PTM Requests</span>
          <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-emerald-100 text-emerald-800 font-black">
            {openInquiriesCount} Open
          </span>
        </button>

        <button
          onClick={() => setActiveTab("REMARKS")}
          className={`flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-bold transition ${
            activeTab === "REMARKS"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "text-slate-500 hover:text-slate-900"
          }`}
        >
          <ShieldCheck className="w-4 h-4" />
          <span>Homeroom Remarks & Appraisals</span>
          {pendingRemarksCount > 0 && (
            <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-amber-100 text-amber-800 font-black">
              {pendingRemarksCount} Action Needed
            </span>
          )}
        </button>
      </div>

      {/* TAB 1: INQUIRIES & PTM THREADS */}
      {activeTab === "INQUIRIES" && (
        <div className="space-y-4">
          {/* Rate Limit Info Pill */}
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-2xl flex items-center justify-between text-xs text-slate-600">
            <span>
              Active Threads: <strong className="text-slate-900">{openInquiriesCount}</strong> / 5 maximum
              open inquiries per ward
            </span>
            <span className="text-[11px] text-slate-400">
              Only allocated Homeroom & Subject Teachers are eligible
            </span>
          </div>

          {loading ? (
            <div className="py-16 text-center space-y-2">
              <Loader2 className="w-6 h-6 text-emerald-600 animate-spin mx-auto" />
              <p className="text-xs text-slate-400">Loading communication threads...</p>
            </div>
          ) : inquiries.length === 0 ? (
            <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center space-y-3">
              <MessageSquare className="w-10 h-10 text-slate-300 mx-auto mb-1" />
              <h3 className="text-sm font-bold text-slate-700">No Inquiries Submitted Yet</h3>
              <p className="text-xs text-slate-400 max-w-sm mx-auto">
                Have an academic query or want to request a Parent-Teacher Meeting? Click "New Inquiry / PTM"
                above to connect directly with an allocated faculty member.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {inquiries.map((inq) => (
                <div
                  key={inq.id}
                  className="bg-white rounded-3xl border border-slate-200 shadow-xs p-6 space-y-4 transition hover:border-slate-300"
                >
                  {/* Top Bar */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-100 pb-3">
                    <div className="flex items-center gap-2">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider ${
                          inq.status === "OPEN"
                            ? "bg-emerald-100 text-emerald-800 border border-emerald-200"
                            : "bg-slate-100 text-slate-600 border border-slate-200"
                        }`}
                      >
                        {inq.status}
                      </span>
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
                        {inq.category.replace("_", " ")}
                      </span>
                      {inq.subject_name && (
                        <span className="text-[11px] font-semibold text-slate-500">
                          • {inq.subject_name}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-3 text-xs text-slate-400">
                      <span>{new Date(inq.created_at).toLocaleDateString()}</span>
                      {inq.status === "OPEN" && (
                        <button
                          onClick={() => handleCloseThread(inq.id)}
                          className="px-2.5 py-1 text-[11px] font-bold text-slate-500 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition"
                        >
                          Close Thread
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Body Content */}
                  <div className="space-y-1.5">
                    <h3 className="text-sm font-bold text-slate-900">{inq.title}</h3>
                    <p className="text-xs text-slate-700 whitespace-pre-wrap leading-relaxed">
                      {inq.message}
                    </p>
                    <p className="text-[11px] text-slate-400 font-medium pt-1">
                      Target Faculty: <span className="text-slate-600 font-semibold">{inq.teacher_name}</span>
                    </p>
                  </div>

                  {/* Faculty Reply */}
                  {inq.teacher_reply ? (
                    <div className="p-4 bg-emerald-50/70 border border-emerald-100 rounded-2xl space-y-1">
                      <div className="flex items-center justify-between text-[11px] font-bold text-emerald-900">
                        <span>Teacher Response ({inq.teacher_name})</span>
                        {inq.replied_at && (
                          <span className="text-emerald-700 font-normal">
                            {new Date(inq.replied_at).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-emerald-950 whitespace-pre-wrap leading-relaxed">
                        {inq.teacher_reply}
                      </p>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2 text-xs text-slate-400 italic pt-1">
                      <Clock className="w-3.5 h-3.5" />
                      <span>Awaiting teacher review and response...</span>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: HOMEROOM CONDUCT & REMARKS APPRAISAL */}
      {activeTab === "REMARKS" && (
        <div className="space-y-4">
          {remarks.length === 0 ? (
            <div className="bg-white rounded-3xl border border-slate-200 p-12 text-center space-y-2">
              <ShieldCheck className="w-10 h-10 text-slate-300 mx-auto mb-1" />
              <h3 className="text-sm font-bold text-slate-700">No Homeroom Remarks On File</h3>
              <p className="text-xs text-slate-400 max-w-sm mx-auto">
                Official end-of-term conduct notes and academic appraisals entered by the Class Teacher
                will appear here.
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {remarks.map((rem) => (
                <div
                  key={rem.id}
                  className="bg-white rounded-3xl border border-slate-200 shadow-xs p-6 space-y-3"
                >
                  <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-slate-900">{rem.term_name}</span>
                      {rem.conduct_grade && (
                        <span className="px-2 py-0.5 rounded-md text-[10px] font-black bg-slate-100 text-slate-800 border border-slate-200">
                          Conduct: {rem.conduct_grade}
                        </span>
                      )}
                    </div>
                    <span className="text-xs text-slate-400">
                      {new Date(rem.created_at).toLocaleDateString()}
                    </span>
                  </div>

                  <p className="text-xs text-slate-800 font-medium italic leading-relaxed">
                    "{rem.remarks}"
                  </p>

                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
                    <span className="text-[11px] text-slate-400">
                      Faculty: <strong className="text-slate-600">{rem.teacher_name || "Homeroom Teacher"}</strong>
                    </span>

                    {rem.parent_acknowledged ? (
                      <span className="flex items-center gap-1.5 text-xs font-bold text-emerald-700 bg-emerald-50 px-3 py-1 rounded-xl border border-emerald-200">
                        <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                        <span>Acknowledged</span>
                      </span>
                    ) : (
                      <button
                        onClick={() => handleAcknowledgeRemark(rem.id)}
                        disabled={acknowledgingId === rem.id}
                        className="flex items-center gap-1.5 px-4 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition shadow-xs disabled:opacity-50"
                      >
                        {acknowledgingId === rem.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Check className="w-3.5 h-3.5" />
                        )}
                        <span>Acknowledge Receipt</span>
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* NEW INQUIRY / PTM MODAL */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="bg-white rounded-3xl max-w-lg w-full shadow-2xl border border-slate-200 p-6 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">New Teacher Inquiry / PTM Slot</h3>
                <p className="text-xs text-slate-400">Structured communication with allocated teachers</p>
              </div>
              <button
                onClick={() => setShowNewModal(false)}
                className="p-1 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {modalError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl flex items-start gap-2 text-xs text-rose-700">
                <AlertCircle className="w-4 h-4 text-rose-500 shrink-0 mt-0.5" />
                <span>{modalError}</span>
              </div>
            )}

            <form onSubmit={handleCreateInquiry} className="space-y-3 text-xs">
              {/* Category */}
              <div>
                <label className="block font-bold text-slate-700 mb-1">Inquiry Category</label>
                <select
                  value={formCategory}
                  onChange={(e) => setFormCategory(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl font-medium text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                >
                  <option value="ACADEMIC_PROGRESS">Academic Progress / Subject Guidance</option>
                  <option value="PTM_REQUEST">Parent–Teacher Meeting (PTM) Request</option>
                  <option value="ATTENDANCE_HEALTH">Attendance & Health Inquiry</option>
                  <option value="GENERAL_QUERY">General School Inquiry</option>
                </select>
              </div>

              {/* Target Allocated Teacher */}
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Target Faculty (Allocated Only)
                </label>
                {allocatedTeachers.length === 0 ? (
                  <p className="text-xs text-amber-600">No allocated teachers found for ward's section.</p>
                ) : (
                  <select
                    value={formTeacherId}
                    onChange={(e) => setFormTeacherId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl font-medium text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  >
                    {allocatedTeachers.map((t) => (
                      <option key={`${t.teacher_id}-${t.subject_id || "none"}`} value={t.teacher_id}>
                        {t.teacher_name} ({t.role_description})
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Subject (Auto-filled) */}
              <div>
                <label className="block font-bold text-slate-700 mb-1">Title</label>
                <input
                  type="text"
                  placeholder="e.g., Query regarding Term 1 Math syllabus..."
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl font-medium text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  maxLength={150}
                  required
                />
              </div>

              {/* Message */}
              <div>
                <label className="block font-bold text-slate-700 mb-1">Message / Questions</label>
                <textarea
                  placeholder="Please describe your query or preferred PTM time slots in detail..."
                  value={formMessage}
                  onChange={(e) => setFormMessage(e.target.value)}
                  rows={4}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl font-medium text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  maxLength={1000}
                  required
                />
              </div>

              <div className="pt-2 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowNewModal(false)}
                  className="px-4 py-2 text-slate-500 hover:text-slate-700 font-bold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting || allocatedTeachers.length === 0}
                  className="flex items-center gap-1.5 px-5 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl font-bold transition disabled:opacity-50"
                >
                  {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                  <span>Submit Thread</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
