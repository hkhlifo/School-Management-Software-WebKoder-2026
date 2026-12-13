"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  Tags,
  Plus,
  Search,
  Filter,
  CheckCircle2,
  AlertCircle,
  X,
  Layers,
  ArrowLeft,
  RefreshCw,
  Edit2,
  Trash2,
  ShieldAlert,
  Check,
  Building2,
  Sparkles,
} from "lucide-react";
import { parseApiResponse } from "@/lib/api";

export interface FeeCategory {
  id: string;
  tenant_id: string;
  name: string;
  code: string;
  description?: string;
  is_active: boolean;
  heads_count: number;
}

export interface FeeHead {
  id: string;
  tenant_id: string;
  category_id: string;
  category_name?: string;
  category_code?: string;
  name: string;
  code: string;
  frequency_type: "ONE_TIME" | "RECURRING" | "OPTIONAL";
  is_refundable: boolean;
  is_taxable: boolean;
  hsn_sac_code?: string;
  gst_rate_pct: number | string;
  ledger_account_code: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export default function FeeHeadsPage() {
  const [heads, setHeheads] = useState<FeeHead[]>([]);
  const [categories, setCategories] = useState<FeeCategory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Filters
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [frequencyFilter, setFrequencyFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");

  // Modals
  const [isHeadModalOpen, setIsHeadModalOpen] = useState(false);
  const [isCatModalOpen, setIsCatModalOpen] = useState(false);
  const [editingHead, setEditingHead] = useState<FeeHead | null>(null);
  const [headToDelete, setHeadToDelete] = useState<FeeHead | null>(null);
  const [catToDelete, setCatToDelete] = useState<FeeCategory | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  // Form State - Fee Head
  const [headFormData, setHeadFormData] = useState({
    category_id: "",
    name: "",
    code: "",
    frequency_type: "RECURRING" as "ONE_TIME" | "RECURRING" | "OPTIONAL",
    is_refundable: false,
    is_taxable: false,
    hsn_sac_code: "999293",
    gst_rate_pct: "0.00",
    ledger_account_code: "INC_FEES_TUIT",
    is_active: true,
  });
  const [formSubmitting, setFormSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Form State - Category
  const [catFormData, setCatFormData] = useState({
    name: "",
    code: "",
    description: "",
    is_active: true,
  });
  const [catSubmitting, setCatSubmitting] = useState(false);
  const [catError, setCatError] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [catsRes, headsRes] = await Promise.all([
        fetch("/api/v1/fee-categories"),
        fetch("/api/v1/fee-heads"),
      ]);

      const catsJson = await parseApiResponse(catsRes);
      const headsJson = await parseApiResponse(headsRes);

      if (!catsRes.ok) {
        throw new Error(catsJson.detail || "Failed to load fee categories");
      }
      if (!headsRes.ok) {
        throw new Error(headsJson.detail || "Failed to load fee heads");
      }

      setCategories(catsJson.items || []);
      setHeheads(headsJson.items || []);
    } catch (err: any) {
      setError(err.message || "Failed to connect to fee service");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const handleOpenCreateHead = () => {
    setEditingHead(null);
    setHeadFormData({
      category_id: categories.length > 0 ? categories[0].id : "",
      name: "",
      code: "",
      frequency_type: "RECURRING",
      is_refundable: false,
      is_taxable: false,
      hsn_sac_code: "999293",
      gst_rate_pct: "0.00",
      ledger_account_code: "INC_FEES_GEN",
      is_active: true,
    });
    setFormError(null);
    setIsHeadModalOpen(true);
  };

  const handleOpenEditHead = (head: FeeHead) => {
    setEditingHead(head);
    setHeadFormData({
      category_id: head.category_id,
      name: head.name,
      code: head.code,
      frequency_type: head.frequency_type,
      is_refundable: head.is_refundable,
      is_taxable: head.is_taxable,
      hsn_sac_code: head.hsn_sac_code || "",
      gst_rate_pct: String(head.gst_rate_pct || "0.00"),
      ledger_account_code: head.ledger_account_code,
      is_active: head.is_active,
    });
    setFormError(null);
    setIsHeadModalOpen(true);
  };

  const handleToggleStatus = async (head: FeeHead) => {
    try {
      const nextStatus = !head.is_active;
      const res = await fetch(`/api/v1/fee-heads/${head.id}/status?is_active=${nextStatus}`, {
        method: "PATCH",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Could not update status");
      }
      setHeheads((prev) =>
        prev.map((h) => (h.id === head.id ? { ...h, is_active: nextStatus } : h))
      );
      setSuccessMsg(`Fee Head '${head.name}' marked ${nextStatus ? "Active" : "Inactive"}`);
      setTimeout(() => setSuccessMsg(null), 3000);
    } catch (err: any) {
      setError(err.message || "Status toggle failed");
    }
  };

  const handleConfirmDeleteHead = async () => {
    if (!headToDelete) return;
    setIsDeleting(true);
    try {
      const res = await fetch(`/api/v1/fee-heads/${headToDelete.id}`, {
        method: "DELETE",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to delete fee head");
      }
      setHeheads((prev) => prev.filter((h) => h.id !== headToDelete.id));
      setSuccessMsg(`Fee Head '${headToDelete.name}' deleted successfully`);
      setTimeout(() => setSuccessMsg(null), 3000);
      setHeadToDelete(null);
      fetchData();
    } catch (err: any) {
      setError(err.message || "Failed to delete fee head");
    } finally {
      setIsDeleting(false);
    }
  };

  const handleConfirmDeleteCat = async () => {
    if (!catToDelete) return;
    setIsDeleting(true);
    setCatError(null);
    try {
      const res = await fetch(`/api/v1/fee-categories/${catToDelete.id}`, {
        method: "DELETE",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(data.detail || "Failed to delete category");
      }
      setCategories((prev) => prev.filter((c) => c.id !== catToDelete.id));
      setSuccessMsg(`Category '${catToDelete.name}' deleted successfully`);
      setTimeout(() => setSuccessMsg(null), 3000);
      setCatToDelete(null);
      fetchData();
    } catch (err: any) {
      setCatError(err.message || "Failed to delete category");
    } finally {
      setIsDeleting(false);
    }
  };

  const handleSubmitHead = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!headFormData.name.trim()) {
      setFormError("Fee Head name is required");
      return;
    }
    if (!headFormData.code.trim()) {
      setFormError("Fee Head code is required");
      return;
    }
    if (!headFormData.category_id) {
      setFormError("Category selection is required");
      return;
    }

    setFormSubmitting(true);
    try {
      const payload: any = {
        category_id: headFormData.category_id,
        name: headFormData.name.trim(),
        code: headFormData.code.trim().toUpperCase(),
        frequency_type: headFormData.frequency_type,
        is_refundable: headFormData.is_refundable,
        is_taxable: false,
        hsn_sac_code: null,
        gst_rate_pct: 0,
        ledger_account_code: headFormData.ledger_account_code.trim(),
        is_active: headFormData.is_active,
      };

      let res: Response;
      if (editingHead) {
        res = await fetch(`/api/v1/fee-heads/${editingHead.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      } else {
        res = await fetch("/api/v1/fee-heads", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }

      const resData = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(resData.detail || "Failed to save fee head");
      }

      setIsHeadModalOpen(false);
      setSuccessMsg(
        editingHead
          ? `Fee Head '${headFormData.name}' updated successfully!`
          : `Fee Head '${headFormData.name}' created successfully!`
      );
      setTimeout(() => setSuccessMsg(null), 3000);
      fetchData();
    } catch (err: any) {
      setFormError(err.message || "Failed to submit fee head");
    } finally {
      setFormSubmitting(false);
    }
  };

  const handleCreateCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    setCatError(null);

    if (!catFormData.name.trim()) {
      setCatError("Category name is required");
      return;
    }
    if (!catFormData.code.trim()) {
      setCatError("Category code is required");
      return;
    }

    setCatSubmitting(true);
    try {
      const payload = {
        name: catFormData.name.trim(),
        code: catFormData.code.trim().toUpperCase(),
        description: catFormData.description.trim() || undefined,
        is_active: catFormData.is_active,
      };

      const res = await fetch("/api/v1/fee-categories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const resData = await parseApiResponse(res);
      if (!res.ok) {
        throw new Error(resData.detail || "Failed to create category");
      }

      setCatFormData({ name: "", code: "", description: "", is_active: true });
      setSuccessMsg(`Category '${payload.name}' created successfully!`);
      setTimeout(() => setSuccessMsg(null), 3000);
      fetchData();
    } catch (err: any) {
      setCatError(err.message || "Failed to create category");
    } finally {
      setCatSubmitting(false);
    }
  };

  // Filtered Heads
  const filteredHeads = heads.filter((h) => {
    const matchesSearch =
      !search ||
      h.name.toLowerCase().includes(search.toLowerCase()) ||
      h.code.toLowerCase().includes(search.toLowerCase()) ||
      h.ledger_account_code.toLowerCase().includes(search.toLowerCase());

    const matchesCategory = !categoryFilter || h.category_id === categoryFilter;
    const matchesFrequency = !frequencyFilter || h.frequency_type === frequencyFilter;
    const matchesStatus =
      statusFilter === "all" ||
      (statusFilter === "active" && h.is_active) ||
      (statusFilter === "inactive" && !h.is_active);

    return matchesSearch && matchesCategory && matchesFrequency && matchesStatus;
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
                Component 1
              </span>
              <span className="text-slate-300">•</span>
              <span className="text-xs font-medium text-slate-400">Master Catalog</span>
            </div>
            <h1 className="text-xl md:text-2xl font-bold text-slate-900 tracking-tight">
              Fee Heads & Category Catalog
            </h1>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            onClick={() => setIsCatModalOpen(true)}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-semibold bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 transition-colors shadow-2xs"
          >
            <Layers className="w-3.5 h-3.5 text-slate-500" />
            <span>Manage Categories</span>
          </button>
          <button
            onClick={handleOpenCreateHead}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 transition-colors shadow-2xs"
          >
            <Plus className="w-4 h-4" />
            <span>New Fee Head</span>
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

      {/* Filters Strip */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-2xs space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          {/* Search */}
          <div className="md:col-span-2 relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              placeholder="Search by head name, code, or GL ledger..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 focus:bg-white transition-all text-slate-800 placeholder-slate-400"
            />
          </div>

          {/* Category Filter */}
          <div>
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-700"
            >
              <option value="">All Categories ({categories.length})</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.code})
                </option>
              ))}
            </select>
          </div>

          {/* Frequency Filter */}
          <div>
            <select
              value={frequencyFilter}
              onChange={(e) => setFrequencyFilter(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-700"
            >
              <option value="">All Frequencies</option>
              <option value="RECURRING">Recurring (Tuition/Transport)</option>
              <option value="ONE_TIME">One-Time (Admission/Deposit)</option>
              <option value="OPTIONAL">Optional (Clubs/Hostel)</option>
            </select>
          </div>
        </div>

        <div className="flex items-center justify-between pt-2 border-t border-slate-100 text-xs">
          <div className="flex items-center gap-2 text-slate-500">
            <span>Status:</span>
            {(["all", "active", "inactive"] as const).map((s) => (
              <button
                key={s}
                onClick={() => setStatusFilter(s)}
                className={`px-2.5 py-1 rounded-md capitalize font-medium transition-colors ${
                  statusFilter === s
                    ? "bg-indigo-50 text-indigo-700 font-semibold"
                    : "text-slate-600 hover:bg-slate-100"
                }`}
              >
                {s}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-3">
            <span className="text-slate-400">
              Showing <strong className="text-slate-700">{filteredHeads.length}</strong> of {heads.length} heads
            </span>
            <button
              onClick={fetchData}
              disabled={loading}
              className="p-1 text-slate-400 hover:text-slate-600 rounded transition-colors disabled:opacity-50"
              title="Refresh"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>
      </div>

      {/* Main Data Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xs overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-slate-400 text-xs flex flex-col items-center gap-3">
            <RefreshCw className="w-5 h-5 animate-spin text-indigo-600" />
            <span>Loading master fee heads...</span>
          </div>
        ) : filteredHeads.length === 0 ? (
          <div className="p-12 text-center text-slate-400 text-xs flex flex-col items-center gap-2">
            <Tags className="w-8 h-8 text-slate-300 stroke-[1.5]" />
            <p className="font-semibold text-slate-700 text-sm">No fee heads found</p>
            <p className="text-slate-400 max-w-sm">
              Adjust your search filters or click "New Fee Head" to create your first billing head.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50/70 border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
                  <th className="py-3 px-4">Head Name & Code</th>
                  <th className="py-3 px-4">Category</th>
                  <th className="py-3 px-4">Frequency</th>
                  <th className="py-3 px-4">Refundable</th>
                  <th className="py-3 px-4">GL Account Code</th>
                  <th className="py-3 px-4 text-center">Status</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filteredHeads.map((head) => (
                  <tr key={head.id} className="hover:bg-slate-50/60 transition-colors">
                    {/* Head Name & Code */}
                    <td className="py-3 px-4">
                      <div className="font-semibold text-slate-900">{head.name}</div>
                      <div className="font-mono text-[11px] text-indigo-600 font-medium">
                        {head.code}
                      </div>
                    </td>

                    {/* Category */}
                    <td className="py-3 px-4">
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-medium bg-slate-100 text-slate-700">
                        <Layers className="w-3 h-3 text-slate-500" />
                        {head.category_name || head.category_code || "Uncategorized"}
                      </span>
                    </td>

                    {/* Frequency */}
                    <td className="py-3 px-4">
                      {head.frequency_type === "RECURRING" && (
                        <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                          Recurring
                        </span>
                      )}
                      {head.frequency_type === "ONE_TIME" && (
                        <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-purple-50 text-purple-700 border border-purple-200">
                          One-Time
                        </span>
                      )}
                      {head.frequency_type === "OPTIONAL" && (
                        <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
                          Optional
                        </span>
                      )}
                    </td>

                    {/* Refundable */}
                    <td className="py-3 px-4">
                      {head.is_refundable ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                          <ShieldAlert className="w-3 h-3 text-amber-600" />
                          Caution Money
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">Non-Refundable</span>
                      )}
                    </td>

                    {/* GL Account Code */}
                    <td className="py-3 px-4 font-mono text-[11px] text-slate-600">
                      {head.ledger_account_code}
                    </td>

                    {/* Status Toggle */}
                    <td className="py-3 px-4 text-center">
                      <button
                        onClick={() => handleToggleStatus(head)}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold transition-all ${
                          head.is_active
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100"
                            : "bg-slate-100 text-slate-500 border border-slate-200 hover:bg-slate-200"
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            head.is_active ? "bg-emerald-500 animate-pulse" : "bg-slate-400"
                          }`}
                        />
                        {head.is_active ? "Active" : "Disabled"}
                      </button>
                    </td>

                    {/* Actions */}
                    <td className="py-3 px-4 text-right">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={() => handleOpenEditHead(head)}
                          className="p-1.5 text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 rounded-lg transition-colors"
                          title="Edit Head"
                        >
                          <Edit2 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          onClick={() => {
                            setError(null);
                            setHeadToDelete(head);
                          }}
                          className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors"
                          title="Delete Fee Head"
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

      {/* --- Modal: Fee Head Create / Edit --- */}
      {isHeadModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl border border-slate-200 space-y-5">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {editingHead ? "Edit Fee Head" : "New Master Fee Head"}
                </h3>
                <p className="text-xs text-slate-400">
                  Configure billing head properties and chart of accounts mapping
                </p>
              </div>
              <button
                onClick={() => setIsHeadModalOpen(false)}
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

            <form onSubmit={handleSubmitHead} className="space-y-4 text-xs">
              {/* Category */}
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Fee Category <span className="text-rose-500">*</span>
                </label>
                <select
                  value={headFormData.category_id}
                  onChange={(e) =>
                    setHeadFormData({ ...headFormData, category_id: e.target.value })
                  }
                  required
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
                >
                  <option value="">Select category...</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.code})
                    </option>
                  ))}
                </select>
              </div>

              {/* Name & Code */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    Head Name <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Composite Tuition Fee"
                    value={headFormData.name}
                    onChange={(e) =>
                      setHeadFormData({ ...headFormData, name: e.target.value })
                    }
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 text-slate-800"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">
                    System Code <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    disabled={!!editingHead}
                    placeholder="e.g. TUIT_COMP"
                    value={headFormData.code}
                    onChange={(e) =>
                      setHeadFormData({
                        ...headFormData,
                        code: e.target.value.toUpperCase().replace(/\s+/g, "_"),
                      })
                    }
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg focus:outline-hidden focus:ring-1 focus:ring-indigo-500 font-mono text-slate-800 disabled:opacity-60"
                  />
                </div>
              </div>

              {/* Frequency */}
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Billing Frequency
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {(["RECURRING", "ONE_TIME", "OPTIONAL"] as const).map((freq) => (
                    <button
                      type="button"
                      key={freq}
                      onClick={() =>
                        setHeadFormData({ ...headFormData, frequency_type: freq })
                      }
                      className={`py-2 px-3 rounded-lg border text-center font-medium transition-all ${
                        headFormData.frequency_type === freq
                          ? "bg-indigo-50 border-indigo-300 text-indigo-700 font-semibold shadow-2xs"
                          : "border-slate-200 text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {freq === "RECURRING" && "Recurring"}
                      {freq === "ONE_TIME" && "One-Time"}
                      {freq === "OPTIONAL" && "Optional"}
                    </button>
                  ))}
                </div>
              </div>

              {/* Refundable (Caution Money) */}
              <div className="flex items-center justify-between p-3 bg-slate-50 rounded-xl border border-slate-200/80">
                <div>
                  <span className="font-semibold text-slate-800 block">
                    Refundable Caution Deposit
                  </span>
                  <span className="text-[11px] text-slate-500">
                    Marks this amount as a current balance-sheet liability rather than recognized income.
                  </span>
                </div>
                <input
                  type="checkbox"
                  checked={headFormData.is_refundable}
                  onChange={(e) =>
                    setHeadFormData({
                      ...headFormData,
                      is_refundable: e.target.checked,
                      ledger_account_code: e.target.checked
                        ? "LIAB_CAUTION_DEP"
                        : headFormData.ledger_account_code,
                    })
                  }
                  className="w-4 h-4 text-indigo-600 rounded border-slate-300 focus:ring-indigo-500"
                />
              </div>

              {/* GL Ledger Account */}
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  General Ledger (GL) Account Code <span className="text-rose-500">*</span>
                </label>
                <input
                  type="text"
                  required
                  placeholder="e.g. INC_FEES_TUIT, LIAB_CAUTION_DEP"
                  value={headFormData.ledger_account_code}
                  onChange={(e) =>
                    setHeadFormData({
                      ...headFormData,
                      ledger_account_code: e.target.value.toUpperCase().replace(/\s+/g, "_"),
                    })
                  }
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono text-slate-800"
                />
              </div>

              {/* Actions */}
              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsHeadModalOpen(false)}
                  className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={formSubmitting}
                  className="px-5 py-2 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 transition-colors disabled:opacity-50"
                >
                  {formSubmitting ? "Saving..." : editingHead ? "Update Head" : "Create Head"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* --- Modal: Category Manager --- */}
      {isCatModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl border border-slate-200 space-y-5">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100">
              <div>
                <h3 className="text-base font-bold text-slate-900">Manage Categories</h3>
                <p className="text-xs text-slate-400">
                  Group fee heads by academic, facility, or deposit classifications
                </p>
              </div>
              <button
                onClick={() => setIsCatModalOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {catError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
                <span>{catError}</span>
              </div>
            )}

            {/* List Existing Categories */}
            <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
              {categories.map((c) => (
                <div
                  key={c.id}
                  className="p-2.5 bg-slate-50 rounded-lg border border-slate-200/80 flex items-center justify-between text-xs"
                >
                  <div>
                    <span className="font-semibold text-slate-800">{c.name}</span>
                    <span className="ml-2 font-mono text-[10px] text-slate-400">{c.code}</span>
                    {c.description && (
                      <p className="text-[11px] text-slate-500 mt-0.5">{c.description}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100">
                      {c.heads_count} {c.heads_count === 1 ? "Head" : "Heads"}
                    </span>
                    <button
                      type="button"
                      onClick={() => setCatToDelete(c)}
                      disabled={c.heads_count > 0}
                      className={`p-1 rounded transition-colors ${
                        c.heads_count > 0
                          ? "text-slate-300 cursor-not-allowed"
                          : "text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                      }`}
                      title={
                        c.heads_count > 0
                          ? "Cannot delete category with assigned heads"
                          : "Delete category"
                      }
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Add New Category Form */}
            <form onSubmit={handleCreateCategory} className="pt-3 border-t border-slate-100 space-y-3 text-xs">
              <span className="font-semibold text-slate-800 block text-xs">
                Add New Category
              </span>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <input
                    type="text"
                    required
                    placeholder="Category Name"
                    value={catFormData.name}
                    onChange={(e) => setCatFormData({ ...catFormData, name: e.target.value })}
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                  />
                </div>
                <div>
                  <input
                    type="text"
                    required
                    placeholder="CODE (e.g. LABS)"
                    value={catFormData.code}
                    onChange={(e) =>
                      setCatFormData({
                        ...catFormData,
                        code: e.target.value.toUpperCase().replace(/\s+/g, "_"),
                      })
                    }
                    className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg font-mono text-slate-800"
                  />
                </div>
              </div>
              <div>
                <input
                  type="text"
                  placeholder="Optional description"
                  value={catFormData.description}
                  onChange={(e) => setCatFormData({ ...catFormData, description: e.target.value })}
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-slate-800"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsCatModalOpen(false)}
                  className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors font-medium"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={catSubmitting}
                  className="px-4 py-2 rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 transition-colors disabled:opacity-50"
                >
                  {catSubmitting ? "Adding..." : "Add Category"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* --- Modal: Confirm Delete Fee Head --- */}
      {headToDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-rose-50 text-rose-600 rounded-xl border border-rose-100">
                <Trash2 className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Delete Fee Head</h3>
                <p className="text-xs text-slate-400">Irreversible configuration deletion</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to permanently delete the fee head{" "}
              <strong className="text-slate-900 font-semibold">{headToDelete.name}</strong> (
              <span className="font-mono text-indigo-600">{headToDelete.code}</span>)? Schools with no requirement for this fee head can safely remove it.
            </p>

            {error && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setHeadToDelete(null);
                }}
                disabled={isDeleting}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors text-xs font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDeleteHead}
                disabled={isDeleting}
                className="px-4 py-2 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 transition-colors disabled:opacity-50"
              >
                {isDeleting ? "Deleting..." : "Delete Permanently"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* --- Modal: Confirm Delete Category --- */}
      {catToDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <div className="flex items-center gap-3">
              <div className="p-3 bg-rose-50 text-rose-600 rounded-xl border border-rose-100">
                <Trash2 className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">Delete Category</h3>
                <p className="text-xs text-slate-400">Irreversible category deletion</p>
              </div>
            </div>

            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to delete category{" "}
              <strong className="text-slate-900 font-semibold">{catToDelete.name}</strong> (
              <span className="font-mono text-indigo-600">{catToDelete.code}</span>)?
            </p>

            {catError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-medium flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-500" />
                <span>{catError}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setCatToDelete(null)}
                disabled={isDeleting}
                className="px-4 py-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 transition-colors text-xs font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDeleteCat}
                disabled={isDeleting}
                className="px-4 py-2 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 transition-colors disabled:opacity-50"
              >
                {isDeleting ? "Deleting..." : "Delete Permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
