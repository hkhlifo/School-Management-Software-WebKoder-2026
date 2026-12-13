"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { parseApiResponse } from "@/lib/api";
import {
  Sliders,
  Plus,
  AlertCircle,
  CheckCircle2,
  RefreshCw,
  Award,
  Layers,
  History,
  Check,
  ChevronRight,
  Trash2,
  Sparkles,
  ArrowRight,
  Eye,
} from "lucide-react";

interface GradeScaleRule {
  id?: string;
  grade_label: string;
  mark_from: number;
  mark_to: number;
  grade_point: number;
  remark?: string;
  sort_order: number;
}

interface GradeScaleVersion {
  id: string;
  grade_scale_id: string;
  version_number: number;
  status: "DRAFT" | "ACTIVE" | "RETIRED";
  effective_from?: string;
  effective_to?: string;
  change_reason?: string;
  published_at?: string;
  created_at: string;
  rules: GradeScaleRule[];
}

interface GradeScale {
  id: string;
  school_id: string;
  name: string;
  class_type_id?: string;
  description?: string;
  status: string;
  active_version?: GradeScaleVersion;
  versions_count: number;
}

export default function GradeScalesPage() {
  const [scales, setScales] = useState<GradeScale[]>([]);
  const [selectedScale, setSelectedScale] = useState<GradeScale | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  // New Scale Modal
  const [isScaleModalOpen, setIsScaleModalOpen] = useState(false);
  const [scaleForm, setScaleForm] = useState({ name: "", description: "" });

  // New Version Modal
  const [isVersionModalOpen, setIsVersionModalOpen] = useState(false);
  const [changeReason, setChangeReason] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [rules, setRules] = useState<GradeScaleRule[]>([
    { grade_label: "F", mark_from: 0, mark_to: 33, grade_point: 0, remark: "Fail", sort_order: 1 },
    { grade_label: "D", mark_from: 33, mark_to: 50, grade_point: 4, remark: "Pass", sort_order: 2 },
    { grade_label: "C", mark_from: 50, mark_to: 70, grade_point: 6, remark: "Good", sort_order: 3 },
    { grade_label: "B", mark_from: 70, mark_to: 90, grade_point: 8, remark: "Very Good", sort_order: 4 },
    { grade_label: "A", mark_from: 90, mark_to: 100, grade_point: 10, remark: "Outstanding", sort_order: 5 },
  ]);

  // Version Detail View
  const [inspectVersion, setInspectVersion] = useState<GradeScaleVersion | null>(null);

  const fetchScales = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/academic-structure/grade-scales");
      const json = await parseApiResponse(res);
      if (!res.ok) throw new Error(json.detail || "Failed to load grade scales.");
      const list: GradeScale[] = json.data || [];
      setScales(list);
      if (list.length > 0 && !selectedScale) {
        setSelectedScale(list[0]);
      } else if (selectedScale) {
        const refreshed = list.find((s) => s.id === selectedScale.id);
        if (refreshed) setSelectedScale(refreshed);
      }
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [selectedScale]);

  useEffect(() => {
    fetchScales();
  }, [fetchScales]);

  const handleCreateScale = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/academic-structure/grade-scales", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(scaleForm),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create scale.");

      setSuccess("Grade scale created.");
      setIsScaleModalOpen(false);
      setScaleForm({ name: "", description: "" });
      fetchScales();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCreateVersion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedScale) return;
    setError(null);
    try {
      const res = await fetch(`/api/v1/academic-structure/grade-scales/${selectedScale.id}/versions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          change_reason: changeReason.trim() || undefined,
          effective_from: effectiveFrom || undefined,
          rules,
        }),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create draft version.");

      setSuccess("Draft version created successfully.");
      setIsVersionModalOpen(false);
      fetchScales();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handlePublishVersion = async (versionId: string) => {
    setError(null);
    try {
      const res = await fetch(`/api/v1/academic-structure/grade-scale-versions/${versionId}/publish`, {
        method: "POST",
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to publish version.");

      setSuccess("Grade Scale version published & active.");
      fetchScales();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  // Rule editor helpers
  const updateRule = (idx: number, field: keyof GradeScaleRule, val: unknown) => {
    const updated = [...rules];
    updated[idx] = { ...updated[idx], [field]: val };
    setRules(updated);
  };

  const addRule = () => {
    const lastRule = rules[rules.length - 1];
    const newFrom = lastRule ? lastRule.mark_to : 0;
    const newTo = Math.min(newFrom + 10, 100);
    setRules([
      ...rules,
      {
        grade_label: `G${rules.length + 1}`,
        mark_from: newFrom,
        mark_to: newTo,
        grade_point: rules.length + 1,
        remark: "",
        sort_order: rules.length + 1,
      },
    ]);
  };

  const removeRule = (idx: number) => {
    if (rules.length <= 1) return;
    setRules(rules.filter((_, i) => i !== idx));
  };

  // Inspect scale versions
  const handleInspectScale = async (scale: GradeScale) => {
    setSelectedScale(scale);
    try {
      const res = await fetch(`/api/v1/academic-structure/grade-scales/${scale.id}`);
      if (res.ok) {
        const json = await parseApiResponse(res);
        setInspectVersion(json.data?.active_version || null);
      }
    } catch {
      // Handled silently
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Sub-Navigation Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-5">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500 mb-1">
            <Link href="/academics" className="hover:text-indigo-600 transition-colors">
              Academics
            </Link>
            <span>/</span>
            <span className="text-indigo-600 font-bold">Grade Scales</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <Award className="w-7 h-7 text-indigo-600" />
            Grade Scales & Versioning
          </h1>
        </div>

        {/* Global Navigation Shortcuts */}
        <div className="flex items-center gap-2">
          <Link
            href="/academics"
            className="px-3.5 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors"
          >
            Sessions & Terms
          </Link>
          <Link
            href="/academics/classes"
            className="px-3.5 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors"
          >
            Classes & Sections
          </Link>
          <button
            onClick={fetchScales}
            className="p-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-slate-600 transition-colors"
            title="Refresh Data"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Configured Scales</span>
            <Award className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{scales.length}</div>
          <p className="text-xs text-slate-400 mt-1">Tenant grading rubrics</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Active Published</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {scales.filter((s) => s.active_version).length}
          </div>
          <p className="text-xs text-slate-400 mt-1">Ready for exam mark conversion</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Interval Convention</span>
            <Sparkles className="w-4 h-4 text-purple-600" />
          </div>
          <div className="text-sm font-bold text-slate-800">[from, to) &amp; [90, 100]</div>
          <p className="text-xs text-slate-400 mt-1">Deterministic boundary resolution</p>
        </div>
      </div>

      {/* Notifications */}
      {error && (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200/80 flex items-start gap-3 text-rose-800 text-sm">
          <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
          <div className="flex-1 font-medium">{error}</div>
          <button onClick={() => setError(null)} className="text-rose-500 hover:text-rose-700 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}

      {success && (
        <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200/80 flex items-start gap-3 text-emerald-800 text-sm">
          <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
          <div className="flex-1 font-medium">{success}</div>
          <button onClick={() => setSuccess(null)} className="text-emerald-500 hover:text-emerald-700 text-xs font-bold">
            Dismiss
          </button>
        </div>
      )}

      {/* Scale Selection & Detail Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Grade Scales List */}
        <div className="bg-white border border-slate-200/90 rounded-2xl p-5 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-700">Scales Master</h2>
            <button
              onClick={() => setIsScaleModalOpen(true)}
              className="px-3 py-1.5 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-semibold rounded-xl text-xs flex items-center gap-1 transition-colors"
            >
              <Plus className="w-3.5 h-3.5" /> Add Scale
            </button>
          </div>

          <div className="space-y-2">
            {scales.map((s) => {
              const isSelected = selectedScale?.id === s.id;
              return (
                <div
                  key={s.id}
                  onClick={() => handleInspectScale(s)}
                  className={`p-3.5 rounded-xl border cursor-pointer transition-all ${
                    isSelected
                      ? "bg-indigo-50/60 border-indigo-300 ring-2 ring-indigo-500/10 shadow-xs"
                      : "bg-slate-50 border-slate-200/80 hover:bg-slate-100/70"
                  }`}
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="font-bold text-slate-900 text-sm">{s.name}</span>
                    <span className="text-xs font-mono font-semibold px-2 py-0.5 bg-white border rounded-md text-slate-600">
                      v{s.versions_count}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 line-clamp-1">{s.description || "General grading"}</p>
                </div>
              );
            })}
            {scales.length === 0 && (
              <div className="text-center py-8 text-xs text-slate-400">No grade scales configured.</div>
            )}
          </div>
        </div>

        {/* Right Column: Version & Rules Inspector */}
        <div className="lg:col-span-2 space-y-6">
          {selectedScale ? (
            <div className="bg-white border border-slate-200/90 rounded-2xl p-6 shadow-2xs space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200/80 pb-4">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">{selectedScale.name}</h2>
                  <p className="text-xs text-slate-500">{selectedScale.description || "Standard percentage rubric"}</p>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setIsVersionModalOpen(true)}
                    className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold rounded-xl text-xs flex items-center gap-1.5 shadow-xs transition-colors"
                  >
                    <Plus className="w-3.5 h-3.5" /> New Version
                  </button>
                </div>
              </div>

              {/* Active Version Rules Display */}
              {selectedScale.active_version ? (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <span className="px-2.5 py-1 bg-emerald-50 border border-emerald-200 text-emerald-700 font-bold text-xs rounded-lg">
                        Active Version {selectedScale.active_version.version_number}
                      </span>
                      {selectedScale.active_version.published_at && (
                        <span className="text-xs text-slate-400 font-mono">
                          Published: {selectedScale.active_version.published_at.slice(0, 10)}
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Rules Visual Band Bar */}
                  <div className="space-y-1">
                    <label className="text-xs font-bold uppercase tracking-wider text-slate-400">
                      Grading Continuum (0 - 100%)
                    </label>
                    <div className="flex h-8 rounded-xl overflow-hidden border border-slate-200 text-xs font-bold text-white shadow-2xs">
                      {selectedScale.active_version.rules.map((r, i) => {
                        const width = Math.max(r.mark_to - r.mark_from, 5);
                        const colors = [
                          "bg-rose-500",
                          "bg-amber-500",
                          "bg-blue-500",
                          "bg-indigo-500",
                          "bg-emerald-500",
                          "bg-purple-500",
                        ];
                        const bg = colors[i % colors.length];
                        return (
                          <div
                            key={r.grade_label}
                            style={{ width: `${width}%` }}
                            className={`${bg} flex items-center justify-center border-r border-white/20 last:border-0`}
                            title={`${r.grade_label}: ${r.mark_from} to ${r.mark_to}% (${r.remark || ""})`}
                          >
                            {r.grade_label}
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  {/* Rules Table */}
                  <div className="border border-slate-200/90 rounded-xl overflow-hidden">
                    <table className="w-full text-left text-sm text-slate-600 border-collapse">
                      <thead className="bg-slate-50/75 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                        <tr>
                          <th className="px-4 py-3">Grade Label</th>
                          <th className="px-4 py-3">Mark Interval</th>
                          <th className="px-4 py-3">Grade Point</th>
                          <th className="px-4 py-3">Remark</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200/70">
                        {selectedScale.active_version.rules.map((r) => (
                          <tr key={r.grade_label} className="hover:bg-slate-50/50">
                            <td className="px-4 py-3 font-bold text-slate-900">{r.grade_label}</td>
                            <td className="px-4 py-3 font-mono text-xs text-indigo-700">
                              [{r.mark_from}, {r.mark_to}
                              {r.mark_to === 100 ? "]" : ")"}
                            </td>
                            <td className="px-4 py-3 font-bold text-slate-700">{r.grade_point}</td>
                            <td className="px-4 py-3 text-xs text-slate-500">{r.remark || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="p-8 text-center bg-slate-50 rounded-xl border border-dashed border-slate-200">
                  <p className="text-sm font-semibold text-slate-700 mb-1">No Active Published Version</p>
                  <p className="text-xs text-slate-400 mb-4">
                    Create a draft version with grading bands and publish it to enable exam evaluations.
                  </p>
                  <button
                    onClick={() => setIsVersionModalOpen(true)}
                    className="px-4 py-2 bg-indigo-600 text-white rounded-xl text-xs font-semibold"
                  >
                    Create Initial Version
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="bg-white border border-slate-200/90 rounded-2xl p-12 text-center text-slate-400">
              Select a Grade Scale on the left to inspect versions and grading rules.
            </div>
          )}
        </div>
      </div>

      {/* MODAL: NEW GRADE SCALE */}
      {isScaleModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">New Grade Scale</h3>
            <p className="text-xs text-slate-500 mb-4">Define a logical grading standard for your school.</p>
            <form onSubmit={handleCreateScale} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Scale Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. CBSE Standard 10-Point"
                  value={scaleForm.name}
                  onChange={(e) => setScaleForm({ ...scaleForm, name: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Description (Optional)</label>
                <textarea
                  rows={2}
                  placeholder="Applicability context, target grades, or board criteria..."
                  value={scaleForm.description}
                  onChange={(e) => setScaleForm({ ...scaleForm, description: e.target.value })}
                  className="w-full px-3.5 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                />
              </div>

              <div className="flex justify-end gap-3 pt-3">
                <button
                  type="button"
                  onClick={() => setIsScaleModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Create Scale
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: NEW VERSION WITH INTERACTIVE RULES EDITOR */}
      {isVersionModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs overflow-y-auto">
          <div className="bg-white rounded-2xl shadow-xl max-w-2xl w-full p-6 border border-slate-200/80 my-8">
            <h3 className="text-lg font-bold text-slate-900 mb-1">
              Create New Version: {selectedScale?.name}
            </h3>
            <p className="text-xs text-slate-500 mb-4">
              Configure deterministic grade intervals. Published versions used by exams are permanent and immutable.
            </p>

            <form onSubmit={handleCreateVersion} className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Effective Date</label>
                  <input
                    type="date"
                    value={effectiveFrom}
                    onChange={(e) => setEffectiveFrom(e.target.value)}
                    className="w-full px-3.5 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Change Reason</label>
                  <input
                    type="text"
                    placeholder="e.g. Annual policy update"
                    value={changeReason}
                    onChange={(e) => setChangeReason(e.target.value)}
                    className="w-full px-3.5 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
              </div>

              {/* Rules List */}
              <div className="space-y-2 pt-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold uppercase tracking-wider text-slate-600">
                    Grading Intervals ({rules.length} Bands)
                  </label>
                  <button
                    type="button"
                    onClick={addRule}
                    className="px-2.5 py-1 bg-indigo-50 text-indigo-700 text-xs font-semibold rounded-lg hover:bg-indigo-100"
                  >
                    + Add Band
                  </button>
                </div>

                <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                  {rules.map((r, idx) => (
                    <div
                      key={idx}
                      className="p-3 bg-slate-50 border border-slate-200/80 rounded-xl grid grid-cols-12 gap-2 items-center"
                    >
                      <div className="col-span-2">
                        <label className="block text-[10px] font-bold text-slate-400 uppercase">Label</label>
                        <input
                          type="text"
                          required
                          value={r.grade_label}
                          onChange={(e) => updateRule(idx, "grade_label", e.target.value)}
                          className="w-full px-2 py-1 text-xs font-bold bg-white border border-slate-200 rounded-lg text-slate-900"
                        />
                      </div>
                      <div className="col-span-2">
                        <label className="block text-[10px] font-bold text-slate-400 uppercase">From %</label>
                        <input
                          type="number"
                          required
                          step="0.1"
                          min={0}
                          max={100}
                          value={r.mark_from}
                          onChange={(e) => updateRule(idx, "mark_from", parseFloat(e.target.value) || 0)}
                          className="w-full px-2 py-1 text-xs bg-white border border-slate-200 rounded-lg text-slate-900 font-mono"
                        />
                      </div>
                      <div className="col-span-2">
                        <label className="block text-[10px] font-bold text-slate-400 uppercase">To %</label>
                        <input
                          type="number"
                          required
                          step="0.1"
                          min={0}
                          max={100}
                          value={r.mark_to}
                          onChange={(e) => updateRule(idx, "mark_to", parseFloat(e.target.value) || 0)}
                          className="w-full px-2 py-1 text-xs bg-white border border-slate-200 rounded-lg text-slate-900 font-mono"
                        />
                      </div>
                      <div className="col-span-2">
                        <label className="block text-[10px] font-bold text-slate-400 uppercase">GP</label>
                        <input
                          type="number"
                          required
                          step="0.1"
                          min={0}
                          value={r.grade_point}
                          onChange={(e) => updateRule(idx, "grade_point", parseFloat(e.target.value) || 0)}
                          className="w-full px-2 py-1 text-xs bg-white border border-slate-200 rounded-lg text-slate-900 font-bold"
                        />
                      </div>
                      <div className="col-span-3">
                        <label className="block text-[10px] font-bold text-slate-400 uppercase">Remark</label>
                        <input
                          type="text"
                          value={r.remark || ""}
                          onChange={(e) => updateRule(idx, "remark", e.target.value)}
                          className="w-full px-2 py-1 text-xs bg-white border border-slate-200 rounded-lg text-slate-700"
                        />
                      </div>
                      <div className="col-span-1 pt-3 text-right">
                        <button
                          type="button"
                          onClick={() => removeRule(idx)}
                          className="p-1 text-slate-400 hover:text-rose-600 rounded-md"
                          title="Remove Rule"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsVersionModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Save Draft Version
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
