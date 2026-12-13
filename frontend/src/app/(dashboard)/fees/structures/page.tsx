"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  Layers,
  Plus,
  Search,
  Filter,
  CheckCircle2,
  AlertCircle,
  X,
  ArrowLeft,
  RefreshCw,
  Edit2,
  Trash2,
  Lock,
  Unlock,
  Users,
  Calendar,
  Sparkles,
  DollarSign,
  ChevronRight,
  ShieldCheck,
  Check,
  Building2,
  Send,
} from "lucide-react";
import { parseApiResponse } from "@/lib/api";

export interface FeeHeadRef {
  id: string;
  name: string;
  code: string;
  frequency_type: string;
  is_refundable: boolean;
}

export interface FeeStructureItem {
  id?: string;
  fee_head_id: string;
  fee_head_name?: string;
  fee_head_code?: string;
  amount: number | string;
  is_mandatory: boolean;
  frequency_type?: string;
  is_refundable?: boolean;
}

export interface FeeStructure {
  id: string;
  tenant_id: string;
  academic_year_id: string;
  academic_year_name?: string;
  class_id: string;
  class_name?: string;
  stream_id?: string;
  stream_name?: string;
  name: string;
  code: string;
  enrollment_type: "NEW_ADMISSION" | "EXISTING" | "TRANSFER_IN" | "RTE";
  version_number: number;
  is_locked: boolean;
  is_active: boolean;
  total_annual_amount: number | string;
  items_count: number;
  assigned_students_count: number;
  items: FeeStructureItem[];
  created_at: string;
  updated_at: string;
}

export interface AcademicYear {
  id: string;
  name: string;
  code: string;
  is_current: boolean;
}

export interface SchoolClass {
  id: string;
  name: string;
  code?: string;
}

export default function FeeStructuresPage() {
  const [structures, setStructures] = useState<FeeStructure[]>([]);
  const [academicYears, setAcademicYears] = useState<AcademicYear[]>([]);
  const [classes, setClasses] = useState<SchoolClass[]>([]);
  const [feeHeads, setFeeHeads] = useState<FeeHeadRef[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Filters
  const [activeSessionYearId, setActiveSessionYearId] = useState<string>("");
  const [selectedYear, setSelectedYear] = useState<string>("");
  const [selectedClass, setSelectedClass] = useState<string>("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "locked">("all");

  // Step 1: Registered Class Students for Fee Collection
  const [classStudents, setClassStudents] = useState<any[]>([]);
  const [loadingStudents, setLoadingStudents] = useState(false);

  // Modals
  const [isWizardOpen, setIsWizardOpen] = useState(false);
  const [editingStructure, setEditingStructure] = useState<FeeStructure | null>(null);
  const [structureToDelete, setStructureToDelete] = useState<FeeStructure | null>(null);
  const [structureToLock, setStructureToLock] = useState<FeeStructure | null>(null);
  const [structureToUnlock, setStructureToUnlock] = useState<FeeStructure | null>(null);
  const [structureToAssign, setStructureToAssign] = useState<FeeStructure | null>(null);

  // Form Wizard State
  const [formData, setFormData] = useState({
    academic_year_id: "",
    class_id: "",
    stream_id: "",
    name: "",
    code: "",
    enrollment_type: "EXISTING" as "NEW_ADMISSION" | "EXISTING" | "TRANSFER_IN" | "RTE",
    items: [] as { fee_head_id: string; amount: string; is_mandatory: boolean }[],
  });
  const [formSubmitting, setFormSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Bulk Assign State
  const [overwriteExisting, setOverwriteExisting] = useState(false);
  const [assignSubmitting, setAssignSubmitting] = useState(false);
  const [assignResult, setAssignResult] = useState<string | null>(null);
  const [assignError, setAssignError] = useState<string | null>(null);

  const [isActionPending, setIsActionPending] = useState(false);

  // 1. Initial Load of Master References
  useEffect(() => {
    async function loadMasters() {
      try {
        const [ayRes, currentAyRes, clsRes, headsRes] = await Promise.all([
          fetch("/api/v1/academic-context/years"),
          fetch("/api/v1/academic-context/current"),
          fetch("/api/v1/academic-structure/classes"),
          fetch("/api/v1/fee-heads?is_active=true"),
        ]);

        const ayJson = await parseApiResponse(ayRes);
        const currentAyJson = await parseApiResponse(currentAyRes);
        const clsJson = await parseApiResponse(clsRes);
        const headsJson = await parseApiResponse(headsRes);

        const yearsList: AcademicYear[] = ayJson.data || ayJson.items || [];
        const classesList: SchoolClass[] = clsJson.data || clsJson.items || [];
        const headsList: FeeHeadRef[] = headsJson.items || [];

        setAcademicYears(yearsList);
        setClasses(classesList);
        setFeeHeads(headsList);

        const activeYearId =
          currentAyJson?.data?.academic_year?.id ||
          yearsList.find((y) => y.is_current || (y as any).status === "ACTIVE")?.id ||
          yearsList[0]?.id ||
          "";

        if (activeYearId) {
          setActiveSessionYearId(activeYearId);
          setSelectedYear(activeYearId);
        }
      } catch (err: any) {
        console.error("Failed to load fee structures masters", err);
      }
    }
    loadMasters();
  }, []);

  // 2. Fetch Fee Structures
  const fetchStructures = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      let url = "/api/v1/fee-structures?";
      if (selectedYear) url += `academic_year_id=${encodeURIComponent(selectedYear)}&`;
      if (selectedClass) url += `class_id=${encodeURIComponent(selectedClass)}&`;
      if (search) url += `search=${encodeURIComponent(search)}&`;

      const res = await fetch(url);
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to load fee structures");
      }
      setStructures(data.items || []);
    } catch (err: any) {
      setError(err.message || "Failed to load fee structures");
    } finally {
      setLoading(false);
    }
  }, [selectedYear, selectedClass, search]);

  useEffect(() => {
    if (selectedYear || selectedClass !== undefined) {
      fetchStructures();
    }
  }, [fetchStructures, selectedYear, selectedClass]);

  // Load Registered Students for the Selected Class (Step 1)
  useEffect(() => {
    async function loadClassStudents() {
      if (!selectedClass) {
        setClassStudents([]);
        return;
      }
      setLoadingStudents(true);
      try {
        let url = `/api/v1/fee-ledgers?class_id=${encodeURIComponent(selectedClass)}`;
        if (selectedYear) {
          url += `&academic_year_id=${encodeURIComponent(selectedYear)}`;
        }
        const res = await fetch(url);
        const data = await parseApiResponse(res);
        if (res.ok) {
          setClassStudents(Array.isArray(data) ? data : data.items || []);
        } else {
          setClassStudents([]);
        }
      } catch (err) {
        console.error("Failed to load class students for fee collection", err);
        setClassStudents([]);
      } finally {
        setLoadingStudents(false);
      }
    }
    loadClassStudents();
  }, [selectedClass, selectedYear]);

  // Open Create Wizard
  const handleOpenCreate = () => {
    setEditingStructure(null);
    setFormData({
      academic_year_id: activeSessionYearId || selectedYear || (academicYears[0]?.id || ""),
      class_id: selectedClass || (classes[0]?.id || ""),
      stream_id: "",
      name: "",
      code: "",
      enrollment_type: "EXISTING",
      items:
        feeHeads.length > 0
          ? [{ fee_head_id: feeHeads[0].id, amount: "40000", is_mandatory: true }]
          : [],
    });
    setFormError(null);
    setIsWizardOpen(true);
  };

  // Open Edit Wizard
  const handleOpenEdit = (struct: FeeStructure) => {
    if (struct.is_locked) {
      setError("Locked fee structures cannot be edited. Create a new plan version instead.");
      return;
    }
    setEditingStructure(struct);
    setFormData({
      academic_year_id: struct.academic_year_id,
      class_id: struct.class_id,
      stream_id: struct.stream_id || "",
      name: struct.name,
      code: struct.code,
      enrollment_type: struct.enrollment_type,
      items: struct.items.map((it) => ({
        fee_head_id: it.fee_head_id,
        amount: String(it.amount),
        is_mandatory: it.is_mandatory,
      })),
    });
    setFormError(null);
    setIsWizardOpen(true);
  };

  // Dynamic Item Array Handlers
  const handleAddItemRow = () => {
    if (feeHeads.length === 0) return;
    const unusedHead =
      feeHeads.find((h) => !formData.items.some((it) => it.fee_head_id === h.id)) || feeHeads[0];
    setFormData({
      ...formData,
      items: [...formData.items, { fee_head_id: unusedHead.id, amount: "5000", is_mandatory: true }],
    });
  };

  const handleRemoveItemRow = (index: number) => {
    if (formData.items.length <= 1) return;
    setFormData({
      ...formData,
      items: formData.items.filter((_, i) => i !== index),
    });
  };

  const handleItemChange = (index: number, field: string, value: any) => {
    const updated = [...formData.items];
    updated[index] = { ...updated[index], [field]: value };
    setFormData({ ...formData, items: updated });
  };

  // Reactive Total Calculation
  const totalCommitment = formData.items.reduce((sum, item) => {
    const val = parseFloat(item.amount) || 0;
    return sum + val;
  }, 0);

  // Submit Fee Structure
  const handleSubmitStructure = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!formData.name.trim()) {
      setFormError("Structure plan name is required");
      return;
    }
    if (!formData.code.trim()) {
      setFormError("Unique structure code is required");
      return;
    }
    if (!formData.academic_year_id) {
      setFormError("Academic year selection is required");
      return;
    }
    if (!formData.class_id) {
      setFormError("Class selection is required");
      return;
    }
    if (formData.items.length === 0) {
      setFormError("At least one fee head must be attached");
      return;
    }

    for (let i = 0; i < formData.items.length; i++) {
      const it = formData.items[i];
      const amt = parseFloat(it.amount);
      if (isNaN(amt) || amt < 0) {
        setFormError(`Amount for head row #${i + 1} must be a non-negative number`);
        return;
      }
    }

    setFormSubmitting(true);
    try {
      const payload: any = {
        academic_year_id: formData.academic_year_id,
        class_id: formData.class_id,
        stream_id: formData.stream_id || null,
        name: formData.name.trim(),
        code: formData.code.trim().toUpperCase(),
        enrollment_type: formData.enrollment_type,
        items: formData.items.map((it) => ({
          fee_head_id: it.fee_head_id,
          amount: parseFloat(it.amount),
          is_mandatory: it.is_mandatory,
        })),
      };

      let res: Response;
      if (editingStructure) {
        res = await fetch(`/api/v1/fee-structures/${editingStructure.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      } else {
        res = await fetch("/api/v1/fee-structures", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }

      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to save fee structure");
      }

      setIsWizardOpen(false);
      setSuccessMsg(
        editingStructure
          ? `Fee Plan '${formData.name}' updated successfully!`
          : `Fee Plan '${formData.name}' published successfully!`
      );
      setTimeout(() => setSuccessMsg(null), 3000);
      fetchStructures();
    } catch (err: any) {
      setFormError(err.message || "Failed to save fee structure");
    } finally {
      setFormSubmitting(false);
    }
  };

  // Lock Structure Handler
  const handleConfirmLock = async () => {
    if (!structureToLock) return;
    setIsActionPending(true);
    try {
      const res = await fetch(`/api/v1/fee-structures/${structureToLock.id}/lock`, {
        method: "POST",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to lock structure");
      }
      setSuccessMsg(`Fee Plan '${structureToLock.name}' locked.`);
      setTimeout(() => setSuccessMsg(null), 3000);
      setStructureToLock(null);
      fetchStructures();
    } catch (err: any) {
      setError(err.message || "Lock failed");
    } finally {
      setIsActionPending(false);
    }
  };

  // Unlock Structure Handler
  const handleConfirmUnlock = async () => {
    if (!structureToUnlock) return;
    setIsActionPending(true);
    try {
      const res = await fetch(`/api/v1/fee-structures/${structureToUnlock.id}/unlock`, {
        method: "POST",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to unlock structure");
      }
      setSuccessMsg(`Fee Plan '${structureToUnlock.name}' unlocked.`);
      setTimeout(() => setSuccessMsg(null), 3000);
      setStructureToUnlock(null);
      fetchStructures();
    } catch (err: any) {
      setError(err.message || "Unlock failed");
    } finally {
      setIsActionPending(false);
    }
  };

  // Delete Structure Handler
  const handleConfirmDelete = async () => {
    if (!structureToDelete) return;
    setIsActionPending(true);
    try {
      const res = await fetch(`/api/v1/fee-structures/${structureToDelete.id}`, {
        method: "DELETE",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to delete structure");
      }
      setSuccessMsg(`Fee Plan '${structureToDelete.name}' deleted.`);
      setTimeout(() => setSuccessMsg(null), 3000);
      setStructureToDelete(null);
      fetchStructures();
    } catch (err: any) {
      setError(err.message || "Delete failed");
    } finally {
      setIsActionPending(false);
    }
  };

  // Bulk Assign Handler
  const handleRunBulkAssign = async () => {
    if (!structureToAssign) return;
    setAssignSubmitting(true);
    setAssignError(null);
    setAssignResult(null);
    try {
      const res = await fetch(`/api/v1/fee-structures/${structureToAssign.id}/bulk-assign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          overwrite_existing: overwriteExisting,
        }),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to run bulk assignment");
      }
      setAssignResult(data.message || `Assigned to ${data.assigned_count} students successfully!`);
      fetchStructures();
    } catch (err: any) {
      setAssignError(err.message || "Assignment run failed");
    } finally {
      setAssignSubmitting(false);
    }
  };

  // Filter List
  const filteredStructures = structures.filter((s) => {
    if (statusFilter === "active" && !s.is_active) return false;
    if (statusFilter === "locked" && !s.is_locked) return false;
    return true;
  });

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Breadcrumb & Navigation */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Link
            href="/fees"
            className="p-2 text-slate-500 hover:text-slate-800 hover:bg-white rounded-lg border border-transparent hover:border-slate-200 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
                Component 2
              </span>
              <span className="text-slate-300">•</span>
              <span className="text-xs font-medium text-slate-400">Class Allocation</span>
            </div>
            <h1 className="text-xl md:text-2xl font-bold text-slate-900 tracking-tight">
              Fee Structures & Cohorts
            </h1>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <Link
            href="/fees/heads"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-semibold bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 transition-colors shadow-2xs"
          >
            <span>Master Fee Heads</span>
            <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
          </Link>
          <button
            onClick={handleOpenCreate}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 transition-colors shadow-2xs"
          >
            <Plus className="w-4 h-4" />
            <span>Create Fee Structure</span>
          </button>
        </div>
      </div>

      {/* Notifications */}
      {successMsg && (
        <div className="p-3.5 bg-emerald-50 border border-emerald-200 rounded-xl flex items-center gap-3 text-emerald-800 text-xs font-medium">
          <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
          <span>{successMsg}</span>
        </div>
      )}
      {error && (
        <div className="p-3.5 bg-rose-50 border border-rose-200 rounded-xl flex items-center justify-between text-rose-800 text-xs font-medium">
          <div className="flex items-center gap-3">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="text-rose-500 hover:text-rose-700">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Quick KPI Strip */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Total Configured Plans</span>
          <div className="text-xl font-bold text-slate-900 mt-1">{structures.length}</div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Active Fee Structures</span>
          <div className="text-xl font-bold text-indigo-600 mt-1">
            {structures.filter((s) => s.is_active).length}
          </div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Locked (Immutable)</span>
          <div className="text-xl font-bold text-slate-700 mt-1">
            {structures.filter((s) => s.is_locked).length}
          </div>
        </div>
        <div className="bg-white p-4 rounded-xl border border-slate-200/80 shadow-2xs">
          <span className="text-xs text-slate-400 font-medium">Total Assigned Students</span>
          <div className="text-xl font-bold text-emerald-600 mt-1">
            {structures.reduce((acc, s) => acc + (s.assigned_students_count || 0), 0)}
          </div>
        </div>
      </div>

      {/* Filters Strip */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-2xs space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          {/* Search */}
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Search by structure name or code..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
            />
          </div>

          {/* Academic Year Selector */}
          <div>
            <select
              value={selectedYear}
              onChange={(e) => setSelectedYear(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-700"
            >
              <option value="">All Academic Years</option>
              {academicYears.map((ay) => (
                <option key={ay.id} value={ay.id}>
                  {ay.name} {ay.id === activeSessionYearId || ay.is_current ? "★ (Active)" : ""}
                </option>
              ))}
            </select>
          </div>

          {/* Class Selector */}
          <div>
            <select
              value={selectedClass}
              onChange={(e) => setSelectedClass(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-700"
            >
              <option value="">All Classes ({classes.length})</option>
              {classes.map((cls) => (
                <option key={cls.id} value={cls.id}>
                  {cls.name}
                </option>
              ))}
            </select>
          </div>

          {/* Status Filter */}
          <div className="flex items-center gap-1.5 bg-slate-50 p-1 rounded-lg border border-slate-200 text-xs">
            {(["all", "active", "locked"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setStatusFilter(s)}
                className={`flex-1 py-1 rounded capitalize font-medium transition-colors ${
                  statusFilter === s
                    ? "bg-white text-indigo-700 font-semibold shadow-2xs"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between pt-2 border-t border-slate-100 text-xs text-slate-400">
          <span>
            Showing <strong className="text-slate-700">{filteredStructures.length}</strong> of{" "}
            {structures.length} fee structures
          </span>
          <button
            onClick={fetchStructures}
            disabled={loading}
            className="p-1 text-slate-400 hover:text-slate-600 rounded transition-colors disabled:opacity-50"
            title="Refresh"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {/* Main Structures Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xs overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-slate-400 text-xs flex flex-col items-center gap-3">
            <RefreshCw className="w-5 h-5 animate-spin text-indigo-600" />
            <span>Loading class fee structures...</span>
          </div>
        ) : filteredStructures.length === 0 ? (
          <div className="p-12 text-center text-slate-400 text-xs flex flex-col items-center gap-2">
            <Layers className="w-8 h-8 text-slate-300 stroke-[1.5]" />
            <p className="font-semibold text-slate-700 text-sm">No fee structures configured</p>
            <p className="text-slate-400 max-w-sm">
              Define fee plans per class, attach fee heads, and generate student billing schedules.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50/70 border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                  <th className="py-3 px-4">Plan Name & Code</th>
                  <th className="py-3 px-4">Target Class</th>
                  <th className="py-3 px-4">Total Annual Fee</th>
                  <th className="py-3 px-4">Allocated Heads</th>
                  <th className="py-3 px-4 text-center">Assigned Students</th>
                  <th className="py-3 px-4 text-center">Lock Status</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filteredStructures.map((struct) => (
                  <tr key={struct.id} className="hover:bg-slate-50/60 transition-colors">
                    {/* Plan Name & Code */}
                    <td className="py-3 px-4">
                      <div className="font-semibold text-slate-900">{struct.name}</div>
                      <div className="font-mono text-[11px] text-indigo-600 font-medium">
                        {struct.code}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        {struct.academic_year_name || "Academic Year"}
                      </div>
                    </td>

                    {/* Target Class */}
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100">
                        <Building2 className="w-3 h-3 text-indigo-500" />
                        {struct.class_name || "General"}
                        {struct.stream_name ? ` • ${struct.stream_name}` : ""}
                      </span>
                    </td>

                    {/* Total Annual Fee */}
                    <td className="py-3 px-4">
                      <div className="font-bold text-slate-900 text-sm">
                        ₹{Number(struct.total_annual_amount || 0).toLocaleString("en-IN")}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        Annual Net Commitment
                      </div>
                    </td>

                    {/* Allocated Heads */}
                    <td className="py-3 px-4">
                      <div className="flex flex-wrap gap-1 max-w-xs">
                        {struct.items.slice(0, 3).map((it) => (
                          <span
                            key={it.id || it.fee_head_id}
                            className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px] font-medium"
                          >
                            {it.fee_head_code}: ₹{Number(it.amount).toLocaleString("en-IN")}
                          </span>
                        ))}
                        {struct.items.length > 3 && (
                          <span className="px-1 py-0.5 rounded bg-slate-200 text-slate-600 text-[10px] font-semibold">
                            +{struct.items.length - 3} more
                          </span>
                        )}
                      </div>
                    </td>

                    {/* Assigned Students */}
                    <td className="py-3 px-4 text-center">
                      <button
                        onClick={() => {
                          setStructureToAssign(struct);
                          setAssignResult(null);
                          setAssignError(null);
                        }}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100 transition-colors"
                        title="Click to assign or review student enrollments"
                      >
                        <Users className="w-3 h-3 text-emerald-600" />
                        <span>{struct.assigned_students_count} Students</span>
                      </button>
                    </td>

                    {/* Lock Status */}
                    <td className="py-3 px-4 text-center">
                      {struct.is_locked ? (
                        <button
                          onClick={() => setStructureToUnlock(struct)}
                          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700 border border-slate-200 hover:bg-amber-50 hover:text-amber-700 hover:border-amber-300 transition-colors cursor-pointer"
                          title="Click to unlock structure"
                        >
                          <Lock className="w-3 h-3 text-slate-500" />
                          Locked
                        </button>
                      ) : (
                        <button
                          onClick={() => setStructureToLock(struct)}
                          className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-700 border border-amber-200 hover:bg-amber-100 transition-colors cursor-pointer"
                          title="Click to lock structure"
                        >
                          <Unlock className="w-3 h-3 text-amber-500" />
                          Editable
                        </button>
                      )}
                    </td>

                    {/* Actions */}
                    <td className="py-3 px-4 text-right">
                      <div className="flex items-center justify-end gap-1">
                        {struct.is_locked ? (
                          <button
                            onClick={() => setStructureToUnlock(struct)}
                            className="p-1.5 text-slate-400 hover:text-amber-600 hover:bg-amber-50 rounded-lg transition-colors"
                            title="Unlock Plan"
                          >
                            <Unlock className="w-3.5 h-3.5" />
                          </button>
                        ) : (
                          <button
                            onClick={() => setStructureToLock(struct)}
                            className="p-1.5 text-slate-400 hover:text-slate-700 hover:bg-slate-100 rounded-lg transition-colors"
                            title="Lock Plan"
                          >
                            <Lock className="w-3.5 h-3.5" />
                          </button>
                        )}
                        <button
                          onClick={() => {
                            setStructureToAssign(struct);
                            setAssignResult(null);
                            setAssignError(null);
                          }}
                          className="p-1.5 text-slate-400 hover:text-emerald-600 hover:bg-emerald-50 rounded-lg transition-colors"
                          title="Bulk Assign to Cohort"
                        >
                          <Users className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => handleOpenEdit(struct)}
                          disabled={struct.is_locked}
                          className={`p-1.5 rounded-lg transition-colors ${
                            struct.is_locked
                              ? "text-slate-300 cursor-not-allowed"
                              : "text-slate-400 hover:text-indigo-600 hover:bg-indigo-50"
                          }`}
                          title={struct.is_locked ? "Locked structure cannot be edited" : "Edit Plan"}
                        >
                          <Edit2 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => setStructureToDelete(struct)}
                          disabled={struct.is_locked || struct.assigned_students_count > 0}
                          className={`p-1.5 rounded-lg transition-colors ${
                            struct.is_locked || struct.assigned_students_count > 0
                              ? "text-slate-300 cursor-not-allowed"
                              : "text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                          }`}
                          title={
                            struct.is_locked
                              ? "Cannot delete locked plan"
                              : struct.assigned_students_count > 0
                              ? "Cannot delete plan with assigned students"
                              : "Delete Plan"
                          }
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Step 1: Registered Students for Fee Collection in Selected Class */}
      {selectedClass && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-2xs overflow-hidden space-y-4 p-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-emerald-600">
                  Step 1 • Student Filtering
                </span>
                <span className="text-slate-300">•</span>
                <span className="text-xs font-medium text-slate-500">
                  {classes.find((c) => c.id === selectedClass)?.name || "Selected Class"}
                </span>
              </div>
              <h2 className="text-base font-bold text-slate-900 mt-0.5">
                Registered Students for Fee Collection
              </h2>
              <p className="text-xs text-slate-400">
                Automated ledgers generated from class enrollment and class fee structure
              </p>
            </div>

            <div className="flex items-center gap-2">
              <Link
                href={`/fees/schedules?class_id=${encodeURIComponent(selectedClass)}`}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition-colors border border-indigo-200/60"
              >
                <span>Open in Ledgers</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </Link>
            </div>
          </div>

          {loadingStudents ? (
            <div className="py-8 text-center text-slate-400 text-xs flex flex-col items-center gap-2">
              <RefreshCw className="w-4 h-4 animate-spin text-indigo-600" />
              <span>Loading enrolled students and fee obligations...</span>
            </div>
          ) : classStudents.length === 0 ? (
            <div className="py-8 text-center text-slate-400 text-xs flex flex-col items-center gap-1.5">
              <Users className="w-6 h-6 text-slate-300" />
              <p className="font-semibold text-slate-700">No students registered in this class</p>
              <p className="text-slate-400">
                Admit or enroll students into this class to automatically populate their fee ledgers.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-100 bg-slate-50/75 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                    <th className="py-2.5 px-3">Student Name</th>
                    <th className="py-2.5 px-3">Admission No</th>
                    <th className="py-2.5 px-3">Parent & Contact</th>
                    <th className="py-2.5 px-3 text-right">Total Fee</th>
                    <th className="py-2.5 px-3 text-right">Paid</th>
                    <th className="py-2.5 px-3 text-right">Balance Due</th>
                    <th className="py-2.5 px-3 text-center">Status</th>
                    <th className="py-2.5 px-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {classStudents.map((st) => (
                    <tr key={st.id} className="hover:bg-slate-50/60 transition-colors">
                      <td className="py-2.5 px-3 font-semibold text-slate-900">
                        {st.student_name}
                      </td>
                      <td className="py-2.5 px-3 text-slate-500 font-mono text-[11px]">
                        {st.admission_number || "—"}
                      </td>
                      <td className="py-2.5 px-3 text-slate-600">
                        <div>{st.parent_name || "—"}</div>
                        <div className="text-[11px] text-slate-400">{st.parent_phone || "—"}</div>
                      </td>
                      <td className="py-2.5 px-3 text-right font-medium text-slate-700">
                        ₹{Number(st.total_amount || 0).toLocaleString("en-IN")}
                      </td>
                      <td className="py-2.5 px-3 text-right font-semibold text-emerald-600">
                        ₹{Number(st.paid_amount || 0).toLocaleString("en-IN")}
                      </td>
                      <td className="py-2.5 px-3 text-right font-bold text-rose-600">
                        ₹{Number(st.balance_amount || 0).toLocaleString("en-IN")}
                      </td>
                      <td className="py-2.5 px-3 text-center">
                        <span
                          className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            st.status === "PAID"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : st.status === "PARTIALLY_PAID"
                              ? "bg-amber-50 text-amber-700 border border-amber-200"
                              : "bg-rose-50 text-rose-700 border border-rose-200"
                          }`}
                        >
                          {st.status === "PAID"
                            ? "Fully Paid"
                            : st.status === "PARTIALLY_PAID"
                            ? "Partially Paid"
                            : "Unpaid"}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          {Number(st.balance_amount) > 0 && (
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  const res = await fetch(`/api/v1/fee-ledgers/${st.id}/send-reminder`, {
                                    method: "POST",
                                  });
                                  const d = await parseApiResponse(res);
                                  if (res.ok) {
                                    setSuccessMsg(
                                      d.already_reminded
                                        ? "A reminder was already recorded for this ledger today."
                                        : "Simulated SMS reminder recorded."
                                    );
                                    setTimeout(() => setSuccessMsg(null), 4000);
                                  } else {
                                    setError(d?.detail || "Could not record the fee reminder.");
                                  }
                                } catch (e) {
                                  setError(e instanceof Error ? e.message : "Could not record the fee reminder.");
                                }
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition-colors border border-indigo-200"
                              title="Simulate an SMS reminder"
                            >
                              <Send className="w-3 h-3" />
                              <span>Remind</span>
                            </button>
                          )}
                          <Link
                            href={`/fees/schedules?class_id=${encodeURIComponent(
                              selectedClass
                            )}&search=${encodeURIComponent(st.admission_number || st.student_name)}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-[11px] font-semibold bg-emerald-600 text-white hover:bg-emerald-700 transition-colors shadow-2xs"
                          >
                            <span>Collect Fee</span>
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* --- Wizard Modal: Create / Edit Fee Structure --- */}
      {isWizardOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl border border-slate-200 space-y-5 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {editingStructure ? "Edit Fee Structure" : "New Fee Structure & Cohort Allocation"}
                </h3>
                <p className="text-xs text-slate-400">
                  Assemble class billing obligations by attaching individual fee heads
                </p>
              </div>
              <button
                onClick={() => setIsWizardOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {formError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleSubmitStructure} className="space-y-4 text-xs">
              {/* Cohort Scope */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Academic Year <span className="text-rose-500">*</span>
                  </label>
                  <select
                    value={formData.academic_year_id}
                    onChange={(e) => setFormData({ ...formData, academic_year_id: e.target.value })}
                    required
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 focus:bg-white"
                  >
                    <option value="">Select Academic Year...</option>
                    {academicYears.map((ay) => (
                      <option key={ay.id} value={ay.id}>
                        {ay.name} {ay.id === activeSessionYearId || ay.is_current ? "★ (Active Session)" : ""}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Target Class <span className="text-rose-500">*</span>
                  </label>
                  <select
                    value={formData.class_id}
                    onChange={(e) => setFormData({ ...formData, class_id: e.target.value })}
                    required
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 focus:bg-white"
                  >
                    <option value="">Select Class...</option>
                    {classes.map((cls) => (
                      <option key={cls.id} value={cls.id}>
                        {cls.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Name & Code */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Plan Display Name <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Grade 10 Standard Annual Plan"
                    value={formData.name}
                    onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Unique Plan Code <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. G10_STD_2026"
                    value={formData.code}
                    onChange={(e) =>
                      setFormData({
                        ...formData,
                        code: e.target.value.toUpperCase().replace(/\s+/g, "_"),
                      })
                    }
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono text-slate-800"
                  />
                </div>
              </div>

              {/* Attached Fee Heads Matrix */}
              <div className="pt-3 border-t border-slate-100 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <h4 className="font-bold text-slate-900">Attach Fee Heads & Amounts</h4>
                    <p className="text-[11px] text-slate-400">
                      Configure base annual amounts per fee catalog item
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={handleAddItemRow}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 transition-colors"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Add Head</span>
                  </button>
                </div>

                <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                  {formData.items.map((it, idx) => (
                    <div
                      key={idx}
                      className="p-3 bg-slate-50 rounded-xl border border-slate-200/80 flex items-center gap-3"
                    >
                      {/* Head Select */}
                      <div className="flex-1">
                        <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">
                          Fee Head
                        </label>
                        <select
                          value={it.fee_head_id}
                          onChange={(e) => handleItemChange(idx, "fee_head_id", e.target.value)}
                          className="w-full px-2.5 py-1.5 bg-white border border-slate-200 rounded-lg text-slate-800 text-xs"
                        >
                          {feeHeads.map((h) => (
                            <option key={h.id} value={h.id}>
                              {h.name} ({h.code})
                            </option>
                          ))}
                        </select>
                      </div>

                      {/* Amount */}
                      <div className="w-36">
                        <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">
                          Base Amount (₹)
                        </label>
                        <div className="relative">
                          <span className="absolute left-2.5 top-1.5 text-slate-400">₹</span>
                          <input
                            type="number"
                            min="0"
                            step="100"
                            required
                            value={it.amount}
                            onChange={(e) => handleItemChange(idx, "amount", e.target.value)}
                            className="w-full pl-6 pr-2 py-1.5 bg-white border border-slate-200 rounded-lg text-slate-800 font-semibold text-xs"
                          />
                        </div>
                      </div>

                      {/* Mandatory Toggle */}
                      <div className="w-24 text-center">
                        <label className="block text-[10px] font-semibold text-slate-500 mb-1">
                          Mandatory
                        </label>
                        <input
                          type="checkbox"
                          checked={it.is_mandatory}
                          onChange={(e) => handleItemChange(idx, "is_mandatory", e.target.checked)}
                          className="w-4 h-4 text-indigo-600 rounded border-slate-300"
                        />
                      </div>

                      {/* Remove Row */}
                      <div className="pt-3">
                        <button
                          type="button"
                          onClick={() => handleRemoveItemRow(idx)}
                          disabled={formData.items.length <= 1}
                          className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors disabled:opacity-30"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                {/* Live Total Banner */}
                <div className="p-3.5 bg-indigo-50/70 border border-indigo-100 rounded-xl flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-indigo-600" />
                    <span className="font-medium text-indigo-900">
                      Calculated Annual Total Commitment:
                    </span>
                  </div>
                  <div className="text-base font-bold text-indigo-700">
                    ₹{totalCommitment.toLocaleString("en-IN")}
                  </div>
                </div>
              </div>

              {/* Form Buttons */}
              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsWizardOpen(false)}
                  className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={formSubmitting}
                  className="px-5 py-2 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 transition-colors disabled:opacity-50"
                >
                  {formSubmitting
                    ? "Publishing..."
                    : editingStructure
                    ? "Update Plan"
                    : "Publish Structure"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* --- Modal: Bulk Assign to Students --- */}
      {structureToAssign && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-emerald-50 text-emerald-600 rounded-xl border border-emerald-100">
                <Users className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Assign Fee Plan to Cohort</h3>
                <p className="text-xs text-slate-400">
                  Bulk instantiate student fee ledger assignments
                </p>
              </div>
            </div>

            <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1.5">
              <div className="flex justify-between">
                <span className="text-slate-500">Target Plan:</span>
                <span className="font-bold text-slate-900">{structureToAssign.name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Target Class:</span>
                <span className="font-semibold text-slate-800">
                  {structureToAssign.class_name}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Annual Fee Amount:</span>
                <span className="font-bold text-indigo-600">
                  ₹{Number(structureToAssign.total_annual_amount).toLocaleString("en-IN")}
                </span>
              </div>
            </div>

            {assignResult && (
              <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-800 text-xs font-medium flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                <span>{assignResult}</span>
              </div>
            )}
            {assignError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
                <span>{assignError}</span>
              </div>
            )}

            <div className="flex items-center gap-2 p-2 text-xs">
              <input
                type="checkbox"
                id="overwrite_box"
                checked={overwriteExisting}
                onChange={(e) => setOverwriteExisting(e.target.checked)}
                className="w-4 h-4 text-indigo-600 rounded border-slate-300"
              />
              <label htmlFor="overwrite_box" className="text-slate-700 cursor-pointer">
                Overwrite students already assigned to another plan in this class
              </label>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 text-xs">
              <button
                type="button"
                onClick={() => setStructureToAssign(null)}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium"
              >
                Close
              </button>
              <button
                type="button"
                onClick={handleRunBulkAssign}
                disabled={assignSubmitting}
                className="px-5 py-2 rounded-lg bg-emerald-600 text-white font-semibold hover:bg-emerald-700 transition-colors disabled:opacity-50"
              >
                {assignSubmitting ? "Assigning..." : "Run Assignment"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- Modal: Confirm Lock --- */}
      {structureToLock && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-amber-50 text-amber-600 rounded-xl border border-amber-100">
                <Lock className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Lock Fee Structure</h3>
                <p className="text-xs text-slate-400">Enforce financial immutability</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to lock{" "}
              <strong className="text-slate-900 font-semibold">{structureToLock.name}</strong>?
              Once locked, amounts and heads cannot be altered to preserve audit compliance.
            </p>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 text-xs">
              <button
                type="button"
                onClick={() => setStructureToLock(null)}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmLock}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg bg-amber-600 text-white font-semibold hover:bg-amber-700 transition-colors disabled:opacity-50"
              >
                {isActionPending ? "Locking..." : "Lock Structure"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- Modal: Confirm Unlock --- */}
      {structureToUnlock && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-indigo-50 text-indigo-600 rounded-xl border border-indigo-100">
                <Unlock className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Unlock Fee Structure</h3>
                <p className="text-xs text-slate-400">Re-enable editing and modifications</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to unlock{" "}
              <strong className="text-slate-900 font-semibold">{structureToUnlock.name}</strong>?
              This will re-enable editing, line-item adjustments, and deletion for this plan.
            </p>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 text-xs">
              <button
                type="button"
                onClick={() => setStructureToUnlock(null)}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmUnlock}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 transition-colors disabled:opacity-50"
              >
                {isActionPending ? "Unlocking..." : "Unlock Structure"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- Modal: Confirm Delete Structure --- */}
      {structureToDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-rose-50 text-rose-600 rounded-xl border border-rose-100">
                <Trash2 className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Delete Fee Structure</h3>
                <p className="text-xs text-slate-400">Irreversible configuration deletion</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to permanently delete{" "}
              <strong className="text-slate-900 font-semibold">{structureToDelete.name}</strong>?
              This will remove all associated line items.
            </p>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 text-xs">
              <button
                type="button"
                onClick={() => setStructureToDelete(null)}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDelete}
                disabled={isActionPending}
                className="px-4 py-2 rounded-lg bg-rose-600 text-white font-semibold hover:bg-rose-700 transition-colors disabled:opacity-50"
              >
                {isActionPending ? "Deleting..." : "Delete Permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
