"use client";

import React, { useState, useEffect, useCallback } from "react";
import { parseApiResponse } from "@/lib/api";
import { sanitizeCsvCell } from "@/lib/csv";
import {
  UserCheck,
  Plus,
  Search,
  Filter,
  RefreshCw,
  Key,
  ShieldAlert,
  GraduationCap,
  Briefcase,
  AlertCircle,
  CheckCircle2,
  Clock,
  Archive,
  ChevronRight,
  Upload,
  Copy,
  Check,
  X,
  FileSpreadsheet,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Download,
  Trash2,
} from "lucide-react";

export interface TeacherEmployment {
  id: string;
  school_id: string;
  membership_id: string;
  user_id: string;
  employee_code: string;
  display_name: string;
  email: string;
  phone?: string;
  state_code?: string;
  district_code?: string;
  designation?: string;
  department?: string;
  employment_type: string;
  specialization?: string;
  joining_date: string;
  employment_status: string;
  account_status: string;
  must_change_password: boolean;
  row_version: number;
}

export interface StateRef {
  code: string;
  name: string;
  type: string;
}

export interface DistrictRef {
  code: string;
  name: string;
}

export interface HandoverItem {
  id: string;
  dependency_type: string;
  source_record_id: string;
  title: string;
  description?: string;
  resolution_status: string;
  resolution_note?: string;
}

export interface HandoverCase {
  id: string;
  teacher_employment_id: string;
  handover_status: string;
  reason: string;
  effective_date: string;
  items: HandoverItem[];
}

export interface ImportRow {
  id: string;
  row_number: number;
  row_status: string;
  normalized_payload: Record<string, any>;
  error_codes?: Record<string, string[]>;
}

export default function TeachersDirectoryPage() {
  const [teachers, setTeachers] = useState<TeacherEmployment[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Filters & Pagination
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);

  // Reference Data
  const [states, setStates] = useState<StateRef[]>([]);
  const [districts, setDistricts] = useState<DistrictRef[]>([]);

  // Modals
  const [isRegisterModalOpen, setIsRegisterModalOpen] = useState(false);
  const [registerStep, setRegisterStep] = useState(1);
  const [registerForm, setRegisterForm] = useState({
    given_name: "",
    family_name: "",
    display_name: "",
    email: "",
    phone: "",
    state_code: "IN-KA",
    district_code: "IN-KA-BLR-URBAN",
    address_line_1: "",
    postal_code: "",
    designation: "Teacher",
    department: "",
    employment_type: "PERMANENT",
    specialization: "",
    joining_date: new Date().toISOString().split("T")[0],
  });

  // One-time credential modal
  const [credentialModalData, setCredentialModalData] = useState<{
    display_name: string;
    email: string;
    password: string;
  } | null>(null);
  const [copied, setCopied] = useState(false);

  // Status transition modal
  const [transitioningTeacher, setTransitioningTeacher] = useState<TeacherEmployment | null>(null);
  const [transitionStatus, setTransitionStatus] = useState("ACTIVE");
  const [transitionReason, setTransitionReason] = useState("");

  // Handover modal
  const [activeHandoverCase, setActiveHandoverCase] = useState<HandoverCase | null>(null);
  const [handoverTeacher, setHandoverTeacher] = useState<TeacherEmployment | null>(null);
  const [handoverReason, setHandoverReason] = useState("");
  const [loadingHandover, setLoadingHandover] = useState(false);

  // Bulk Import modal
  const [isImportModalOpen, setIsImportModalOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importJob, setImportJob] = useState<any | null>(null);
  const [importRows, setImportRows] = useState<ImportRow[]>([]);
  const [importLoading, setImportLoading] = useState(false);

  // Fetch reference states
  useEffect(() => {
    fetch("/api/v1/teacher-directory/reference-data")
      .then((res) => (res.ok ? res.json() : null))
      .then((res) => {
        if (res?.data?.states) setStates(res.data.states);
      })
      .catch(() => {});
  }, []);

  // Fetch districts on state change
  useEffect(() => {
    if (registerForm.state_code) {
      fetch(`/api/v1/teacher-directory/reference-data/districts/${registerForm.state_code}`)
        .then((res) => (res.ok ? res.json() : null))
        .then((res) => {
          if (res?.data) {
            setDistricts(res.data);
            if (res.data.length > 0 && !res.data.some((d: any) => d.code === registerForm.district_code)) {
              setRegisterForm((prev) => ({ ...prev, district_code: res.data[0].code }));
            }
          }
        })
        .catch(() => {});
    }
  }, [registerForm.state_code]);

  // Fetch teachers directory
  const fetchTeachers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        page: page.toString(),
        page_size: "25",
      });
      if (searchQuery.trim()) params.append("q", searchQuery.trim());
      if (statusFilter) params.append("status", statusFilter);

      const res = await fetch(`/api/v1/teacher-employments?${params.toString()}`);
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || "Failed to load faculty directory.");
      }
      setTeachers(json.data || []);
      setTotal(json.meta?.total || 0);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [page, searchQuery, statusFilter]);

  useEffect(() => {
    fetchTeachers();
  }, [fetchTeachers]);

  // Handle register submission
  const handleRegisterSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/teacher-employments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(registerForm),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to register teacher.");
      }

      setIsRegisterModalOpen(false);
      fetchTeachers();

      if (json.data?.temporary_password) {
        setCredentialModalData({
          display_name: json.data.employment.display_name,
          email: json.data.employment.email,
          password: json.data.temporary_password,
        });
      } else {
        setSuccess(`Faculty member '${json.data?.employment?.display_name || "New"}' registered successfully.`);
      }
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Handle credential reset
  const handleResetPassword = async (teacher: TeacherEmployment) => {
    if (!confirm(`Are you sure you want to issue a new temporary password for ${teacher.display_name}? This will revoke their existing sessions.`)) {
      return;
    }
    setError(null);
    try {
      const res = await fetch(`/api/v1/teacher-employments/${teacher.id}/credential-reset`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "Administrator initiated credential reset" }),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to reset credential.");
      }

      setCredentialModalData({
        display_name: teacher.display_name,
        email: teacher.email,
        password: json.data.temporary_password,
      });
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Handle status transition
  const handleTransitionSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!transitioningTeacher) return;
    setError(null);
    try {
      const res = await fetch(`/api/v1/teacher-employments/${transitioningTeacher.id}/transitions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          target_status: transitionStatus,
          reason: transitionReason.trim() || "Status update by administrator",
          row_version: transitioningTeacher.row_version,
        }),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to transition status.");
      }

      setSuccess(`Faculty status changed to ${transitionStatus}.`);
      setTransitioningTeacher(null);
      setTransitionReason("");
      fetchTeachers();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Handle initiate handover
  const handleStartHandover = async (teacher: TeacherEmployment) => {
    setHandoverTeacher(teacher);
    setLoadingHandover(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/teacher-employments/${teacher.id}/handover`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          effective_date: new Date().toISOString().split("T")[0],
          reason: "Faculty separation and academic responsibility transfer",
        }),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to initiate handover.");
      }
      setActiveHandoverCase(json.data);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoadingHandover(false);
    }
  };

  // Resolve handover item
  const handleResolveItem = async (itemId: string, statusDecision: "REASSIGNED" | "WAIVED") => {
    if (!activeHandoverCase) return;
    try {
      const res = await fetch(
        `/api/v1/teacher-handover-cases/${activeHandoverCase.id}/items/${itemId}/resolve`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            resolution_status: statusDecision,
            resolution_note: `Resolved via admin console as ${statusDecision}`,
          }),
        }
      );
      if (!res.ok) throw new Error("Could not update handover item.");
      // Refresh case
      handleStartHandover(handoverTeacher!);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Complete handover & archive
  const handleCompleteHandover = async () => {
    if (!activeHandoverCase) return;
    try {
      const res = await fetch(`/api/v1/teacher-handover-cases/${activeHandoverCase.id}/complete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          confirm_all_required_items_resolved: true,
          reason: "Academic handover finalized; faculty archived",
        }),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) throw new Error(json.detail || "Cannot complete handover.");

      setSuccess("Handover completed successfully. Faculty record archived.");
      setActiveHandoverCase(null);
      setHandoverTeacher(null);
      fetchTeachers();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Dry-run CSV Upload
  const handleDryRunUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importFile) return;
    setImportLoading(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("file", importFile);

      const res = await fetch("/api/v1/teacher-import-jobs", {
        method: "POST",
        body: formData,
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to parse import file.");
      }

      setImportJob(json.data.job);
      setImportRows(json.data.rows || []);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setImportLoading(false);
    }
  };

  // Commit valid import rows
  const handleCommitImport = async () => {
    if (!importJob) return;
    setImportLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/teacher-import-jobs/${importJob.id}/commit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          commit_valid_rows_only: true,
          preview_checksum: importJob.file_checksum,
        }),
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to commit import.");
      }

      setSuccess(`Import committed successfully! ${json.data.committed_rows} teacher(s) enrolled.`);
      setIsImportModalOpen(false);
      setImportJob(null);
      setImportRows([]);
      setImportFile(null);
      fetchTeachers();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setImportLoading(false);
    }
  };

  const copyToClipboard = () => {
    if (!credentialModalData) return;
    navigator.clipboard.writeText(credentialModalData.password);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDeleteTeacher = async (teacher: TeacherEmployment) => {
    if (
      !confirm(
        `Are you sure you want to permanently delete faculty member "${teacher.display_name}" (${teacher.employee_code})?`
      )
    ) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/teacher-employments/${teacher.id}`, {
        method: "DELETE",
      });
      const json = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(json.detail || json.error?.message || "Failed to delete teacher.");
      }
      setSuccess(`Faculty member "${teacher.display_name}" deleted successfully.`);
      fetchTeachers();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Computed summary counts
  const handleExportCsv = () => {
    if (teachers.length === 0) return;
    const headers = ["Employee Code", "Full Name", "Email", "Department", "Designation", "Employment Type", "Status"];
    const rows = teachers.map((t) => [
      sanitizeCsvCell(t.employee_code),
      sanitizeCsvCell(t.display_name),
      sanitizeCsvCell(t.email),
      sanitizeCsvCell(t.department || ""),
      sanitizeCsvCell(t.designation || ""),
      sanitizeCsvCell(t.employment_type),
      sanitizeCsvCell(t.employment_status),
    ]);
    const csvContent = "data:text/csv;charset=utf-8," + [headers.join(","), ...rows.map((e) => e.join(","))].join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `teacher_directory_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const activeCount = teachers.filter((t) => t.employment_status === "ACTIVE").length;
  const pendingCount = teachers.filter((t) => t.employment_status === "PENDING_VERIFICATION").length;
  const onLeaveCount = teachers.filter((t) => t.employment_status === "ON_LEAVE").length;
  const archivedCount = teachers.filter((t) => t.employment_status === "ARCHIVED").length;

  return (
    <div className="p-4 md:p-8 max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600 shadow-xs">
              <UserCheck className="w-6 h-6" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-slate-900 tracking-tight">Faculty & Teachers</h1>
              <p className="text-xs md:text-sm text-slate-500">
                Manage teacher onboarding, lifecycle transitions, academic handovers, and credentials.
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            onClick={handleExportCsv}
            disabled={teachers.length === 0}
            className="inline-flex items-center gap-2 px-3 py-2 bg-white border border-slate-200 text-slate-700 text-xs md:text-sm font-medium rounded-lg hover:bg-slate-50 transition-colors shadow-xs disabled:opacity-50"
          >
            <Download className="w-4 h-4 text-slate-500" />
            Export CSV
          </button>
          <button
            onClick={() => setIsImportModalOpen(true)}
            className="inline-flex items-center gap-2 px-3.5 py-2 bg-white border border-slate-200 text-slate-700 text-xs md:text-sm font-medium rounded-lg hover:bg-slate-50 transition-colors shadow-xs"
          >
            <Upload className="w-4 h-4 text-slate-500" />
            Bulk Import CSV
          </button>
          <button
            onClick={() => {
              setRegisterStep(1);
              setIsRegisterModalOpen(true);
            }}
            className="inline-flex items-center gap-2 px-4 py-2 bg-indigo-600 text-white text-xs md:text-sm font-medium rounded-lg hover:bg-indigo-700 transition-colors shadow-xs shadow-indigo-600/10"
          >
            <Plus className="w-4 h-4" />
            Register Faculty
          </button>
        </div>
      </div>

      {/* Metrics Row */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500 uppercase tracking-wider">Total Faculty</span>
            <Briefcase className="w-4 h-4 text-slate-400" />
          </div>
          <p className="text-2xl font-bold text-slate-900 mt-2">{total}</p>
          <p className="text-xs text-slate-400 mt-1">Tenant institutional cohort</p>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-emerald-600 uppercase tracking-wider">Active Teaching</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-bold text-emerald-700 mt-2">{activeCount}</p>
          <p className="text-xs text-emerald-600 mt-1">Ready for class assignments</p>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-amber-600 uppercase tracking-wider">Verification Pending</span>
            <Clock className="w-4 h-4 text-amber-500" />
          </div>
          <p className="text-2xl font-bold text-amber-700 mt-2">{pendingCount}</p>
          <p className="text-xs text-amber-600 mt-1">Onboarding checklist open</p>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-500 uppercase tracking-wider">Archived / Historical</span>
            <Archive className="w-4 h-4 text-slate-400" />
          </div>
          <p className="text-2xl font-bold text-slate-700 mt-2">{archivedCount}</p>
          <p className="text-xs text-slate-400 mt-1">Preserved academic history</p>
        </div>
      </div>

      {/* Alerts */}
      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-xl flex items-start justify-between text-rose-700 text-sm">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-5 h-5 flex-shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="text-rose-500 hover:text-rose-700">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {success && (
        <div className="p-4 bg-emerald-50 border border-emerald-200 rounded-xl flex items-start justify-between text-emerald-700 text-sm">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-5 h-5 flex-shrink-0" />
            <span>{success}</span>
          </div>
          <button onClick={() => setSuccess(null)} className="text-emerald-500 hover:text-emerald-700">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Filter & Search Bar */}
      <div className="bg-white p-3.5 rounded-xl border border-slate-200 shadow-xs flex flex-col md:flex-row gap-3 items-center justify-between">
        <div className="relative w-full md:w-96">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search by name, email, employee code, or subject..."
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setPage(1);
            }}
            className="w-full pl-9 pr-3.5 py-1.5 text-xs md:text-sm bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
          />
        </div>

        <div className="flex items-center gap-2.5 w-full md:w-auto">
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(1);
            }}
            className="text-xs md:text-sm px-3 py-1.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-700 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20"
          >
            <option value="">All Employment Statuses</option>
            <option value="ACTIVE">Active Teaching</option>
            <option value="PENDING_VERIFICATION">Pending Verification</option>
            <option value="ON_LEAVE">On Leave</option>
            <option value="HANDOVER_PENDING">Handover Pending</option>
            <option value="ARCHIVED">Archived / Historical</option>
          </select>

          <button
            onClick={fetchTeachers}
            className="p-2 text-slate-600 hover:text-indigo-600 bg-slate-50 hover:bg-indigo-50 border border-slate-200 rounded-lg transition-colors"
            title="Refresh Directory"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin text-indigo-600" : ""}`} />
          </button>
        </div>
      </div>

      {/* Directory Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-xs">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs md:text-sm text-slate-700">
            <thead className="bg-slate-50/80 border-b border-slate-200 text-slate-500 font-medium">
              <tr>
                <th className="py-3 px-4">FACULTY MEMBER</th>
                <th className="py-3 px-4">EMPLOYEE CODE</th>
                <th className="py-3 px-4">DESIGNATION & DEPT</th>
                <th className="py-3 px-4">SPECIALIZATION</th>
                <th className="py-3 px-4">STATUS</th>
                <th className="py-3 px-4 text-right">ACTIONS</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && teachers.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    <RefreshCw className="w-6 h-6 animate-spin mx-auto text-indigo-600 mb-2" />
                    Loading faculty directory...
                  </td>
                </tr>
              ) : teachers.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    <UserCheck className="w-8 h-8 text-slate-300 mx-auto mb-2" />
                    No faculty records found matching your filters.
                  </td>
                </tr>
              ) : (
                teachers.map((teacher) => {
                  const isVerified = teacher.employment_status === "ACTIVE";
                  const isPending = teacher.employment_status === "PENDING_VERIFICATION";
                  const isArchived = teacher.employment_status === "ARCHIVED";
                  const isHandover = teacher.employment_status === "HANDOVER_PENDING";

                  return (
                    <tr key={teacher.id} className="hover:bg-slate-50/50 transition-colors">
                      <td className="py-3.5 px-4">
                        <div className="flex items-center gap-3">
                          <div className="w-8 h-8 rounded-full bg-indigo-100 text-indigo-700 font-semibold flex items-center justify-center text-xs">
                            {teacher.display_name.charAt(0).toUpperCase()}
                          </div>
                          <div>
                            <p className="font-semibold text-slate-900 leading-tight">{teacher.display_name}</p>
                            <p className="text-xs text-slate-500 font-mono mt-0.5">{teacher.email}</p>
                          </div>
                        </div>
                      </td>

                      <td className="py-3.5 px-4 font-mono font-medium text-slate-800">
                        {teacher.employee_code}
                      </td>

                      <td className="py-3.5 px-4">
                        <p className="font-medium text-slate-800">{teacher.designation || "Teacher"}</p>
                        <p className="text-xs text-slate-400">{teacher.department || "General Faculty"}</p>
                      </td>

                      <td className="py-3.5 px-4">
                        <span className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium bg-slate-100 text-slate-700">
                          {teacher.specialization || "General"}
                        </span>
                      </td>

                      <td className="py-3.5 px-4">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ${
                            isVerified
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : isPending
                              ? "bg-amber-50 text-amber-700 border border-amber-200"
                              : isHandover
                              ? "bg-purple-50 text-purple-700 border border-purple-200"
                              : isArchived
                              ? "bg-slate-100 text-slate-600 border border-slate-200"
                              : "bg-blue-50 text-blue-700 border border-blue-200"
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              isVerified
                                ? "bg-emerald-500"
                                : isPending
                                ? "bg-amber-500"
                                : isHandover
                                ? "bg-purple-500"
                                : isArchived
                                ? "bg-slate-400"
                                : "bg-blue-500"
                            }`}
                          />
                          {teacher.employment_status.replace("_", " ")}
                        </span>
                      </td>

                      <td className="py-3.5 px-4 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => handleResetPassword(teacher)}
                            className="p-1.5 text-slate-500 hover:text-amber-600 hover:bg-amber-50 rounded-lg transition-colors"
                            title="Reset Password (CSPRNG One-Time)"
                          >
                            <Key className="w-4 h-4" />
                          </button>

                          <button
                            onClick={() => {
                              setTransitioningTeacher(teacher);
                              setTransitionStatus(
                                teacher.employment_status === "PENDING_VERIFICATION"
                                  ? "ACTIVE"
                                  : teacher.employment_status
                              );
                            }}
                            className="p-1.5 text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition-colors"
                            title="Transition Employment Status"
                          >
                            <Briefcase className="w-4 h-4" />
                          </button>

                          {!isArchived && (
                            <button
                              onClick={() => handleStartHandover(teacher)}
                              className="p-1.5 text-slate-500 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors"
                              title="Initiate Academic Handover & Separation"
                            >
                              <Archive className="w-4 h-4" />
                            </button>
                          )}

                          <button
                            onClick={() => handleDeleteTeacher(teacher)}
                            className="p-1.5 text-slate-500 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors"
                            title="Delete Faculty Member"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* ONE-TIME TEMPORARY CREDENTIAL MODAL */}
      {credentialModalData && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 space-y-4 animate-in fade-in zoom-in-95">
            <div className="flex items-center gap-3 text-amber-600">
              <div className="p-3 bg-amber-50 border border-amber-100 rounded-xl">
                <ShieldAlert className="w-6 h-6" />
              </div>
              <div>
                <h3 className="font-bold text-slate-900 text-lg">Temporary Credentials Issued</h3>
                <p className="text-xs text-slate-500">One-Time Secure Disclosure (TR08, TR09)</p>
              </div>
            </div>

            <div className="p-3.5 bg-amber-50/70 border border-amber-200 rounded-xl text-xs text-amber-800 leading-relaxed">
              <span className="font-semibold">Security Notice:</span> This temporary password is generated on the server using cryptographically secure random entropy. It is returned <strong>strictly once</strong> in this session and will never be logged, emailed, or stored in plaintext. Share it securely with the faculty member outside the platform.
            </div>

            <div className="space-y-2 bg-slate-50 p-4 rounded-xl border border-slate-200">
              <div>
                <span className="text-xs text-slate-400 uppercase font-semibold">Faculty Name</span>
                <p className="text-sm font-semibold text-slate-900">{credentialModalData.display_name}</p>
              </div>
              <div>
                <span className="text-xs text-slate-400 uppercase font-semibold">Login Email</span>
                <p className="text-sm font-mono text-slate-700">{credentialModalData.email}</p>
              </div>
              <div className="pt-2">
                <span className="text-xs text-slate-400 uppercase font-semibold">One-Time Password</span>
                <div className="flex items-center justify-between gap-2 bg-white px-3 py-2 rounded-lg border border-slate-200 font-mono text-base font-bold text-indigo-700">
                  <span>{credentialModalData.password}</span>
                  <button
                    onClick={copyToClipboard}
                    className="p-1.5 hover:bg-slate-100 rounded-md text-slate-500 hover:text-indigo-600 transition-colors"
                    title="Copy to Clipboard"
                  >
                    {copied ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>

            <button
              onClick={() => {
                setCredentialModalData(null);
                setCopied(false);
              }}
              className="w-full py-2.5 bg-slate-900 text-white font-medium rounded-xl hover:bg-slate-800 transition-colors text-sm shadow-xs"
            >
              I Have Securely Copied This Password
            </button>
          </div>
        </div>
      )}

      {/* MULTI-STEP REGISTER TEACHER WIZARD */}
      {isRegisterModalOpen && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 overflow-y-auto">
          <div className="bg-white rounded-2xl max-w-xl w-full p-6 shadow-2xl border border-slate-200 space-y-5 my-8">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4">
              <div>
                <h3 className="text-lg font-bold text-slate-900">Faculty Enrollment Wizard</h3>
                <p className="text-xs text-slate-500">Step {registerStep} of 3: {registerStep === 1 ? "Personal Identity" : registerStep === 2 ? "Contact & Geography" : "Employment Details"}</p>
              </div>
              <button
                onClick={() => setIsRegisterModalOpen(false)}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Stepper Header */}
            <div className="flex items-center gap-2">
              <div className={`flex-1 h-1.5 rounded-full ${registerStep >= 1 ? "bg-indigo-600" : "bg-slate-200"}`} />
              <div className={`flex-1 h-1.5 rounded-full ${registerStep >= 2 ? "bg-indigo-600" : "bg-slate-200"}`} />
              <div className={`flex-1 h-1.5 rounded-full ${registerStep >= 3 ? "bg-indigo-600" : "bg-slate-200"}`} />
            </div>

            <form onSubmit={handleRegisterSubmit} className="space-y-4">
              {registerStep === 1 && (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Given Name *</label>
                      <input
                        type="text"
                        required
                        value={registerForm.given_name}
                        onChange={(e) => setRegisterForm({ ...registerForm, given_name: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                        placeholder="e.g. Ramesh"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Family Name</label>
                      <input
                        type="text"
                        value={registerForm.family_name}
                        onChange={(e) => setRegisterForm({ ...registerForm, family_name: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                        placeholder="e.g. Hegde"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Work Email Address (Global Identity Anchor) *</label>
                    <input
                      type="email"
                      required
                      value={registerForm.email}
                      onChange={(e) => setRegisterForm({ ...registerForm, email: e.target.value })}
                      className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      placeholder="teacher.name@school.edu.in"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Mobile Contact Number</label>
                    <input
                      type="tel"
                      value={registerForm.phone}
                      onChange={(e) => setRegisterForm({ ...registerForm, phone: e.target.value })}
                      className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      placeholder="+91 98765 43210"
                    />
                  </div>

                  <div className="pt-2 flex justify-end">
                    <button
                      type="button"
                      disabled={!registerForm.given_name || !registerForm.email}
                      onClick={() => setRegisterStep(2)}
                      className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-indigo-700 disabled:opacity-50 flex items-center gap-1.5"
                    >
                      Next: Contact & Geography <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              )}

              {registerStep === 2 && (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">State / Union Territory *</label>
                      <select
                        value={registerForm.state_code}
                        onChange={(e) => setRegisterForm({ ...registerForm, state_code: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      >
                        {states.map((s) => (
                          <option key={s.code} value={s.code}>
                            {s.name} ({s.type})
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">District *</label>
                      <select
                        value={registerForm.district_code}
                        onChange={(e) => setRegisterForm({ ...registerForm, district_code: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      >
                        {districts.map((d) => (
                          <option key={d.code} value={d.code}>
                            {d.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Address Line</label>
                    <input
                      type="text"
                      value={registerForm.address_line_1}
                      onChange={(e) => setRegisterForm({ ...registerForm, address_line_1: e.target.value })}
                      className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      placeholder="Flat/House No., Street, Landmark"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">Postal Code (PIN)</label>
                    <input
                      type="text"
                      value={registerForm.postal_code}
                      onChange={(e) => setRegisterForm({ ...registerForm, postal_code: e.target.value })}
                      className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      placeholder="e.g. 560001"
                    />
                  </div>

                  <div className="pt-2 flex justify-between">
                    <button
                      type="button"
                      onClick={() => setRegisterStep(1)}
                      className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
                    >
                      Back
                    </button>
                    <button
                      type="button"
                      onClick={() => setRegisterStep(3)}
                      className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-indigo-700 flex items-center gap-1.5"
                    >
                      Next: Employment <ChevronRight className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              )}

              {registerStep === 3 && (
                <div className="space-y-3.5">
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Designation</label>
                      <input
                        type="text"
                        value={registerForm.designation}
                        onChange={(e) => setRegisterForm({ ...registerForm, designation: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                        placeholder="e.g. TGT Mathematics"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Employment Type</label>
                      <select
                        value={registerForm.employment_type}
                        onChange={(e) => setRegisterForm({ ...registerForm, employment_type: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      >
                        <option value="PERMANENT">Permanent Full-Time</option>
                        <option value="CONTRACT">Contractual</option>
                        <option value="TEMPORARY">Temporary</option>
                        <option value="PART_TIME">Part-Time</option>
                      </select>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Primary Specialization</label>
                      <input
                        type="text"
                        value={registerForm.specialization}
                        onChange={(e) => setRegisterForm({ ...registerForm, specialization: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                        placeholder="e.g. Physics, Kannada"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Joining Date *</label>
                      <input
                        type="date"
                        required
                        value={registerForm.joining_date}
                        onChange={(e) => setRegisterForm({ ...registerForm, joining_date: e.target.value })}
                        className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                      />
                    </div>
                  </div>

                  <div className="pt-2 flex justify-between">
                    <button
                      type="button"
                      onClick={() => setRegisterStep(2)}
                      className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
                    >
                      Back
                    </button>
                    <button
                      type="submit"
                      className="px-5 py-2 bg-emerald-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-emerald-700 flex items-center gap-1.5 shadow-xs"
                    >
                      <Check className="w-4 h-4" /> Complete Enrollment
                    </button>
                  </div>
                </div>
              )}
            </form>
          </div>
        </div>
      )}

      {/* STATUS TRANSITION MODAL */}
      {transitioningTeacher && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-slate-900 text-base">Transition Employment Status</h3>
              <button onClick={() => setTransitioningTeacher(null)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleTransitionSubmit} className="space-y-4">
              <div>
                <span className="text-xs text-slate-400 uppercase font-semibold">Faculty Member</span>
                <p className="text-sm font-semibold text-slate-900">{transitioningTeacher.display_name}</p>
                <p className="text-xs text-slate-500 font-mono">{transitioningTeacher.employee_code}</p>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Target Status *</label>
                <select
                  value={transitionStatus}
                  onChange={(e) => setTransitionStatus(e.target.value)}
                  className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                >
                  <option value="ACTIVE">ACTIVE (Teaching Ready)</option>
                  <option value="PENDING_VERIFICATION">PENDING VERIFICATION</option>
                  <option value="ON_LEAVE">ON LEAVE</option>
                  <option value="SUSPENDED">SUSPENDED</option>
                  <option value="RESIGNING">RESIGNING</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Reason for Transition *</label>
                <textarea
                  required
                  rows={2}
                  value={transitionReason}
                  onChange={(e) => setTransitionReason(e.target.value)}
                  className="w-full px-3 py-2 text-xs md:text-sm border border-slate-200 rounded-lg focus:ring-2 focus:ring-indigo-500/20"
                  placeholder="Mandatory administrative reason for audit logs..."
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setTransitioningTeacher(null)}
                  className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-indigo-700"
                >
                  Confirm Transition
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ACADEMIC HANDOVER MODAL */}
      {activeHandoverCase && handoverTeacher && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 overflow-y-auto">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-2xl border border-slate-200 space-y-4 my-8">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="font-bold text-slate-900 text-lg">Academic Handover & Separation</h3>
                <p className="text-xs text-slate-500">
                  Separating: <span className="font-semibold text-slate-900">{handoverTeacher.display_name}</span> ({handoverTeacher.employee_code})
                </p>
              </div>
              <button
                onClick={() => {
                  setActiveHandoverCase(null);
                  setHandoverTeacher(null);
                }}
                className="text-slate-400 hover:text-slate-600"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-3 bg-purple-50 border border-purple-200 rounded-xl text-xs text-purple-800">
              <span className="font-semibold">Academic Integrity Invariant (TR14, TR15):</span> Before archiving this faculty member, all active teaching assignments, timetable slots, and mentorships must be reassigned or formally waived. Historical marks and past student attendance will remain permanently intact.
            </div>

            <div className="space-y-3">
              <h4 className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
                Active Responsibilities ({activeHandoverCase.items.length})
              </h4>

              {activeHandoverCase.items.length === 0 ? (
                <div className="p-6 text-center text-slate-400 bg-slate-50 rounded-xl border border-dashed border-slate-200">
                  No active academic duties detected. This faculty member is ready for immediate archival.
                </div>
              ) : (
                <div className="space-y-2 max-h-60 overflow-y-auto">
                  {activeHandoverCase.items.map((item) => (
                    <div
                      key={item.id}
                      className="p-3 bg-slate-50 border border-slate-200 rounded-xl flex items-center justify-between gap-3 text-xs"
                    >
                      <div>
                        <p className="font-semibold text-slate-900">{item.title}</p>
                        <p className="text-slate-500 text-[11px]">{item.description}</p>
                        <span
                          className={`inline-block mt-1 px-2 py-0.5 rounded text-[10px] font-bold ${
                            item.resolution_status === "PENDING"
                              ? "bg-rose-100 text-rose-700"
                              : "bg-emerald-100 text-emerald-700"
                          }`}
                        >
                          {item.resolution_status}
                        </span>
                      </div>

                      {item.resolution_status === "PENDING" && (
                        <div className="flex items-center gap-1.5 flex-shrink-0">
                          <button
                            onClick={() => handleResolveItem(item.id, "REASSIGNED")}
                            className="px-2.5 py-1 bg-indigo-600 text-white rounded text-[11px] font-medium hover:bg-indigo-700"
                          >
                            Reassign
                          </button>
                          <button
                            onClick={() => handleResolveItem(item.id, "WAIVED")}
                            className="px-2.5 py-1 border border-slate-300 text-slate-600 rounded text-[11px] font-medium hover:bg-slate-100"
                          >
                            Waive
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex justify-between items-center pt-3 border-t border-slate-100">
              <button
                onClick={() => {
                  setActiveHandoverCase(null);
                  setHandoverTeacher(null);
                }}
                className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
              >
                Close Without Archiving
              </button>

              <button
                onClick={handleCompleteHandover}
                disabled={activeHandoverCase.items.some((i) => i.resolution_status === "PENDING")}
                className="px-5 py-2 bg-rose-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-rose-700 disabled:opacity-40 flex items-center gap-1.5 shadow-xs"
              >
                <Archive className="w-4 h-4" /> Finalize Handover & Archive Faculty
              </button>
            </div>
          </div>
        </div>
      )}

      {/* BULK CSV IMPORT MODAL */}
      {isImportModalOpen && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 overflow-y-auto">
          <div className="bg-white rounded-2xl max-w-3xl w-full p-6 shadow-2xl border border-slate-200 space-y-4 my-8">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="font-bold text-slate-900 text-lg">Bulk Faculty Import (CSV)</h3>
                <p className="text-xs text-slate-500">Dry-run validation, row-level verification, and atomic commit (TR29, TR30)</p>
              </div>
              <button onClick={() => setIsImportModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            {!importJob ? (
              <form onSubmit={handleDryRunUpload} className="space-y-4">
                <div className="border-2 border-dashed border-slate-200 rounded-xl p-8 text-center space-y-3 bg-slate-50/50 hover:bg-slate-50 transition-colors">
                  <FileSpreadsheet className="w-10 h-10 text-indigo-500 mx-auto" />
                  <div>
                    <p className="text-sm font-semibold text-slate-800">Select CSV file to dry-run</p>
                    <p className="text-xs text-slate-400 mt-0.5">Required headers: given_name, email, state_code, district_code, employment_type, joining_date</p>
                  </div>
                  <input
                    type="file"
                    accept=".csv"
                    required
                    onChange={(e) => setImportFile(e.target.files?.[0] || null)}
                    className="block mx-auto text-xs text-slate-500 file:mr-4 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
                  />
                </div>

                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setIsImportModalOpen(false)}
                    className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={!importFile || importLoading}
                    className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-indigo-700 disabled:opacity-50 flex items-center gap-2"
                  >
                    {importLoading ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                    Upload & Dry-Run Preview
                  </button>
                </div>
              </form>
            ) : (
              <div className="space-y-4">
                <div className="grid grid-cols-3 gap-3">
                  <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-center">
                    <span className="text-xs text-slate-500">Total Rows</span>
                    <p className="text-xl font-bold text-slate-900">{importJob.total_rows}</p>
                  </div>
                  <div className="p-3 bg-emerald-50 rounded-xl border border-emerald-200 text-center">
                    <span className="text-xs text-emerald-600 font-semibold">Valid Rows</span>
                    <p className="text-xl font-bold text-emerald-700">{importJob.valid_rows}</p>
                  </div>
                  <div className="p-3 bg-rose-50 rounded-xl border border-rose-200 text-center">
                    <span className="text-xs text-rose-600 font-semibold">Invalid / Duplicates</span>
                    <p className="text-xl font-bold text-rose-700">{importJob.invalid_rows}</p>
                  </div>
                </div>

                {/* Rows Table */}
                <div className="max-h-64 overflow-y-auto border border-slate-200 rounded-xl">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 font-medium">
                      <tr>
                        <th className="py-2 px-3">Row</th>
                        <th className="py-2 px-3">Name</th>
                        <th className="py-2 px-3">Email</th>
                        <th className="py-2 px-3">Status</th>
                        <th className="py-2 px-3">Issues</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {importRows.map((r) => (
                        <tr key={r.id} className={r.row_status === "VALID" ? "bg-white" : "bg-rose-50/30"}>
                          <td className="py-2 px-3 font-mono font-medium">{r.row_number}</td>
                          <td className="py-2 px-3">{r.normalized_payload.given_name}</td>
                          <td className="py-2 px-3 font-mono text-[11px]">{r.normalized_payload.email}</td>
                          <td className="py-2 px-3">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                r.row_status === "VALID"
                                  ? "bg-emerald-100 text-emerald-700"
                                  : "bg-rose-100 text-rose-700"
                              }`}
                            >
                              {r.row_status}
                            </span>
                          </td>
                          <td className="py-2 px-3 text-rose-600 text-[11px]">
                            {r.error_codes
                              ? Object.entries(r.error_codes)
                                  .map(([k, msgs]) => `${k}: ${msgs.join(", ")}`)
                                  .join("; ")
                              : "None"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="flex justify-between items-center pt-2">
                  <button
                    onClick={() => {
                      setImportJob(null);
                      setImportRows([]);
                    }}
                    className="px-4 py-2 border border-slate-200 text-slate-600 rounded-lg text-xs md:text-sm font-medium hover:bg-slate-50"
                  >
                    Back to File Upload
                  </button>

                  <button
                    onClick={handleCommitImport}
                    disabled={importJob.valid_rows === 0 || importLoading}
                    className="px-5 py-2 bg-emerald-600 text-white rounded-lg text-xs md:text-sm font-medium hover:bg-emerald-700 disabled:opacity-50 flex items-center gap-2"
                  >
                    {importLoading ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                    Commit {importJob.valid_rows} Valid Faculty
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
