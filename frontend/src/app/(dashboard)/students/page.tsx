"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  GraduationCap,
  Plus,
  Search,
  Filter,
  RefreshCw,
  Key,
  ShieldAlert,
  Calendar,
  Layers,
  CheckCircle2,
  AlertCircle,
  Clock,
  ChevronRight,
  Copy,
  Check,
  X,
  AlertTriangle,
  ArrowRight,
  ArrowRightLeft,
  User,
  Users,
  Eye,
  FileCheck,
  Download,
  Trash2,
  ChevronDown,
  Phone,
  Edit2,
  Save,
  Award,
  Upload,
} from "lucide-react";
import ParentLoginsPanel from "@/components/admin/ParentLoginsPanel";
import StudentCertificateModal from "@/components/admin/StudentCertificateModal";
import { sanitizeCsvCell } from "@/lib/csv";

export interface StudentListItem {
  id: string;
  student_id: string;
  admission_number: string;
  full_name: string;
  date_of_birth?: string;
  gender?: string;
  primary_contact_number?: string;
  secondary_contact_number?: string;
  student_mobile?: string;
  student_email?: string;
  academic_year_id: string;
  academic_year_name: string;
  class_id: string;
  class_name: string;
  section_id: string;
  section_name: string;
  stream_id?: string;
  stream_name?: string;
  roll_number?: string;
  status: string;
  enrollment_status: string;
  lifecycle_status: string;
}

export interface AcademicYearRef {
  id: string;
  name: string;
  code: string;
  status: string;
  is_current: boolean;
}

export interface ClassRef {
  id: string;
  name: string;
  code: string;
}

export interface SectionRef {
  id: string;
  class_id: string;
  name: string;
  capacity: number;
}

export interface RolloverItem {
  student_id: string;
  admission_number: string;
  full_name: string;
  current_class_name: string;
  current_stream_name?: string;
  current_section_name: string;
  outcome: "PROMOTE" | "RETAIN" | "PASSED_OUT" | "BLOCKED";
  target_class_id?: string;
  target_class_name?: string;
  target_section_id?: string;
  target_section_name?: string;
  is_blocked: boolean;
  block_reason?: string;
}

export interface RolloverPreviewData {
  source_session_id: string;
  target_session_id: string;
  total_candidates: number;
  promoted_count: number;
  retained_count: number;
  passed_out_count: number;
  blocked_count: number;
  items: RolloverItem[];
}

async function safeFetchJson(url: string, options?: RequestInit) {
  const res = await fetch(url, options);
  let text = "";
  try {
    text = await res.text();
    const json = JSON.parse(text);
    if (!res.ok) throw new Error(json.detail || json.error?.message || `HTTP ${res.status}`);
    return json;
  } catch (err: unknown) {
    if (!res.ok) {
      throw new Error(text || `Server error (${res.status}): ${res.statusText}`);
    }
    throw new Error(`Invalid response format from server: ${text.slice(0, 100)}`);
  }
}

export default function StudentsDirectoryPage() {
  const [students, setStudents] = useState<StudentListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // Filters & Pagination
  const [searchQuery, setSearchQuery] = useState("");
  const [sessionFilter, setSessionFilter] = useState("");
  const [classFilter, setClassFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const limit = 15;

  // Metadata dropdown options
  const [academicYears, setAcademicYears] = useState<AcademicYearRef[]>([]);
  const [classes, setClasses] = useState<ClassRef[]>([]);
  const [sections, setSections] = useState<SectionRef[]>([]);

  // Admission Modal
  const [isAdmitOpen, setIsAdmitOpen] = useState(false);
  const [admitLoading, setAdmitLoading] = useState(false);
  const [admitForm, setAdmitForm] = useState({
    full_name: "",
    date_of_birth: "",
    gender: "MALE",
    primary_contact_number: "",
    secondary_contact_number: "",
    blood_group: "",
    academic_session_id: "",
    class_id: "",
    guardian_name: "",
    guardian_phone: "",
    guardian_email: "",
    guardian_relationship: "FATHER",
  });

  // Step 2: Expandable & Editable Student Rows
  const [expandedStudentId, setExpandedStudentId] = useState<string | null>(null);
  const [editingStudentId, setEditingStudentId] = useState<string | null>(null);
  const [editForm, setEditForm] = useState({
    full_name: "",
    primary_contact_number: "",
    secondary_contact_number: "",
    date_of_birth: "",
    gender: "MALE",
    student_email: "",
    roll_number: "",
  });
  const [editSaving, setEditSaving] = useState(false);

  // Post-admission Credential Dialog
  const [credentialDialog, setCredentialDialog] = useState<{
    full_name: string;
    admission_number: string;
    token: string;
  } | null>(null);
  const [copied, setCopied] = useState(false);

  // Placement Change Drawer
  const [isPlacementOpen, setIsPlacementOpen] = useState(false);
  const [selectedStudent, setSelectedStudent] = useState<StudentListItem | null>(null);
  const [placementTargetSection, setPlacementTargetSection] = useState("");
  const [placementReason, setPlacementReason] = useState("");
  const [placementLoading, setPlacementLoading] = useState(false);

  // Rollover Engine Modal
  const [isRolloverOpen, setIsRolloverOpen] = useState(false);
  const [rolloverSourceSession, setRolloverSourceSession] = useState("");
  const [rolloverTargetSession, setRolloverTargetSession] = useState("");
  const [rolloverPreview, setRolloverPreview] = useState<RolloverPreviewData | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [retentionOverrides, setRetentionOverrides] = useState<string[]>([]);
  const [executeLoading, setExecuteLoading] = useState(false);

  // Statutory Certificate Generator Modal
  const [certificateStudent, setCertificateStudent] = useState<StudentListItem | null>(null);

  // Bulk Import Students Modal
  const [isImportOpen, setIsImportOpen] = useState(false);
  const [importSessionId, setImportSessionId] = useState("");
  const [importClassId, setImportClassId] = useState("");
  const [importSectionId, setImportSectionId] = useState("");
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importLoading, setImportLoading] = useState(false);
  const [importResult, setImportResult] = useState<{
    total_rows: number;
    imported_count: number;
    failed_count: number;
    imported: Array<{ row: number; full_name: string; admission_number: string; temporary_password: string }>;
    errors: Array<{ row: number; full_name: string; reason: string }>;
  } | null>(null);

  // Load Metadata
  const loadMetadata = useCallback(async () => {
    try {
      const [yearsRes, classesRes, sectionsRes] = await Promise.all([
        safeFetchJson("/api/v1/admin/academic-years?include_archived=false").catch(() => ({ data: [] })),
        safeFetchJson("/api/v1/academic-structure/classes").catch(() => ({ data: [] })),
        safeFetchJson("/api/v1/academic-structure/sections").catch(() => ({ data: [] })),
      ]);
      const yList: AcademicYearRef[] = yearsRes.data || [];
      setAcademicYears(yList);
      setClasses(classesRes.data || []);
      setSections(sectionsRes.data || []);

      const activeYr = yList.find((y) => y.status === "ACTIVE" || y.is_current);
      if (activeYr && !sessionFilter) {
        setSessionFilter(activeYr.id);
        setAdmitForm((f) => ({ ...f, academic_session_id: activeYr.id }));
      }
    } catch {
      // Handled silently
    }
  }, [sessionFilter]);

  // Fetch Students Directory
  const fetchStudents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set("page", String(page));
      params.set("limit", String(limit));
      if (searchQuery.trim()) params.set("search", searchQuery.trim());
      if (sessionFilter) params.set("academic_year_id", sessionFilter);
      if (classFilter) params.set("class_id", classFilter);
      if (statusFilter) params.set("status", statusFilter);

      const json = await safeFetchJson(`/api/v1/students?${params.toString()}`);
      setStudents(json.data || []);
      setTotal(json.meta?.total || 0);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [page, searchQuery, sessionFilter, classFilter, statusFilter]);

  useEffect(() => {
    loadMetadata();
  }, [loadMetadata]);

  useEffect(() => {
    fetchStudents();
  }, [fetchStudents]);

  // Submit Direct Admission
  const handleAdmitSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAdmitLoading(true);
    setError(null);
    try {
      const payload = {
        full_name: admitForm.full_name.trim(),
        date_of_birth: admitForm.date_of_birth,
        gender: admitForm.gender,
        primary_contact_number: admitForm.primary_contact_number.trim() || undefined,
        secondary_contact_number: admitForm.secondary_contact_number.trim() || undefined,
        blood_group: admitForm.blood_group.trim() || undefined,
        academic_session_id: admitForm.academic_session_id,
        class_id: admitForm.class_id,
        guardians: admitForm.guardian_name.trim()
          ? [
              {
                full_name: admitForm.guardian_name.trim(),
                relationship_type: admitForm.guardian_relationship,
                phone: admitForm.guardian_phone.trim() || undefined,
                email: admitForm.guardian_email.trim() || undefined,
                is_primary_contact: true,
                can_pickup: true,
              },
            ]
          : [],
        idempotency_key: `adm-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      };

      const res = await safeFetchJson("/api/v1/students", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = res.data;
      setCredentialDialog({
        full_name: data.full_name,
        admission_number: data.admission_number,
        token: data.temporary_activation_token,
      });

      setIsAdmitOpen(false);
      setAdmitForm({
        full_name: "",
        date_of_birth: "",
        gender: "MALE",
        primary_contact_number: "",
        secondary_contact_number: "",
        blood_group: "",
        academic_session_id: sessionFilter || "",
        class_id: "",
        guardian_name: "",
        guardian_phone: "",
        guardian_email: "",
        guardian_relationship: "FATHER",
      });
      fetchStudents();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setAdmitLoading(false);
    }
  };

  // Step 2: Expand / Collapse & Inline Edit Handlers
  const toggleStudentExpand = (st: StudentListItem) => {
    if (expandedStudentId === st.id) {
      setExpandedStudentId(null);
      setEditingStudentId(null);
    } else {
      setExpandedStudentId(st.id);
      setEditingStudentId(null);
    }
  };

  const handleStartEdit = (st: StudentListItem) => {
    setEditingStudentId(st.id);
    setEditForm({
      full_name: st.full_name || "",
      primary_contact_number:
        st.primary_contact_number && st.primary_contact_number !== "—"
          ? st.primary_contact_number
          : "",
      secondary_contact_number:
        st.secondary_contact_number && st.secondary_contact_number !== "—"
          ? st.secondary_contact_number
          : "",
      date_of_birth: st.date_of_birth || "",
      gender: st.gender || "MALE",
      student_email: st.student_email || "",
      roll_number: st.roll_number && st.roll_number !== "—" ? st.roll_number : "",
    });
  };

  const handleSaveEdit = async (studentId: string) => {
    if (!editForm.primary_contact_number.trim()) {
      setError("Primary contact number is required.");
      return;
    }
    if (!editForm.secondary_contact_number.trim()) {
      setError("Secondary contact number is required.");
      return;
    }

    setEditSaving(true);
    setError(null);
    try {
      await safeFetchJson(`/api/v1/students/${studentId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: editForm.full_name.trim() || undefined,
          primary_contact_number: editForm.primary_contact_number.trim(),
          secondary_contact_number: editForm.secondary_contact_number.trim(),
          date_of_birth: editForm.date_of_birth || undefined,
          gender: editForm.gender,
          student_email: editForm.student_email.trim() || undefined,
          roll_number: editForm.roll_number.trim() || undefined,
        }),
      });

      setSuccess("Student details updated successfully!");
      setTimeout(() => setSuccess(null), 4000);
      setEditingStudentId(null);
      await fetchStudents();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setEditSaving(false);
    }
  };

  // Submit Placement Change
  const handlePlacementSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedStudent || !placementTargetSection) return;
    setPlacementLoading(true);
    setError(null);
    try {
      const studentId = selectedStudent.id || selectedStudent.student_id;
      await safeFetchJson(`/api/v1/students/${studentId}/placement-change`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          target_section_id: placementTargetSection,
          change_reason: placementReason.trim() || "Administrative section re-assignment",
        }),
      });

      setSuccess(`Section updated successfully for ${selectedStudent.full_name}.`);
      setIsPlacementOpen(false);
      setSelectedStudent(null);
      setPlacementTargetSection("");
      setPlacementReason("");
      fetchStudents();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setPlacementLoading(false);
    }
  };

  // Rollover Preview
  const handleGeneratePreview = async () => {
    if (!rolloverSourceSession || !rolloverTargetSession) {
      setError("Please select both source and target academic sessions.");
      return;
    }
    setPreviewLoading(true);
    setError(null);
    try {
      const res = await safeFetchJson(
        `/api/v1/students/rollover/preview?source_session_id=${rolloverSourceSession}&target_session_id=${rolloverTargetSession}`,
        { method: "POST" }
      );
      setRolloverPreview(res.data);
      setRetentionOverrides([]);
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setPreviewLoading(false);
    }
  };

  // Execute Rollover
  const handleExecuteRollover = async () => {
    if (!rolloverSourceSession || !rolloverTargetSession) return;
    setExecuteLoading(true);
    setError(null);
    try {
      const payload = {
        target_session_id: rolloverTargetSession,
        retention_exceptions: retentionOverrides,
        idempotency_key: `roll-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      };

      const res = await safeFetchJson(`/api/v1/students/rollover/execute?source_session_id=${rolloverSourceSession}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const d = res.data;
      setSuccess(
        `Rollover Completed: ${d.promoted_count} Promoted, ${d.retained_count} Retained, ${d.passed_out_count} Alumni Passed-Out.`
      );
      setIsRolloverOpen(false);
      setRolloverPreview(null);
      fetchStudents();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setExecuteLoading(false);
    }
  };

  const handleDeleteStudent = async (student: StudentListItem) => {
    if (
      !confirm(
        `Are you sure you want to permanently delete student "${student.full_name}" (${student.admission_number})? This cannot be undone.`
      )
    ) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await safeFetchJson(`/api/v1/students/${student.id}`, {
        method: "DELETE",
      });
      setSuccess(`Student "${student.full_name}" deleted successfully.`);
      fetchStudents();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleExportCsv = () => {
    if (students.length === 0) return;
    const headers = ["Admission Number", "Full Name", "Gender", "Date of Birth", "Academic Session", "Class", "Section", "Roll Number", "Status"];
    const rows = students.map((s) => [
      sanitizeCsvCell(s.admission_number),
      sanitizeCsvCell(s.full_name),
      sanitizeCsvCell(s.gender || ""),
      sanitizeCsvCell(s.date_of_birth || ""),
      sanitizeCsvCell(s.academic_year_name),
      sanitizeCsvCell(s.class_name),
      sanitizeCsvCell(s.section_name),
      sanitizeCsvCell(s.roll_number || ""),
      sanitizeCsvCell(s.status),
    ]);
    const csvContent = "data:text/csv;charset=utf-8," + [headers.join(","), ...rows.map((e) => e.join(","))].join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `student_directory_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const copyCredential = () => {
    if (!credentialDialog?.token) return;
    navigator.clipboard.writeText(credentialDialog.token);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  const openImportModal = () => {
    setImportResult(null);
    setImportFile(null);
    setImportSessionId(sessionFilter || academicYears[0]?.id || "");
    setImportClassId(classFilter || classes[0]?.id || "");
    setImportSectionId("");
    setIsImportOpen(true);
  };

  const handleDownloadSampleCsv = () => {
    const headers = [
      "full_name",
      "date_of_birth",
      "gender",
      "primary_contact_number",
      "secondary_contact_number",
      "student_email",
      "guardian_name",
      "guardian_phone",
      "guardian_relationship",
    ];
    const sampleRows = [
      ["Aarav Sharma", "2015-06-14", "MALE", "9876543210", "", "aarav.sharma@school.edu", "Rajesh Sharma", "9876543210", "FATHER"],
      ["Ananya Rao", "2015-09-22", "FEMALE", "9876501234", "", "ananya.rao@school.edu", "Meera Rao", "9876501234", "MOTHER"],
    ];
    const csvContent =
      "data:text/csv;charset=utf-8," +
      [headers.join(","), ...sampleRows.map((r) => r.map(sanitizeCsvCell).join(","))].join("\n");
    const link = document.createElement("a");
    link.setAttribute("href", encodeURI(csvContent));
    link.setAttribute("download", "students_import_template.csv");
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleDownloadImportedCredentials = () => {
    if (!importResult || importResult.imported.length === 0) return;
    const headers = ["Row", "Full Name", "Admission Number", "Temporary Password"];
    const rows = importResult.imported.map((item) => [
      String(item.row),
      sanitizeCsvCell(item.full_name),
      sanitizeCsvCell(item.admission_number),
      sanitizeCsvCell(item.temporary_password),
    ]);
    const csvContent =
      "data:text/csv;charset=utf-8," +
      [headers.join(","), ...rows.map((r) => r.join(","))].join("\n");
    const link = document.createElement("a");
    link.setAttribute("href", encodeURI(csvContent));
    link.setAttribute("download", `imported_student_credentials_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleBulkImportSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importSessionId || !importClassId || !importFile) {
      setError("Please select Academic Year, Class, and a CSV file to import.");
      return;
    }
    setImportLoading(true);
    setError(null);
    setImportResult(null);
    try {
      const formData = new FormData();
      formData.append("academic_session_id", importSessionId);
      formData.append("class_id", importClassId);
      if (importSectionId) {
        formData.append("section_id", importSectionId);
      }
      formData.append("file", importFile);

      const json = await safeFetchJson("/api/v1/students/bulk-import", {
        method: "POST",
        body: formData,
      });
      setImportResult(json.data);
      if (json.data?.imported_count > 0) {
        setSuccess(`Successfully imported ${json.data.imported_count} student(s).`);
        fetchStudents();
      }
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setImportLoading(false);
    }
  };

  const filteredSectionsForImport = importClassId
    ? sections.filter((s) => s.class_id === importClassId)
    : [];

  const filteredSectionsForPlacement = selectedStudent
    ? sections.filter((s) => s.class_id === selectedStudent.class_id)
    : [];

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <GraduationCap className="w-7 h-7 text-indigo-600" />
            Student Enrollment &amp; Lifecycle
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Authoritative student admissions, multi-guardian hierarchy, placement history, and academic rollover.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            onClick={openImportModal}
            className="flex items-center gap-1.5 px-3.5 py-2 border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 rounded-xl text-xs font-semibold text-indigo-700 transition-colors shadow-xs cursor-pointer"
          >
            <Upload className="w-4 h-4 text-indigo-600" />
            Import Students
          </button>
          <button
            onClick={handleExportCsv}
            disabled={students.length === 0}
            className="flex items-center gap-1.5 px-3 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors shadow-xs disabled:opacity-50"
          >
            <Download className="w-4 h-4 text-slate-500" />
            Export CSV
          </button>
          <button
            onClick={() => setIsRolloverOpen(true)}
            className="flex items-center gap-2 px-3.5 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors shadow-xs"
          >
            <ArrowRightLeft className="w-4 h-4 text-indigo-600" />
            Academic Rollover
          </button>
          <button
            onClick={() => setIsAdmitOpen(true)}
            className="flex items-center gap-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold transition-colors shadow-xs"
          >
            <Plus className="w-4 h-4" />
            Direct Admission
          </button>
        </div>
      </div>

      {/* Global Alerts */}
      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 text-rose-700 text-sm rounded-xl flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="text-rose-400 hover:text-rose-600 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}
      {success && (
        <div className="p-4 bg-emerald-50 border border-emerald-200 text-emerald-700 text-sm rounded-xl flex items-center justify-between">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{success}</span>
          </div>
          <button onClick={() => setSuccess(null)} className="text-emerald-400 hover:text-emerald-600 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}

      {/* Directory Filters & Controls */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200/80 shadow-xs space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
          {/* Search */}
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
            <input
              type="text"
              placeholder="Search name, admission #..."
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setPage(1);
              }}
              className="w-full pl-9 pr-3 py-2 text-xs rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
            />
          </div>

          {/* Academic Session */}
          <div>
            <select
              value={sessionFilter}
              onChange={(e) => {
                setSessionFilter(e.target.value);
                setPage(1);
              }}
              className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
            >
              <option value="">All Academic Sessions</option>
              {academicYears.map((ay) => (
                <option key={ay.id} value={ay.id}>
                  {ay.name} ({ay.code}) {ay.status === "ACTIVE" ? "— Active" : ""}
                </option>
              ))}
            </select>
          </div>

          {/* Class Filter */}
          <div>
            <select
              value={classFilter}
              onChange={(e) => {
                setClassFilter(e.target.value);
                setPage(1);
              }}
              className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
            >
              <option value="">All Classes</option>
              {classes.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>

          {/* Status Filter */}
          <div>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
            >
              <option value="">All Statuses</option>
              <option value="ACTIVE">ACTIVE</option>
              <option value="PROMOTED">PROMOTED</option>
              <option value="RETAINED">RETAINED</option>
              <option value="TRANSFERRED">TRANSFERRED</option>
              <option value="WITHDRAWN">WITHDRAWN</option>
              <option value="PASSED_OUT">PASSED_OUT</option>
            </select>
          </div>
        </div>
      </div>

      {/* Students Data Table */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-600">
            <thead className="bg-slate-50 border-b border-slate-200/80 text-slate-400 font-semibold uppercase tracking-wider">
              <tr>
                <th className="px-3 py-3.5 w-10 text-center"></th>
                <th className="px-4 py-3.5">Admission #</th>
                <th className="px-4 py-3.5">Student Name</th>
                <th className="px-4 py-3.5">Dual Contact #</th>
                <th className="px-4 py-3.5">Academic Session</th>
                <th className="px-4 py-3.5">Class &amp; Section</th>
                <th className="px-4 py-3.5">Roll #</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={9} className="px-5 py-12 text-center text-slate-400">
                    <RefreshCw className="w-5 h-5 animate-spin mx-auto mb-2 text-indigo-500" />
                    Loading enrolled students...
                  </td>
                </tr>
              ) : students.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-5 py-12 text-center text-slate-400">
                    No student records match the active query.
                  </td>
                </tr>
              ) : (
                students.map((st) => {
                  const isExpanded = expandedStudentId === st.id;
                  const isEditing = editingStudentId === st.id;

                  return (
                    <React.Fragment key={st.id}>
                      <tr
                        onClick={() => toggleStudentExpand(st)}
                        className={`cursor-pointer transition-colors ${
                          isExpanded ? "bg-indigo-50/40" : "hover:bg-slate-50/60"
                        }`}
                      >
                        {/* Accordion Toggle */}
                        <td className="px-3 py-3.5 text-center">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleStudentExpand(st);
                            }}
                            className={`p-1 rounded-md text-slate-400 hover:text-indigo-600 hover:bg-slate-100 transition-transform ${
                              isExpanded ? "rotate-180 text-indigo-600 bg-indigo-50" : ""
                            }`}
                            title={isExpanded ? "Collapse details" : "Expand to view & edit details"}
                          >
                            <ChevronDown className="w-4 h-4" />
                          </button>
                        </td>

                        {/* Admission # */}
                        <td className="px-4 py-3.5 font-mono font-medium text-slate-900">
                          {st.admission_number}
                        </td>

                        {/* Student Name */}
                        <td className="px-4 py-3.5">
                          <div className="font-semibold text-slate-900">{st.full_name}</div>
                          <div className="text-[11px] text-slate-400">
                            {st.gender} {st.date_of_birth ? `• DOB: ${st.date_of_birth}` : ""}
                          </div>
                        </td>

                        {/* Dual Contact Preview */}
                        <td className="px-4 py-3.5">
                          <div className="flex flex-col gap-0.5 font-mono text-[11px]">
                            <span className="text-slate-800 font-medium flex items-center gap-1">
                              <Phone className="w-3 h-3 text-indigo-600 shrink-0" />
                              {st.primary_contact_number || "—"}
                            </span>
                            {st.secondary_contact_number && st.secondary_contact_number !== "—" && (
                              <span className="text-slate-400 text-[10px]">
                                Alt: {st.secondary_contact_number}
                              </span>
                            )}
                          </div>
                        </td>

                        {/* Academic Session */}
                        <td className="px-4 py-3.5">
                          <span className="font-medium text-slate-700">{st.academic_year_name}</span>
                        </td>

                        {/* Class & Section */}
                        <td className="px-4 py-3.5">
                          <span className="inline-flex items-center gap-1.5 px-2 py-0.5 bg-slate-100 border border-slate-200 text-slate-700 rounded-md font-medium">
                            {st.class_name} — {st.section_name}
                          </span>
                          {st.stream_name && (
                            <span className="ml-1.5 inline-flex items-center px-2 py-0.5 bg-indigo-50 text-indigo-700 border border-indigo-100 rounded-md text-[10px] font-semibold">
                              {st.stream_name}
                            </span>
                          )}
                        </td>

                        {/* Roll Number (Read-only Automated) */}
                        <td className="px-4 py-3.5">
                          {st.roll_number && st.roll_number !== "—" && st.roll_number !== "-" ? (
                            <span className="inline-flex items-center justify-center min-w-[26px] h-5 px-1.5 rounded bg-slate-100 text-slate-800 text-[11px] font-mono font-bold border border-slate-200">
                              #{st.roll_number}
                            </span>
                          ) : (
                            <span className="text-slate-400 font-mono text-xs">—</span>
                          )}
                        </td>

                        {/* Status */}
                        <td className="px-4 py-3.5">
                          <span
                            className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                              st.status === "ACTIVE"
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                : st.status === "PROMOTED"
                                ? "bg-blue-50 text-blue-700 border border-blue-200"
                                : st.status === "PASSED_OUT"
                                ? "bg-purple-50 text-purple-700 border border-purple-200"
                                : "bg-slate-100 text-slate-600 border border-slate-200"
                            }`}
                          >
                            {st.status}
                          </span>
                        </td>

                        {/* Actions */}
                        <td className="px-4 py-3.5 text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                toggleStudentExpand(st);
                                if (!isExpanded) {
                                  handleStartEdit(st);
                                }
                              }}
                              className="px-2 py-1 text-[11px] font-semibold text-indigo-700 bg-indigo-50 hover:bg-indigo-100 border border-indigo-200/70 rounded-lg transition-colors flex items-center gap-1"
                              title="Quick edit student details"
                            >
                              <Edit2 className="w-3 h-3" />
                              <span>Edit</span>
                            </button>
                            {st.status === "ACTIVE" && (
                              <button
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setSelectedStudent(st);
                                  setPlacementTargetSection(st.section_id);
                                  setIsPlacementOpen(true);
                                }}
                                className="px-2 py-1 text-[11px] font-medium text-slate-600 hover:text-indigo-600 border border-slate-200 hover:border-indigo-200 rounded-lg bg-white hover:bg-indigo-50/50 transition-colors"
                              >
                                Section
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setCertificateStudent(st);
                              }}
                              className="px-2 py-1 text-[11px] font-semibold text-emerald-700 bg-emerald-50 hover:bg-emerald-100 border border-emerald-200/80 rounded-lg transition-colors flex items-center gap-1"
                              title="Issue Certificate (TC / Bonafide)"
                            >
                              <Award className="w-3 h-3" />
                              <span>Certificate</span>
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDeleteStudent(st);
                              }}
                              className="p-1 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded-lg transition-colors"
                              title="Delete Student Profile"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>

                      {/* Step 2: Expandable Detail & Direct Edit Row */}
                      {isExpanded && (
                        <tr className="bg-slate-50/90 border-b border-slate-200">
                          <td colSpan={9} className="p-4 md:p-6">
                            {isEditing ? (
                              /* --- Inline Editing Mode --- */
                              <div className="bg-white rounded-xl border border-indigo-200 p-5 shadow-xs space-y-4">
                                <div className="flex items-center justify-between pb-3 border-b border-slate-100">
                                  <div className="flex items-center gap-2">
                                    <div className="p-2 bg-indigo-50 text-indigo-600 rounded-lg">
                                      <Edit2 className="w-4 h-4" />
                                    </div>
                                    <div>
                                      <h4 className="text-sm font-bold text-slate-900">
                                        Edit Student Information: {st.full_name} ({st.admission_number})
                                      </h4>
                                      <p className="text-xs text-slate-400">
                                        Update dual contact numbers and student identity fields
                                      </p>
                                    </div>
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => setEditingStudentId(null)}
                                    className="p-1 text-slate-400 hover:text-slate-600 rounded-lg"
                                  >
                                    <X className="w-4 h-4" />
                                  </button>
                                </div>

                                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4 text-xs">
                                  {/* Full Name */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700">
                                      Full Name <span className="text-rose-500">*</span>
                                    </label>
                                    <input
                                      type="text"
                                      value={editForm.full_name}
                                      onChange={(e) =>
                                        setEditForm({ ...editForm, full_name: e.target.value })
                                      }
                                      className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-medium text-slate-900 focus:bg-white"
                                    />
                                  </div>

                                  {/* Primary Contact Number (Required) */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700 flex items-center justify-between">
                                      <span>Primary Contact # (SMS/WhatsApp)</span>
                                      <span className="text-rose-500">*</span>
                                    </label>
                                    <input
                                      type="tel"
                                      required
                                      value={editForm.primary_contact_number}
                                      onChange={(e) =>
                                        setEditForm({
                                          ...editForm,
                                          primary_contact_number: e.target.value,
                                        })
                                      }
                                      className="w-full px-3 py-2 bg-indigo-50/40 border border-indigo-200 rounded-lg font-mono font-bold text-indigo-950 focus:bg-white"
                                    />
                                    <p className="text-[10px] text-slate-400">
                                      Single source of truth for all fee &amp; attendance alerts
                                    </p>
                                  </div>

                                  {/* Secondary Contact Number (Required) */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700 flex items-center justify-between">
                                      <span>Secondary Contact # (Alternate)</span>
                                      <span className="text-rose-500">*</span>
                                    </label>
                                    <input
                                      type="tel"
                                      required
                                      value={editForm.secondary_contact_number}
                                      onChange={(e) =>
                                        setEditForm({
                                          ...editForm,
                                          secondary_contact_number: e.target.value,
                                        })
                                      }
                                      className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono font-medium text-slate-800 focus:bg-white"
                                    />
                                    <p className="text-[10px] text-slate-400">
                                      Fallback / emergency parent communication
                                    </p>
                                  </div>

                                  {/* DOB */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700">Date of Birth</label>
                                    <input
                                      type="date"
                                      value={editForm.date_of_birth}
                                      onChange={(e) =>
                                        setEditForm({ ...editForm, date_of_birth: e.target.value })
                                      }
                                      className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 focus:bg-white"
                                    />
                                  </div>

                                  {/* Gender */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700">Gender</label>
                                    <select
                                      value={editForm.gender}
                                      onChange={(e) =>
                                        setEditForm({ ...editForm, gender: e.target.value })
                                      }
                                      className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 focus:bg-white"
                                    >
                                      <option value="MALE">Male</option>
                                      <option value="FEMALE">Female</option>
                                      <option value="OTHER">Other</option>
                                    </select>
                                  </div>

                                  {/* Roll Number (Read-only Automated) */}
                                  <div className="space-y-1">
                                    <label className="font-semibold text-slate-700">Roll Number</label>
                                    <div className="px-3 py-2 bg-slate-100 border border-slate-200 rounded-lg text-slate-700 font-mono text-xs flex items-center justify-between">
                                      <span className="font-bold">{st.roll_number ? `#${st.roll_number}` : "Auto-assigned"}</span>
                                      <span className="text-[10px] text-slate-400 font-sans font-normal">Automated (Alphabetical)</span>
                                    </div>
                                  </div>
                                </div>

                                <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                                  <button
                                    type="button"
                                    onClick={() => setEditingStudentId(null)}
                                    disabled={editSaving}
                                    className="px-3.5 py-2 border border-slate-200 text-slate-600 rounded-lg hover:bg-slate-50 font-medium text-xs"
                                  >
                                    Cancel
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleSaveEdit(st.id)}
                                    disabled={editSaving}
                                    className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg font-semibold text-xs flex items-center gap-1.5 shadow-2xs disabled:opacity-50"
                                  >
                                    <Save className="w-3.5 h-3.5" />
                                    <span>{editSaving ? "Saving..." : "Save Changes"}</span>
                                  </button>
                                </div>
                              </div>
                            ) : (
                              /* --- View Expanded Details --- */
                              <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
                                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
                                  <div>
                                    <div className="flex items-center gap-2">
                                      <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                                        Authoritative Student Record
                                      </span>
                                      <span className="text-slate-300">•</span>
                                      <span className="font-mono text-xs font-bold text-slate-700">
                                        {st.admission_number}
                                      </span>
                                    </div>
                                    <h4 className="text-base font-bold text-slate-900 mt-0.5">
                                      {st.full_name}
                                    </h4>
                                  </div>

                                  <div className="flex items-center gap-2">
                                    <button
                                      type="button"
                                      onClick={() => handleStartEdit(st)}
                                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 transition-colors shadow-2xs"
                                    >
                                      <Edit2 className="w-3.5 h-3.5" />
                                      <span>Edit Student Details</span>
                                    </button>
                                  </div>
                                </div>

                                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                                  {/* Dual Contact Channels Card */}
                                  <div className="p-4 bg-indigo-50/50 rounded-xl border border-indigo-100 space-y-3">
                                    <div className="flex items-center gap-1.5 font-bold text-xs text-indigo-900">
                                      <Phone className="w-3.5 h-3.5 text-indigo-600" />
                                      Dual Contact Numbers (Source of Truth)
                                    </div>
                                    <div className="space-y-2 text-xs">
                                      <div>
                                        <div className="text-[10px] uppercase tracking-wider text-indigo-600 font-bold">
                                          Primary Contact # (SMS / WhatsApp)
                                        </div>
                                        <div className="font-mono font-bold text-slate-900 mt-0.5 text-sm">
                                          {st.primary_contact_number || "—"}
                                        </div>
                                        <div className="text-[10px] text-slate-400">
                                          Target for payment reminders &amp; absence alerts
                                        </div>
                                      </div>
                                      <div className="pt-2 border-t border-indigo-100/80">
                                        <div className="text-[10px] uppercase tracking-wider text-slate-500 font-semibold">
                                          Secondary Contact # (Alternate)
                                        </div>
                                        <div className="font-mono font-semibold text-slate-800 mt-0.5">
                                          {st.secondary_contact_number || "—"}
                                        </div>
                                      </div>
                                    </div>
                                  </div>

                                  {/* Academic Placement */}
                                  <div className="p-4 bg-slate-50 rounded-xl border border-slate-200/80 space-y-3">
                                    <div className="flex items-center gap-1.5 font-bold text-xs text-slate-800">
                                      <GraduationCap className="w-3.5 h-3.5 text-slate-500" />
                                      Academic Placement
                                    </div>
                                    <div className="space-y-1.5 text-xs">
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Class &amp; Section:</span>
                                        <span className="font-semibold text-slate-900">
                                          {st.class_name} — {st.section_name}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Roll Number:</span>
                                        <span className="font-mono font-semibold text-slate-900">
                                          {st.roll_number || "—"}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Academic Session:</span>
                                        <span className="font-medium text-slate-800">
                                          {st.academic_year_name}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Enrollment Status:</span>
                                        <span className="font-semibold text-emerald-600">
                                          {st.status}
                                        </span>
                                      </div>
                                    </div>
                                  </div>

                                  {/* Personal Profile */}
                                  <div className="p-4 bg-slate-50 rounded-xl border border-slate-200/80 space-y-3">
                                    <div className="flex items-center gap-1.5 font-bold text-xs text-slate-800">
                                      <User className="w-3.5 h-3.5 text-slate-500" />
                                      Personal Identity
                                    </div>
                                    <div className="space-y-1.5 text-xs">
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Date of Birth:</span>
                                        <span className="font-medium text-slate-800">
                                          {st.date_of_birth || "—"}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Gender:</span>
                                        <span className="font-medium text-slate-800">
                                          {st.gender || "—"}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Email:</span>
                                        <span className="font-medium text-slate-800 truncate max-w-[130px]">
                                          {st.student_email || "—"}
                                        </span>
                                      </div>
                                      <div className="flex items-center justify-between text-slate-600">
                                        <span>Lifecycle:</span>
                                        <span className="font-medium text-slate-700">
                                          {st.lifecycle_status || "ACTIVE"}
                                        </span>
                                      </div>
                                    </div>
                                  </div>
                                </div>

                                <ParentLoginsPanel studentId={st.id} />
                              </div>
                            )}
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="px-5 py-3.5 bg-slate-50/50 border-t border-slate-200/80 flex items-center justify-between text-xs text-slate-500">
          <div>
            Showing {students.length > 0 ? (page - 1) * limit + 1 : 0} to{" "}
            {Math.min(page * limit, total)} of {total} student records
          </div>
          <div className="flex items-center gap-1.5">
            <button
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="px-3 py-1.5 border border-slate-200 rounded-lg hover:bg-slate-100 disabled:opacity-50 disabled:pointer-events-none font-medium"
            >
              Previous
            </button>
            <span className="px-2 font-medium text-slate-700">Page {page}</span>
            <button
              disabled={page * limit >= total}
              onClick={() => setPage((p) => p + 1)}
              className="px-3 py-1.5 border border-slate-200 rounded-lg hover:bg-slate-100 disabled:opacity-50 disabled:pointer-events-none font-medium"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Direct Admission Modal */}
      {isAdmitOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <User className="w-5 h-5 text-indigo-600" />
                Direct Student Admission
              </h2>
              <button
                onClick={() => setIsAdmitOpen(false)}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleAdmitSubmit} className="space-y-4 text-xs">
              <div className="space-y-1">
                <label className="font-semibold text-slate-700">Full Name *</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Priya Sharma"
                  value={admitForm.full_name}
                  onChange={(e) => setAdmitForm({ ...admitForm, full_name: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="font-semibold text-slate-700">Date of Birth *</label>
                  <input
                    type="date"
                    required
                    value={admitForm.date_of_birth}
                    onChange={(e) => setAdmitForm({ ...admitForm, date_of_birth: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                  />
                </div>
                <div className="space-y-1">
                  <label className="font-semibold text-slate-700">Gender *</label>
                  <select
                    value={admitForm.gender}
                    onChange={(e) => setAdmitForm({ ...admitForm, gender: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                  >
                    <option value="MALE">Male</option>
                    <option value="FEMALE">Female</option>
                    <option value="OTHER">Other</option>
                  </select>
                </div>
              </div>

              {/* Dual Contact Numbers (Step 1) */}
              <div className="pt-2 border-t border-slate-100 space-y-2">
                <div className="font-semibold text-slate-900 text-xs flex items-center gap-1.5">
                  <Phone className="w-3.5 h-3.5 text-indigo-600" />
                  Dual Contact Numbers (SMS / WhatsApp Official Channels)
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">
                      Primary Contact Number <span className="text-rose-500">*</span>
                    </label>
                    <input
                      type="tel"
                      required
                      placeholder="e.g. +919876543210"
                      value={admitForm.primary_contact_number}
                      onChange={(e) =>
                        setAdmitForm({ ...admitForm, primary_contact_number: e.target.value })
                      }
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 font-mono text-slate-900"
                    />
                    <p className="text-[10px] text-slate-400">Primary target for fee & attendance notifications</p>
                  </div>
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">
                      Secondary Contact Number <span className="text-rose-500">*</span>
                    </label>
                    <input
                      type="tel"
                      required
                      placeholder="e.g. +919876543211"
                      value={admitForm.secondary_contact_number}
                      onChange={(e) =>
                        setAdmitForm({ ...admitForm, secondary_contact_number: e.target.value })
                      }
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 font-mono text-slate-900"
                    />
                    <p className="text-[10px] text-slate-400">Emergency & secondary fallback channel</p>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="font-semibold text-slate-700">Academic Session *</label>
                  <select
                    required
                    value={admitForm.academic_session_id}
                    onChange={(e) => setAdmitForm({ ...admitForm, academic_session_id: e.target.value })}
                    className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                  >
                    <option value="">Select Session</option>
                    {academicYears.map((ay) => (
                      <option key={ay.id} value={ay.id}>
                        {ay.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1">
                  <label className="font-semibold text-slate-700">Class *</label>
                  <select
                    required
                    value={admitForm.class_id}
                    onChange={(e) =>
                      setAdmitForm({ ...admitForm, class_id: e.target.value })
                    }
                    className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                  >
                    <option value="">Select Class</option>
                    {classes.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Guardian Info */}
              <div className="pt-3 border-t border-slate-100 space-y-3">
                <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                  <Users className="w-4 h-4 text-indigo-600" />
                  Primary Guardian Details
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">Guardian Name</label>
                    <input
                      type="text"
                      placeholder="e.g. Ramesh Sharma"
                      value={admitForm.guardian_name}
                      onChange={(e) => setAdmitForm({ ...admitForm, guardian_name: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">Phone</label>
                    <input
                      type="tel"
                      placeholder="e.g. 9811223344"
                      value={admitForm.guardian_phone}
                      onChange={(e) => setAdmitForm({ ...admitForm, guardian_phone: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">Email</label>
                    <input
                      type="email"
                      placeholder="e.g. ramesh@example.com"
                      value={admitForm.guardian_email}
                      onChange={(e) => setAdmitForm({ ...admitForm, guardian_email: e.target.value })}
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                    />
                  </div>
                  <div className="space-y-1">
                    <label className="font-semibold text-slate-700">Relationship</label>
                    <select
                      value={admitForm.guardian_relationship}
                      onChange={(e) =>
                        setAdmitForm({ ...admitForm, guardian_relationship: e.target.value })
                      }
                      className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                    >
                      <option value="FATHER">Father</option>
                      <option value="MOTHER">Mother</option>
                      <option value="LEGAL_GUARDIAN">Legal Guardian</option>
                    </select>
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsAdmitOpen(false)}
                  className="px-4 py-2 border border-slate-200 text-slate-600 rounded-xl hover:bg-slate-50 font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={admitLoading}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-semibold flex items-center gap-1.5 disabled:opacity-50"
                >
                  {admitLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
                  Confirm Admission
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* One-Time Credential Modal */}
      {credentialDialog && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-emerald-50 text-emerald-600 rounded-xl border border-emerald-100">
                <CheckCircle2 className="w-6 h-6" />
              </div>
              <div>
                <h3 className="font-bold text-slate-900">Admission Enrolled Successfully</h3>
                <p className="text-xs text-slate-500">Student user account created with CSPRNG credentials.</p>
              </div>
            </div>

            <div className="p-4 bg-slate-50 rounded-xl border border-slate-200/80 space-y-2 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-500">Student:</span>
                <span className="font-bold text-slate-900">{credentialDialog.full_name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Admission Number:</span>
                <span className="font-mono font-bold text-indigo-600">
                  {credentialDialog.admission_number}
                </span>
              </div>
              <div className="pt-2 border-t border-slate-200">
                <span className="text-slate-500 block mb-1">Temporary Initial Password:</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono bg-white px-2.5 py-1.5 border border-slate-200 rounded-lg text-slate-900 text-xs font-semibold flex-1">
                    {credentialDialog.token}
                  </span>
                  <button
                    onClick={copyCredential}
                    className="p-2 bg-indigo-50 hover:bg-indigo-100 text-indigo-600 rounded-lg border border-indigo-200 transition-colors"
                  >
                    {copied ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>

            <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl text-[11px] text-amber-800 flex items-start gap-2">
              <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
              <span>
                This credential is displayed exactly ONCE. Deliver it securely to the parent or student.
              </span>
            </div>

            <div className="flex justify-end pt-2">
              <button
                onClick={() => setCredentialDialog(null)}
                className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-xl text-xs font-semibold"
              >
                Close &amp; Proceed
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Placement Change Drawer */}
      {isPlacementOpen && selectedStudent && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-slate-900 flex items-center gap-2 text-sm">
                <ArrowRightLeft className="w-4 h-4 text-indigo-600" />
                Mid-Year Section Placement
              </h3>
              <button onClick={() => setIsPlacementOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handlePlacementSubmit} className="space-y-4 text-xs">
              <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 space-y-1">
                <div className="font-semibold text-slate-900">{selectedStudent.full_name}</div>
                <div className="text-slate-500 text-[11px]">
                  Current Placement: {selectedStudent.class_name} — {selectedStudent.section_name}
                </div>
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-slate-700">Target Section *</label>
                <select
                  required
                  value={placementTargetSection}
                  onChange={(e) => setPlacementTargetSection(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                >
                  <option value="">Select Target Section</option>
                  {filteredSectionsForPlacement.map((s) => (
                    <option key={s.id} value={s.id}>
                      Section {s.name} (Cap: {s.capacity})
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-slate-700">Change Reason *</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Relocated to morning division / academic balancing"
                  value={placementReason}
                  onChange={(e) => setPlacementReason(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsPlacementOpen(false)}
                  className="px-3 py-2 border border-slate-200 text-slate-600 rounded-xl hover:bg-slate-50 font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={placementLoading}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-semibold flex items-center gap-1.5 disabled:opacity-50"
                >
                  {placementLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
                  Confirm Re-Placement
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Academic Rollover Console Modal */}
      {isRolloverOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-4xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                  <ArrowRightLeft className="w-5 h-5 text-indigo-600" />
                  Academic Session Rollover Console
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Stream-progression promotion engine, alumni status for final classes, and retention overrides.
                </p>
              </div>
              <button
                onClick={() => {
                  setIsRolloverOpen(false);
                  setRolloverPreview(null);
                }}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Session Selectors */}
            <div className="grid grid-cols-2 gap-4 text-xs">
              <div className="space-y-1">
                <label className="font-semibold text-slate-700">Source Academic Session (Current)</label>
                <select
                  value={rolloverSourceSession}
                  onChange={(e) => setRolloverSourceSession(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                >
                  <option value="">Select Source Session</option>
                  {academicYears.map((ay) => (
                    <option key={ay.id} value={ay.id}>
                      {ay.name} ({ay.code}) {ay.status === "ACTIVE" ? "— Active" : ""}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1">
                <label className="font-semibold text-slate-700">Target Academic Session (Next)</label>
                <select
                  value={rolloverTargetSession}
                  onChange={(e) => setRolloverTargetSession(e.target.value)}
                  className="w-full px-3 py-2 border border-slate-200 rounded-xl focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 text-slate-700"
                >
                  <option value="">Select Target Session</option>
                  {academicYears
                    .filter((ay) => ay.id !== rolloverSourceSession)
                    .map((ay) => (
                      <option key={ay.id} value={ay.id}>
                        {ay.name} ({ay.code}) [{ay.status}]
                      </option>
                    ))}
                </select>
              </div>
            </div>

            <div className="flex justify-end">
              <button
                onClick={handleGeneratePreview}
                disabled={previewLoading || !rolloverSourceSession || !rolloverTargetSession}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
              >
                {previewLoading ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Eye className="w-3.5 h-3.5" />
                )}
                Generate Rollover Preview
              </button>
            </div>

            {/* Preview Results Table */}
            {rolloverPreview && (
              <div className="space-y-4 pt-3 border-t border-slate-100">
                {/* Stats cards */}
                <div className="grid grid-cols-4 gap-3 text-xs">
                  <div className="p-3 bg-blue-50 border border-blue-200 rounded-xl">
                    <div className="text-blue-600 font-semibold">Promote</div>
                    <div className="text-xl font-bold text-blue-900 mt-1">
                      {rolloverPreview.promoted_count - retentionOverrides.length}
                    </div>
                  </div>
                  <div className="p-3 bg-purple-50 border border-purple-200 rounded-xl">
                    <div className="text-purple-600 font-semibold">Alumni (Passed Out)</div>
                    <div className="text-xl font-bold text-purple-900 mt-1">
                      {rolloverPreview.passed_out_count}
                    </div>
                  </div>
                  <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl">
                    <div className="text-amber-600 font-semibold">Retained (Repeats)</div>
                    <div className="text-xl font-bold text-amber-900 mt-1">
                      {rolloverPreview.retained_count + retentionOverrides.length}
                    </div>
                  </div>
                  <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl">
                    <div className="text-rose-600 font-semibold">Blocked</div>
                    <div className="text-xl font-bold text-rose-900 mt-1">
                      {rolloverPreview.blocked_count}
                    </div>
                  </div>
                </div>

                {/* Items Preview Table */}
                <div className="border border-slate-200 rounded-xl overflow-hidden max-h-60 overflow-y-auto">
                  <table className="w-full text-left text-[11px] text-slate-600">
                    <thead className="bg-slate-50 border-b border-slate-200 font-semibold uppercase text-slate-400">
                      <tr>
                        <th className="px-3 py-2">Student</th>
                        <th className="px-3 py-2">Current Placement</th>
                        <th className="px-3 py-2">Outcome</th>
                        <th className="px-3 py-2">Target Placement</th>
                        <th className="px-3 py-2 text-right">Retention Override</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {rolloverPreview.items.map((it) => {
                        const isRetained = retentionOverrides.includes(it.student_id);
                        return (
                          <tr key={it.student_id} className="hover:bg-slate-50/50">
                            <td className="px-3 py-2 font-medium text-slate-900">
                              <div>{it.full_name}</div>
                              <div className="text-[10px] font-mono text-slate-400">
                                {it.admission_number}
                              </div>
                            </td>
                            <td className="px-3 py-2">
                              {it.current_class_name} — {it.current_section_name}
                            </td>
                            <td className="px-3 py-2">
                              <span
                                className={`px-2 py-0.5 rounded-full font-bold text-[9px] ${
                                  isRetained
                                    ? "bg-amber-100 text-amber-800"
                                    : it.outcome === "PROMOTE"
                                    ? "bg-blue-50 text-blue-700"
                                    : it.outcome === "PASSED_OUT"
                                    ? "bg-purple-50 text-purple-700"
                                    : "bg-rose-50 text-rose-700"
                                }`}
                              >
                                {isRetained ? "RETAIN (OVERRIDE)" : it.outcome}
                              </span>
                            </td>
                            <td className="px-3 py-2 font-medium text-slate-700">
                              {isRetained
                                ? `${it.current_class_name} (Repeat)`
                                : it.outcome === "PASSED_OUT"
                                ? "Alumni Status"
                                : it.outcome === "BLOCKED"
                                ? it.block_reason
                                : `${it.target_class_name || "Next Class"}`}
                            </td>
                            <td className="px-3 py-2 text-right">
                              {it.outcome === "PROMOTE" && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (isRetained) {
                                      setRetentionOverrides(
                                        retentionOverrides.filter((id) => id !== it.student_id)
                                      );
                                    } else {
                                      setRetentionOverrides([...retentionOverrides, it.student_id]);
                                    }
                                  }}
                                  className={`px-2 py-1 rounded text-[10px] font-semibold border ${
                                    isRetained
                                      ? "bg-amber-50 text-amber-700 border-amber-300"
                                      : "bg-white text-slate-600 border-slate-200 hover:border-amber-300 hover:text-amber-700"
                                  }`}
                                >
                                  {isRetained ? "Retained (Click to Undo)" : "Mark Retained"}
                                </button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                <div className="flex items-center justify-between pt-3 border-t border-slate-100">
                  <span className="text-xs text-slate-500">
                    {rolloverPreview.total_candidates} student(s) will be processed into session.
                  </span>
                  <button
                    onClick={handleExecuteRollover}
                    disabled={executeLoading || rolloverPreview.total_candidates === 0}
                    className="px-5 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-semibold flex items-center gap-2 shadow-xs disabled:opacity-50"
                  >
                    {executeLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
                    Confirm &amp; Execute Batch Rollover
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {certificateStudent && (
        <StudentCertificateModal
          studentId={certificateStudent.student_id || certificateStudent.id}
          studentName={certificateStudent.full_name}
          admissionNumber={certificateStudent.admission_number}
          onClose={() => setCertificateStudent(null)}
        />
      )}

      {/* Bulk Import Students Modal */}
      {isImportOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs">
          <div className="w-full max-w-xl bg-white rounded-2xl border border-slate-200 shadow-2xl overflow-hidden max-h-[90vh] flex flex-col">
            <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between bg-slate-50/70">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-indigo-600 text-white">
                  <Upload className="w-4 h-4" />
                </div>
                <div>
                  <h2 className="text-base font-bold text-slate-900">Bulk Import Students (CSV)</h2>
                  <p className="text-xs text-slate-500">
                    Select Academic Year, Class &amp; Section, then upload a CSV file of students.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setIsImportOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-6 overflow-y-auto space-y-5">
              <form onSubmit={handleBulkImportSubmit} className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Academic Year *
                    </label>
                    <select
                      required
                      value={importSessionId}
                      onChange={(e) => setImportSessionId(e.target.value)}
                      className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
                    >
                      <option value="">Select Year</option>
                      {academicYears.map((y) => (
                        <option key={y.id} value={y.id}>
                          {y.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Class *
                    </label>
                    <select
                      required
                      value={importClassId}
                      onChange={(e) => {
                        setImportClassId(e.target.value);
                        setImportSectionId("");
                      }}
                      className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
                    >
                      <option value="">Select Class</option>
                      {classes.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Section
                    </label>
                    <select
                      value={importSectionId}
                      onChange={(e) => setImportSectionId(e.target.value)}
                      disabled={!importClassId || filteredSectionsForImport.length === 0}
                      className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500 disabled:bg-slate-50 disabled:text-slate-400"
                    >
                      <option value="">
                        {filteredSectionsForImport.length === 0 ? "Auto / Default" : "All / Auto-assign"}
                      </option>
                      {filteredSectionsForImport.map((s) => (
                        <option key={s.id} value={s.id}>
                          Section {s.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* CSV Template Helper */}
                <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="text-xs text-slate-600">
                    <div className="font-semibold text-slate-800">Required CSV Columns</div>
                    <div className="text-[11px] text-slate-500 mt-0.5 font-mono">
                      full_name, date_of_birth (YYYY-MM-DD)
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Optional: gender, primary_contact_number, student_email, guardian_name, guardian_phone
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={handleDownloadSampleCsv}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700 shrink-0 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5 text-indigo-600" />
                    Sample CSV
                  </button>
                </div>

                {/* File Input */}
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    Upload Student CSV File *
                  </label>
                  <label className="flex flex-col items-center justify-center w-full h-28 border-2 border-dashed border-slate-300 hover:border-indigo-400 rounded-xl bg-slate-50/50 hover:bg-indigo-50/30 transition-colors cursor-pointer px-4 text-center">
                    <Upload className="w-6 h-6 text-indigo-500 mb-1.5" />
                    {importFile ? (
                      <div className="text-xs font-semibold text-indigo-700">
                        {importFile.name}{" "}
                        <span className="text-slate-500 font-normal">
                          ({(importFile.size / 1024).toFixed(1)} KB)
                        </span>
                      </div>
                    ) : (
                      <div className="text-xs text-slate-600">
                        <span className="font-semibold text-indigo-600">Click to choose CSV file</span> or drag &amp; drop
                      </div>
                    )}
                    <input
                      type="file"
                      accept=".csv,text/csv"
                      className="hidden"
                      onChange={(e) => {
                        setImportFile(e.target.files?.[0] || null);
                        setImportResult(null);
                      }}
                    />
                  </label>
                </div>

                <div className="flex items-center justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setIsImportOpen(false)}
                    className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                  >
                    Close
                  </button>
                  <button
                    type="submit"
                    disabled={importLoading || !importFile || !importSessionId || !importClassId}
                    className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold flex items-center gap-2 shadow-xs disabled:opacity-50 cursor-pointer"
                  >
                    {importLoading ? (
                      <>
                        <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                        Importing...
                      </>
                    ) : (
                      <>
                        <Upload className="w-3.5 h-3.5" />
                        Import Students
                      </>
                    )}
                  </button>
                </div>
              </form>

              {/* Import Results */}
              {importResult && (
                <div className="border-t border-slate-200 pt-4 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 text-xs font-semibold">
                      <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {importResult.imported_count} Imported
                      </span>
                      {importResult.failed_count > 0 && (
                        <span className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                          {importResult.failed_count} Failed
                        </span>
                      )}
                    </div>
                    {importResult.imported_count > 0 && (
                      <button
                        type="button"
                        onClick={handleDownloadImportedCredentials}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        Download Credentials CSV
                      </button>
                    )}
                  </div>

                  {importResult.errors.length > 0 && (
                    <div className="rounded-xl bg-rose-50 border border-rose-200 p-3 max-h-40 overflow-y-auto space-y-1.5">
                      <div className="text-xs font-bold text-rose-800">Failed Rows</div>
                      {importResult.errors.map((err, idx) => (
                        <div key={idx} className="text-[11px] text-rose-700">
                          <span className="font-mono font-semibold">Row {err.row}</span> ({err.full_name}):{" "}
                          {err.reason}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
