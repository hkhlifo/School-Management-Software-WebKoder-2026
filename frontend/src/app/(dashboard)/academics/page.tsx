"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { parseApiResponse } from "@/lib/api";
import {
  Calendar,
  Layers,
  Grid,
  Plus,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Check,
  Clock,
  Archive,
  RefreshCw,
  AlertTriangle,
  ChevronRight,
  Info,
  CalendarDays,
  Lock,
  RotateCcw,
  Eye,
  Sliders,
  Sparkles,
  Trash2,
} from "lucide-react";

export type AcademicLifecycleStatus = "PLANNED" | "ACTIVE" | "CLOSED" | "ARCHIVED";

export interface AcademicTerm {
  id: string;
  school_id: string;
  academic_year_id: string;
  name: string;
  code: string;
  start_date: string;
  end_date: string;
  status: AcademicLifecycleStatus;
  working_days: string[];
  periods_per_day: number;
  description?: string;
  version: number;
}

export interface AcademicYear {
  id: string;
  school_id: string;
  name: string;
  code: string;
  start_date: string;
  end_date: string;
  status: AcademicLifecycleStatus;
  description?: string;
  activated_at?: string;
  closed_at?: string;
  close_reason?: string;
  version: number;
  is_current: boolean;
  is_active: boolean;
}

export interface ImpactPreview {
  year_id: string;
  name: string;
  status: string;
  dependencies: {
    terms: number;
    enrollments: number;
    attendance_records: number;
    exams: number;
    fee_structures: number;
    timetables: number;
  };
}

const parseResponse = parseApiResponse;

export default function AcademicsPage() {
  const [activeTab, setActiveTab] = useState<"years" | "terms" | "classes">("years");

  // State
  const [years, setYears] = useState<AcademicYear[]>([]);
  const [selectedYearId, setSelectedYearId] = useState<string>("");
  const [terms, setTerms] = useState<AcademicTerm[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Modals
  const [isYearModalOpen, setIsYearModalOpen] = useState(false);
  const [yearForm, setYearForm] = useState({
    name: "",
    code: "",
    start_date: "",
    end_date: "",
    description: "",
    activate_immediately: false,
    override_overlap: false,
    overlap_reason: "",
  });

  const [isActivateModalOpen, setIsActivateModalOpen] = useState(false);
  const [activatingYear, setActivatingYear] = useState<AcademicYear | null>(null);
  const [activateReason, setActivateReason] = useState("");

  const [isCloseModalOpen, setIsCloseModalOpen] = useState(false);
  const [closingYear, setClosingYear] = useState<AcademicYear | null>(null);
  const [closeReason, setCloseReason] = useState("");
  const [confirmCloseTerms, setConfirmCloseTerms] = useState(true);

  const [isReopenModalOpen, setIsReopenModalOpen] = useState(false);
  const [reopeningYear, setReopeningYear] = useState<AcademicYear | null>(null);
  const [reopenReason, setReopenReason] = useState("");

  const [isImpactModalOpen, setIsImpactModalOpen] = useState(false);
  const [impactData, setImpactData] = useState<ImpactPreview | null>(null);
  const [loadingImpact, setLoadingImpact] = useState(false);

  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);
  const [deletingYear, setDeletingYear] = useState<AcademicYear | null>(null);

  // Term Modal
  const [isTermModalOpen, setIsTermModalOpen] = useState(false);
  const [termForm, setTermForm] = useState({
    name: "",
    code: "",
    start_date: "",
    end_date: "",
    working_days: ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"],
    periods_per_day: 7,
    description: "",
  });

  const fetchYears = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/admin/academic-years?include_archived=true");
      const json = await parseResponse(res);
      if (!res.ok) throw new Error(json.detail || json.error?.message || "Failed to load academic years.");
      const list: AcademicYear[] = json.data || [];
      setYears(list);

      // Select active year by default, or first year
      if (list.length > 0) {
        const active = list.find((y) => y.status === "ACTIVE") || list[0];
        setSelectedYearId((prev) => (prev ? prev : active.id));
      }
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchTerms = useCallback(async (yearId: string) => {
    if (!yearId) return;
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${yearId}/terms?include_archived=true`);
      if (!res.ok) return;
      const json = await parseResponse(res);
      setTerms(json.data || []);
    } catch {
      // Handled silently
    }
  }, []);

  useEffect(() => {
    fetchYears();
  }, [fetchYears]);

  useEffect(() => {
    if (selectedYearId) {
      fetchTerms(selectedYearId);
    }
  }, [selectedYearId, fetchTerms]);

  // Year Handlers
  const handleCreateYear = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/admin/academic-years", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(yearForm),
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create academic year.");

      setSuccess("Academic year created successfully.");
      setIsYearModalOpen(false);
      setYearForm({
        name: "",
        code: "",
        start_date: "",
        end_date: "",
        description: "",
        activate_immediately: false,
        override_overlap: false,
        overlap_reason: "",
      });
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleActivateConfirm = async () => {
    if (!activatingYear) return;
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${activatingYear.id}/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reason: activateReason.trim() || undefined,
          confirm_close_previous_year: true,
        }),
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to activate academic year.");

      setSuccess(`Academic year '${activatingYear.name}' is now ACTIVE.`);
      setIsActivateModalOpen(false);
      setActivatingYear(null);
      setActivateReason("");
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCloseConfirm = async () => {
    if (!closingYear) return;
    if (!closeReason.trim()) {
      setError("Please provide a reason for closing the academic year.");
      return;
    }
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${closingYear.id}/close`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          reason: closeReason.trim(),
          confirm_close_active_terms: confirmCloseTerms,
        }),
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to close academic year.");

      setSuccess(`Academic year '${closingYear.name}' has been CLOSED.`);
      setIsCloseModalOpen(false);
      setClosingYear(null);
      setCloseReason("");
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleReopenConfirm = async () => {
    if (!reopeningYear) return;
    if (!reopenReason.trim()) {
      setError("Please provide a reason for reopening the academic year.");
      return;
    }
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${reopeningYear.id}/reopen`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reopenReason.trim() }),
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to reopen academic year.");

      setSuccess(`Academic year '${reopeningYear.name}' has been REOPENED.`);
      setIsReopenModalOpen(false);
      setReopeningYear(null);
      setReopenReason("");
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleArchiveYear = async (year: AcademicYear) => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${year.id}/archive`, {
        method: "POST",
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to archive academic year.");

      setSuccess(`Academic year '${year.name}' archived.`);
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleRestoreYear = async (year: AcademicYear) => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${year.id}/restore`, {
        method: "POST",
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to restore academic year.");

      setSuccess(`Academic year '${year.name}' restored to PLANNED.`);
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleViewImpact = async (year: AcademicYear) => {
    setLoadingImpact(true);
    setIsImpactModalOpen(true);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${year.id}/impact-preview`);
      const json = await parseResponse(res);
      if (!res.ok) throw new Error(json.detail || json.error?.message || "Could not load impact details.");
      setImpactData(json.data);
    } catch {
      setImpactData(null);
    } finally {
      setLoadingImpact(false);
    }
  };

  const handleDeleteConfirm = async () => {
    if (!deletingYear) return;
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${deletingYear.id}`, {
        method: "DELETE",
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to delete academic year.");

      setSuccess(`Academic year '${deletingYear.name}' deleted successfully.`);
      setIsDeleteModalOpen(false);
      setDeletingYear(null);
      fetchYears();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Term Handlers
  const handleCreateTerm = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${selectedYearId}/terms`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(termForm),
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create term.");

      setSuccess("Academic term added successfully.");
      setIsTermModalOpen(false);
      setTermForm({
        name: "",
        code: "",
        start_date: "",
        end_date: "",
        working_days: ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"],
        periods_per_day: 7,
        description: "",
      });
      fetchTerms(selectedYearId);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleActivateTerm = async (termId: string) => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${selectedYearId}/terms/${termId}/activate`, {
        method: "POST",
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to activate term.");

      setSuccess("Academic term activated.");
      fetchTerms(selectedYearId);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCloseTerm = async (termId: string) => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/admin/academic-years/${selectedYearId}/terms/${termId}/close`, {
        method: "POST",
      });
      const data = await parseResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to close term.");

      setSuccess("Academic term closed.");
      fetchTerms(selectedYearId);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const selectedYear = years.find((y) => y.id === selectedYearId);
  const activeYear = years.find((y) => y.status === "ACTIVE");
  const plannedCount = years.filter((y) => y.status === "PLANNED").length;
  const closedCount = years.filter((y) => y.status === "CLOSED").length;
  const termsInCurrent = terms.filter((t) => t.status === "ACTIVE").length;

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <CalendarDays className="w-7 h-7 text-indigo-600" />
            Academic Year & Term Management
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Configure authoritative time boundaries, academic terms, and tenant calendar lifecycle.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Link
            href="/academics/classes"
            className="px-3 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors"
          >
            Classes &amp; Structure
          </Link>
          <Link
            href="/academics/grade-scales"
            className="px-3 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors"
          >
            Grade Scales
          </Link>
          <button
            onClick={() => {
              fetchYears();
              if (selectedYearId) fetchTerms(selectedYearId);
            }}
            className="p-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-slate-600 transition-colors shadow-2xs"
            title="Refresh Data"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
          {activeTab === "years" && (
            <button
              onClick={() => setIsYearModalOpen(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 active:bg-indigo-800 text-white text-sm font-semibold rounded-xl shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> New Academic Year
            </button>
          )}
          {activeTab === "terms" && (
            <button
              onClick={() => setIsTermModalOpen(true)}
              disabled={!selectedYear || selectedYear.status === "ARCHIVED"}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 active:bg-indigo-800 disabled:opacity-50 text-white text-sm font-semibold rounded-xl shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> Add Term to {selectedYear?.code || "Year"}
            </button>
          )}
        </div>
      </div>

      {/* KPI Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase tracking-wider mb-2">
            <span>Current Active Year</span>
            <span className="p-1.5 bg-emerald-50 text-emerald-600 rounded-lg">
              <CheckCircle2 className="w-4 h-4" />
            </span>
          </div>
          <div className="text-xl font-bold text-slate-900 tracking-tight">
            {activeYear ? activeYear.name : "Not Configured"}
          </div>
          <div className="text-xs text-slate-400 mt-1 font-mono">
            {activeYear ? `${activeYear.start_date} to ${activeYear.end_date}` : "Requires activation"}
          </div>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase tracking-wider mb-2">
            <span>Planned Sessions</span>
            <span className="p-1.5 bg-indigo-50 text-indigo-600 rounded-lg">
              <Clock className="w-4 h-4" />
            </span>
          </div>
          <div className="text-xl font-bold text-slate-900 tracking-tight">{plannedCount}</div>
          <div className="text-xs text-slate-400 mt-1">Ready for future rollout</div>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase tracking-wider mb-2">
            <span>Closed / Historical</span>
            <span className="p-1.5 bg-amber-50 text-amber-600 rounded-lg">
              <Lock className="w-4 h-4" />
            </span>
          </div>
          <div className="text-xl font-bold text-slate-900 tracking-tight">{closedCount}</div>
          <div className="text-xs text-slate-400 mt-1">Read-only historical audit</div>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase tracking-wider mb-2">
            <span>Active Term in Session</span>
            <span className="p-1.5 bg-blue-50 text-blue-600 rounded-lg">
              <Sliders className="w-4 h-4" />
            </span>
          </div>
          <div className="text-xl font-bold text-slate-900 tracking-tight">
            {termsInCurrent > 0 ? "Operational" : "None Active"}
          </div>
          <div className="text-xs text-slate-400 mt-1">{terms.length} total term(s) configured</div>
        </div>
      </div>

      {/* Notifications */}
      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-2xl flex items-start gap-3 text-sm text-rose-700 shadow-2xs">
          <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" />
          <div className="flex-1">{error}</div>
          <button onClick={() => setError(null)} className="text-rose-400 hover:text-rose-600 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}
      {success && (
        <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-2xl flex items-start gap-3 text-sm text-emerald-800 shadow-2xs">
          <CheckCircle2 className="w-5 h-5 shrink-0 mt-0.5 text-emerald-600" />
          <div className="flex-1">{success}</div>
          <button onClick={() => setSuccess(null)} className="text-emerald-500 hover:text-emerald-700 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}

      {/* Tabs */}
      <div className="flex border-b border-slate-200/80 gap-8">
        <button
          onClick={() => setActiveTab("years")}
          className={`flex items-center gap-2 pb-3.5 text-sm font-semibold border-b-2 transition-colors ${
            activeTab === "years"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Calendar className="w-4 h-4" />
          Academic Years ({years.length})
        </button>
        <button
          onClick={() => setActiveTab("terms")}
          className={`flex items-center gap-2 pb-3.5 text-sm font-semibold border-b-2 transition-colors ${
            activeTab === "terms"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Layers className="w-4 h-4" />
          Terms & Timelines ({terms.length})
        </button>
      </div>

      {/* Loading state */}
      {loading ? (
        <div className="flex flex-col items-center justify-center py-20 bg-white rounded-2xl border border-slate-200/90 text-slate-500 shadow-2xs">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-600 mb-3" />
          <p className="text-sm font-medium">Loading authoritative academic records...</p>
        </div>
      ) : (
        <>
          {/* TAB 1: ACADEMIC YEARS */}
          {activeTab === "years" && (
            <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
              <table className="w-full text-left text-sm text-slate-600">
                <thead className="bg-slate-50/80 text-xs font-semibold uppercase text-slate-500 border-b border-slate-200/80">
                  <tr>
                    <th className="px-6 py-4">Academic Session</th>
                    <th className="px-6 py-4">Code</th>
                    <th className="px-6 py-4">Date Range</th>
                    <th className="px-6 py-4">Status</th>
                    <th className="px-6 py-4 text-center">Version</th>
                    <th className="px-6 py-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {years.map((y) => (
                    <tr key={y.id} className="hover:bg-slate-50/60 transition-colors">
                      <td className="px-6 py-4 font-semibold text-slate-900">
                        <div className="flex items-center gap-2">
                          <span>{y.name}</span>
                          {y.status === "ACTIVE" && (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold tracking-wider uppercase bg-emerald-100 text-emerald-800">
                              Active
                            </span>
                          )}
                        </div>
                        {y.description && <div className="text-xs text-slate-400 font-normal mt-0.5">{y.description}</div>}
                      </td>
                      <td className="px-6 py-4 font-mono text-xs font-semibold text-slate-700">{y.code}</td>
                      <td className="px-6 py-4 text-xs font-mono text-slate-600">
                        {y.start_date} <span className="text-slate-400">→</span> {y.end_date}
                      </td>
                      <td className="px-6 py-4">
                        {y.status === "ACTIVE" && (
                          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                            Current Active
                          </span>
                        )}
                        {y.status === "PLANNED" && (
                          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-indigo-50 text-indigo-700 border border-indigo-200">
                            <Clock className="w-3 h-3" /> Planned
                          </span>
                        )}
                        {y.status === "CLOSED" && (
                          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-slate-100 text-slate-600 border border-slate-200">
                            <Lock className="w-3 h-3" /> Closed
                          </span>
                        )}
                        {y.status === "ARCHIVED" && (
                          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-rose-50 text-rose-700 border border-rose-200">
                            <Archive className="w-3 h-3" /> Archived
                          </span>
                        )}
                      </td>
                      <td className="px-6 py-4 text-center font-mono text-xs text-slate-400">v{y.version}</td>
                      <td className="px-6 py-4 text-right">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => handleViewImpact(y)}
                            className="p-1.5 text-slate-400 hover:text-indigo-600 rounded-lg hover:bg-slate-100 transition-colors"
                            title="Inspect Usage & Downstream Dependencies"
                          >
                            <Eye className="w-4 h-4" />
                          </button>

                          {y.status === "PLANNED" && (
                            <>
                              <button
                                onClick={() => {
                                  setActivatingYear(y);
                                  setIsActivateModalOpen(true);
                                }}
                                className="px-3 py-1.5 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-semibold rounded-xl text-xs transition-colors"
                              >
                                Activate
                              </button>
                              <button
                                onClick={() => handleArchiveYear(y)}
                                className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg hover:bg-slate-100 transition-colors"
                                title="Archive"
                              >
                                <Archive className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => {
                                  setDeletingYear(y);
                                  setIsDeleteModalOpen(true);
                                }}
                                className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                                title="Delete Academic Year"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </>
                          )}

                          {y.status === "ACTIVE" && (
                            <button
                              onClick={() => {
                                setClosingYear(y);
                                setIsCloseModalOpen(true);
                              }}
                              className="px-3 py-1.5 bg-amber-50 hover:bg-amber-100 text-amber-800 font-semibold rounded-xl text-xs transition-colors border border-amber-200"
                            >
                              Close Year
                            </button>
                          )}

                          {y.status === "CLOSED" && (
                            <>
                              <button
                                onClick={() => {
                                  setReopeningYear(y);
                                  setIsReopenModalOpen(true);
                                }}
                                className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold rounded-xl text-xs transition-colors flex items-center gap-1"
                              >
                                <RotateCcw className="w-3 h-3" /> Reopen
                              </button>
                              <button
                                onClick={() => handleArchiveYear(y)}
                                className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg hover:bg-slate-100 transition-colors"
                                title="Archive"
                              >
                                <Archive className="w-4 h-4" />
                              </button>
                              <button
                                onClick={() => {
                                  setDeletingYear(y);
                                  setIsDeleteModalOpen(true);
                                }}
                                className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                                title="Delete Academic Year"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </>
                          )}

                          {y.status === "ARCHIVED" && (
                            <>
                              <button
                                onClick={() => handleRestoreYear(y)}
                                className="px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold rounded-xl text-xs transition-colors"
                              >
                                Restore
                              </button>
                              <button
                                onClick={() => {
                                  setDeletingYear(y);
                                  setIsDeleteModalOpen(true);
                                }}
                                className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                                title="Delete Academic Year"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                  {years.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-6 py-16 text-center text-slate-400">
                        No academic years configured for this tenant institution.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}

          {/* TAB 2: TERMS MANAGEMENT */}
          {activeTab === "terms" && (
            <div className="space-y-6">
              {/* Year Selector for Terms */}
              <div className="bg-white p-4 rounded-2xl border border-slate-200/90 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-2xs">
                <div className="flex items-center gap-3">
                  <label className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Selected Year:
                  </label>
                  <select
                    value={selectedYearId}
                    onChange={(e) => setSelectedYearId(e.target.value)}
                    className="px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm font-semibold text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  >
                    {years.map((y) => (
                      <option key={y.id} value={y.id}>
                        {y.name} ({y.code}) — {y.status}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="text-xs text-slate-500 font-mono">
                  {selectedYear && (
                    <span>
                      Boundaries: {selectedYear.start_date} to {selectedYear.end_date}
                    </span>
                  )}
                </div>
              </div>

              {/* Terms Table */}
              <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
                <table className="w-full text-left text-sm text-slate-600">
                  <thead className="bg-slate-50/80 text-xs font-semibold uppercase text-slate-500 border-b border-slate-200/80">
                    <tr>
                      <th className="px-6 py-4">Term Name</th>
                      <th className="px-6 py-4">Code</th>
                      <th className="px-6 py-4">Date Span</th>
                      <th className="px-6 py-4">Working Days</th>
                      <th className="px-6 py-4 text-center">Periods/Day</th>
                      <th className="px-6 py-4">Status</th>
                      <th className="px-6 py-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {terms.map((t) => (
                      <tr key={t.id} className="hover:bg-slate-50/60 transition-colors">
                        <td className="px-6 py-4 font-semibold text-slate-900">{t.name}</td>
                        <td className="px-6 py-4 font-mono text-xs font-semibold text-slate-700">{t.code}</td>
                        <td className="px-6 py-4 text-xs font-mono text-slate-600">
                          {t.start_date} → {t.end_date}
                        </td>
                        <td className="px-6 py-4">
                          <div className="flex flex-wrap gap-1">
                            {t.working_days.map((d) => (
                              <span
                                key={d}
                                className="px-1.5 py-0.5 bg-slate-100 text-[10px] font-mono text-slate-700 rounded-md"
                              >
                                {d.slice(0, 3)}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-6 py-4 text-center font-semibold text-slate-700">{t.periods_per_day}</td>
                        <td className="px-6 py-4">
                          {t.status === "ACTIVE" && (
                            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-800">
                              <Check className="w-3 h-3" /> Active Term
                            </span>
                          )}
                          {t.status === "PLANNED" && (
                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-indigo-50 text-indigo-700">
                              Planned
                            </span>
                          )}
                          {t.status === "CLOSED" && (
                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-500">
                              Closed
                            </span>
                          )}
                          {t.status === "ARCHIVED" && (
                            <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-rose-50 text-rose-700">
                              Archived
                            </span>
                          )}
                        </td>
                        <td className="px-6 py-4 text-right">
                          <div className="flex items-center justify-end gap-2">
                            {t.status === "PLANNED" && (
                              <button
                                onClick={() => handleActivateTerm(t.id)}
                                disabled={selectedYear?.status !== "ACTIVE"}
                                className="px-3 py-1 bg-indigo-50 hover:bg-indigo-100 disabled:opacity-40 text-indigo-700 font-semibold rounded-xl text-xs transition-colors"
                                title={
                                  selectedYear?.status !== "ACTIVE"
                                    ? "Parent academic year must be active first"
                                    : "Activate Term"
                                }
                              >
                                Activate
                              </button>
                            )}
                            {t.status === "ACTIVE" && (
                              <button
                                onClick={() => handleCloseTerm(t.id)}
                                className="px-3 py-1 bg-amber-50 hover:bg-amber-100 text-amber-800 font-semibold rounded-xl text-xs transition-colors border border-amber-200"
                              >
                                Close
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                    {terms.length === 0 && (
                      <tr>
                        <td colSpan={7} className="px-6 py-16 text-center text-slate-400">
                          No terms defined for academic year {selectedYear?.name || ""}.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}

      {/* ========================================================================= */}
      {/* MODAL: CREATE ACADEMIC YEAR */}
      {/* ========================================================================= */}
      {isYearModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Create Academic Year</h3>
            <p className="text-xs text-slate-500 mb-5">
              Establish a new institutional operational calendar period.
            </p>

            <form onSubmit={handleCreateYear} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Year Name</label>
                <input
                  type="text"
                  required
                  placeholder="2027-2028"
                  value={yearForm.name}
                  onChange={(e) => setYearForm({ ...yearForm, name: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Unique Code</label>
                <input
                  type="text"
                  required
                  placeholder="2027-28"
                  value={yearForm.code}
                  onChange={(e) => setYearForm({ ...yearForm, code: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm font-mono text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Start Date</label>
                  <input
                    type="date"
                    required
                    value={yearForm.start_date}
                    onChange={(e) => setYearForm({ ...yearForm, start_date: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">End Date</label>
                  <input
                    type="date"
                    required
                    value={yearForm.end_date}
                    onChange={(e) => setYearForm({ ...yearForm, end_date: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">
                  Description (Optional)
                </label>
                <input
                  type="text"
                  placeholder="Standard CBSE curriculum calendar"
                  value={yearForm.description}
                  onChange={(e) => setYearForm({ ...yearForm, description: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div className="pt-2 border-t border-slate-100 space-y-3">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={yearForm.activate_immediately}
                    onChange={(e) => setYearForm({ ...yearForm, activate_immediately: e.target.checked })}
                    className="rounded text-indigo-600 focus:ring-indigo-500"
                  />
                  <span className="text-xs font-medium text-slate-700">Activate immediately upon creation</span>
                </label>

                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={yearForm.override_overlap}
                    onChange={(e) => setYearForm({ ...yearForm, override_overlap: e.target.checked })}
                    className="rounded text-indigo-600 focus:ring-indigo-500"
                  />
                  <span className="text-xs font-medium text-slate-700">Override date overlap with existing years</span>
                </label>

                {yearForm.override_overlap && (
                  <input
                    type="text"
                    required
                    placeholder="Provide justification for overlapping calendar"
                    value={yearForm.overlap_reason}
                    onChange={(e) => setYearForm({ ...yearForm, overlap_reason: e.target.value })}
                    className="w-full px-3 py-2 bg-amber-50/50 border border-amber-200 rounded-xl text-xs text-slate-800"
                  />
                )}
              </div>

              <div className="flex justify-end gap-2.5 pt-4">
                <button
                  type="button"
                  onClick={() => setIsYearModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold transition-colors shadow-xs"
                >
                  Create Year
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: ATOMIC ACTIVATION CONFIRMATION */}
      {/* ========================================================================= */}
      {isActivateModalOpen && activatingYear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <div className="flex items-center gap-3 text-indigo-600 mb-3">
              <div className="p-2.5 bg-indigo-50 rounded-xl border border-indigo-100">
                <Sparkles className="w-5 h-5" />
              </div>
              <h3 className="text-lg font-bold text-slate-900">Activate Academic Year</h3>
            </div>

            <p className="text-sm text-slate-600 mb-4">
              Switching current operational context to <strong>{activatingYear.name}</strong> ({activatingYear.code}).
            </p>

            {activeYear && (
              <div className="p-3.5 bg-amber-50/80 border border-amber-200 rounded-xl mb-4 text-xs text-amber-900 space-y-1">
                <div className="font-semibold flex items-center gap-1.5">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                  Existing Active Year: {activeYear.name}
                </div>
                <div>Activating this session will close the existing active year and all active terms in it.</div>
                <div className="text-slate-500 pt-1 font-medium">
                  Note: Historical student enrollments, attendance, fees, and marks will NOT be altered.
                </div>
              </div>
            )}

            <div className="space-y-3 mb-5">
              <label className="block text-xs font-semibold text-slate-700 uppercase">
                Activation Reason / Note
              </label>
              <input
                type="text"
                placeholder="Commencement of 2027-2028 academic calendar"
                value={activateReason}
                onChange={(e) => setActivateReason(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>

            <div className="flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => {
                  setIsActivateModalOpen(false);
                  setActivatingYear(null);
                }}
                className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50 transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleActivateConfirm}
                className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold transition-colors shadow-xs"
              >
                Confirm & Activate
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: CLOSE ACADEMIC YEAR */}
      {/* ========================================================================= */}
      {isCloseModalOpen && closingYear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <div className="flex items-center gap-3 text-amber-600 mb-3">
              <div className="p-2.5 bg-amber-50 rounded-xl border border-amber-100">
                <Lock className="w-5 h-5" />
              </div>
              <h3 className="text-lg font-bold text-slate-900">Close Academic Year</h3>
            </div>

            <p className="text-sm text-slate-600 mb-4">
              Formal closure of <strong>{closingYear.name}</strong>. Closed years retain full historical read-only access.
            </p>

            <div className="space-y-4 mb-5">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">
                  Closure Reason (Required)
                </label>
                <input
                  type="text"
                  required
                  placeholder="Completed final exam processing and term audits"
                  value={closeReason}
                  onChange={(e) => setCloseReason(e.target.value)}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={confirmCloseTerms}
                  onChange={(e) => setConfirmCloseTerms(e.target.checked)}
                  className="rounded text-indigo-600 focus:ring-indigo-500"
                />
                <span className="text-xs font-medium text-slate-700">Close active terms under this session</span>
              </label>
            </div>

            <div className="flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => {
                  setIsCloseModalOpen(false);
                  setClosingYear(null);
                }}
                className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50 transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleCloseConfirm}
                className="px-4 py-2.5 bg-amber-600 hover:bg-amber-700 text-white rounded-xl text-sm font-semibold transition-colors shadow-xs"
              >
                Confirm Closure
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: REOPEN YEAR */}
      {/* ========================================================================= */}
      {isReopenModalOpen && reopeningYear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-2">Reopen Academic Year</h3>
            <p className="text-sm text-slate-600 mb-4">
              Reopen <strong>{reopeningYear.name}</strong> to ACTIVE status.
            </p>

            <div className="space-y-3 mb-5">
              <label className="block text-xs font-semibold text-slate-700 uppercase">
                Reopening Justification (Required)
              </label>
              <input
                type="text"
                required
                placeholder="Reason for reopening (e.g. moderation adjustments)"
                value={reopenReason}
                onChange={(e) => setReopenReason(e.target.value)}
                className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>

            <div className="flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => {
                  setIsReopenModalOpen(false);
                  setReopeningYear(null);
                }}
                className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleReopenConfirm}
                className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold"
              >
                Reopen Session
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: IMPACT PREVIEW */}
      {/* ========================================================================= */}
      {isImpactModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Operational Dependency Impact</h3>
            <p className="text-xs text-slate-500 mb-5">
              Verified records scoped to this academic year context.
            </p>

            {loadingImpact ? (
              <div className="flex items-center justify-center py-10">
                <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
              </div>
            ) : impactData ? (
              <div className="space-y-3 mb-6">
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex justify-between items-center text-sm font-medium">
                  <span className="text-slate-600">Configured Terms</span>
                  <span className="font-bold text-slate-900">{impactData.dependencies.terms}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex justify-between items-center text-sm font-medium">
                  <span className="text-slate-600">Student Enrollments</span>
                  <span className="font-bold text-slate-900">{impactData.dependencies.enrollments}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex justify-between items-center text-sm font-medium">
                  <span className="text-slate-600">Recorded Attendance Entries</span>
                  <span className="font-bold text-slate-900">{impactData.dependencies.attendance_records}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex justify-between items-center text-sm font-medium">
                  <span className="text-slate-600">Scheduled Exams</span>
                  <span className="font-bold text-slate-900">{impactData.dependencies.exams}</span>
                </div>
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex justify-between items-center text-sm font-medium">
                  <span className="text-slate-600">Fee Structures</span>
                  <span className="font-bold text-slate-900">{impactData.dependencies.fee_structures}</span>
                </div>
              </div>
            ) : (
              <div className="text-center text-slate-400 py-6">No impact data available.</div>
            )}

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setIsImpactModalOpen(false)}
                className="px-4 py-2.5 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold rounded-xl text-sm"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: DELETE ACADEMIC YEAR */}
      {/* ========================================================================= */}
      {isDeleteModalOpen && deletingYear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <div className="w-12 h-12 rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mb-4">
              <Trash2 className="w-6 h-6" />
            </div>
            <h3 className="text-lg font-bold text-slate-900 mb-2">Delete Academic Year</h3>
            <p className="text-sm text-slate-600 mb-4">
              Are you sure you want to permanently delete <strong>{deletingYear.name}</strong> ({deletingYear.code})?
            </p>
            <div className="p-3.5 bg-amber-50 border border-amber-200/80 rounded-xl mb-6">
              <p className="text-xs text-amber-800 font-medium">
                <strong>Safeguard Notice:</strong> Deletion is only permitted if there are zero operational dependencies (enrollments, attendance, exams). For years with historical records, use <strong>Archive</strong> instead.
              </p>
            </div>
            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={() => {
                  setIsDeleteModalOpen(false);
                  setDeletingYear(null);
                }}
                className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50 transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteConfirm}
                className="px-4 py-2.5 bg-rose-600 hover:bg-rose-700 text-white font-semibold rounded-xl text-sm shadow-xs transition-colors"
              >
                Confirm Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODAL: ADD ACADEMIC TERM */}
      {/* ========================================================================= */}
      {isTermModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Add Academic Term</h3>
            <p className="text-xs text-slate-500 mb-5">
              Add a new term inside <strong>{selectedYear?.name}</strong>. Dates must fall within{" "}
              {selectedYear?.start_date} to {selectedYear?.end_date}.
            </p>

            <form onSubmit={handleCreateTerm} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Term Name</label>
                <input
                  type="text"
                  required
                  placeholder="Term 1 (Autumn)"
                  value={termForm.name}
                  onChange={(e) => setTermForm({ ...termForm, name: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Term Code</label>
                <input
                  type="text"
                  required
                  placeholder="TERM-1"
                  value={termForm.code}
                  onChange={(e) => setTermForm({ ...termForm, code: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm font-mono text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Start Date</label>
                  <input
                    type="date"
                    required
                    value={termForm.start_date}
                    onChange={(e) => setTermForm({ ...termForm, start_date: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">End Date</label>
                  <input
                    type="date"
                    required
                    value={termForm.end_date}
                    onChange={(e) => setTermForm({ ...termForm, end_date: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">
                  Daily Periods Count (1-20)
                </label>
                <input
                  type="number"
                  required
                  min={1}
                  max={20}
                  value={termForm.periods_per_day}
                  onChange={(e) => setTermForm({ ...termForm, periods_per_day: parseInt(e.target.value) || 7 })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Working Days</label>
                <div className="grid grid-cols-3 gap-2 pt-1">
                  {["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"].map((day) => {
                    const isChecked = termForm.working_days.includes(day);
                    return (
                      <label
                        key={day}
                        className={`flex items-center gap-2 p-2 border rounded-xl text-xs font-semibold cursor-pointer transition-colors ${
                          isChecked
                            ? "bg-indigo-50 border-indigo-200 text-indigo-700"
                            : "bg-slate-50 border-slate-200 text-slate-500"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={(e) => {
                            if (e.target.checked) {
                              setTermForm({ ...termForm, working_days: [...termForm.working_days, day] });
                            } else {
                              setTermForm({
                                ...termForm,
                                working_days: termForm.working_days.filter((d) => d !== day),
                              });
                            }
                          }}
                          className="sr-only"
                        />
                        <span>{day.slice(0, 3)}</span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <div className="flex justify-end gap-2.5 pt-4">
                <button
                  type="button"
                  onClick={() => setIsTermModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Save Term
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
