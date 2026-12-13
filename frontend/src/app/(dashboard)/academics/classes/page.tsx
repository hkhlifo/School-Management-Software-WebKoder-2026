"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { parseApiResponse } from "@/lib/api";
import {
  GraduationCap,
  Layers,
  Grid,
  Plus,
  AlertCircle,
  Loader2,
  Check,
  Archive,
  Trash2,
  Pencil,
  RefreshCw,
  Building,
  Sparkles,
  ArrowRight,
  Sliders,
  CheckCircle2,
} from "lucide-react";

interface ClassType {
  id: string;
  name: string;
  code: string;
  category: string;
}

interface PermanentClass {
  id: string;
  school_id: string;
  class_type_id: string;
  name: string;
  order_index: number;
  has_streams: boolean;
  status: string;
  is_active: boolean;
  version: number;
}

interface Offering {
  id: string;
  school_id: string;
  class_id: string;
  academic_year_id: string;
  status: string;
  class_name: string;
  academic_year_name: string;
  sections_count: number;
  version: number;
}

interface Stream {
  id: string;
  school_id: string;
  name: string;
  code: string;
  description?: string;
  status: string;
  is_active: boolean;
}

interface Section {
  id: string;
  school_id: string;
  class_id: string;
  class_offering_id?: string;
  stream_id?: string;
  name: string;
  code: string;
  capacity: number;
  current_enrollment: number;
  room_number?: string;
  status: string;
  is_active: boolean;
  version: number;
  stream?: Stream;
}

interface AcademicYear {
  id: string;
  name: string;
  code: string;
  status: string;
}

export default function ClassesPage() {
  const [activeTab, setActiveTab] = useState<"classes" | "offerings" | "sections" | "streams">("classes");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [classTypes, setClassTypes] = useState<ClassType[]>([]);
  const [classes, setClasses] = useState<PermanentClass[]>([]);
  const [offerings, setOfferings] = useState<Offering[]>([]);
  const [sections, setSections] = useState<Section[]>([]);
  const [streams, setStreams] = useState<Stream[]>([]);
  const [academicYears, setAcademicYears] = useState<AcademicYear[]>([]);

  // Modals state
  const [isClassModalOpen, setIsClassModalOpen] = useState(false);
  const [classForm, setClassForm] = useState({
    name: "",
    class_type_id: "",
    order_index: 0,
    has_streams: false,
  });

  const [isOfferingModalOpen, setIsOfferingModalOpen] = useState(false);
  const [offeringForm, setOfferingForm] = useState({
    class_id: "",
    academic_year_id: "",
  });

  const [isStreamModalOpen, setIsStreamModalOpen] = useState(false);
  const [streamForm, setStreamForm] = useState({
    name: "",
    code: "",
    description: "",
  });

  const [isSectionModalOpen, setIsSectionModalOpen] = useState(false);
  const [sectionForm, setSectionForm] = useState({
    class_offering_id: "",
    stream_id: "",
    name: "",
    code: "",
    capacity: 40,
    room_number: "",
  });

  const [editingSection, setEditingSection] = useState<Section | null>(null);
  const [editSectionForm, setEditSectionForm] = useState({
    name: "",
    code: "",
    capacity: 40,
    room_number: "",
  });

  const [deleteTarget, setDeleteTarget] = useState<{
    type: "class" | "section" | "stream" | "offering";
    id: string;
    name: string;
  } | null>(null);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [resTypes, resCls, resOff, resSec, resStr, resYears] = await Promise.all([
        fetch("/api/v1/academic-structure/class-types"),
        fetch("/api/v1/academic-structure/classes"),
        fetch("/api/v1/academic-structure/offerings"),
        fetch("/api/v1/academic-structure/sections"),
        fetch("/api/v1/academic-structure/streams"),
        fetch("/api/v1/admin/academic-years"),
      ]);

      const [dataTypes, dataCls, dataOff, dataSec, dataStr, dataYears] = await Promise.all([
        parseApiResponse(resTypes),
        parseApiResponse(resCls),
        parseApiResponse(resOff),
        parseApiResponse(resSec),
        parseApiResponse(resStr),
        parseApiResponse(resYears),
      ]);

      if (resTypes.ok) setClassTypes(dataTypes.data || []);
      if (resCls.ok) setClasses(dataCls.data || []);
      if (resOff.ok) setOfferings(dataOff.data || []);
      if (resSec.ok) setSections(dataSec.data || []);
      if (resStr.ok) setStreams(dataStr.data || []);
      if (resYears.ok) setAcademicYears(dataYears.data || []);
    } catch {
      setError("Failed to load academic structure data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Handlers
  const handleCreateClass = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/academic-structure/classes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(classForm),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create class.");

      setSuccess("Permanent class created successfully.");
      setIsClassModalOpen(false);
      setClassForm({ name: "", class_type_id: "", order_index: 0, has_streams: false });
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCreateOffering = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/academic-structure/offerings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(offeringForm),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create offering.");

      setSuccess("Academic class offering created successfully.");
      setIsOfferingModalOpen(false);
      setOfferingForm({ class_id: "", academic_year_id: "" });
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCreateStream = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await fetch("/api/v1/academic-structure/streams", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(streamForm),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create stream.");

      setSuccess("Stream specialization created successfully.");
      setIsStreamModalOpen(false);
      setStreamForm({ name: "", code: "", description: "" });
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleCreateSection = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const payload = {
        ...sectionForm,
        stream_id: sectionForm.stream_id.trim() ? sectionForm.stream_id : null,
      };
      const res = await fetch("/api/v1/academic-structure/sections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to create section.");

      setSuccess("Section created successfully.");
      setIsSectionModalOpen(false);
      setSectionForm({ class_offering_id: "", stream_id: "", name: "", code: "", capacity: 40, room_number: "" });
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const handleOpenEditSection = (sec: Section) => {
    setEditingSection(sec);
    setEditSectionForm({
      name: sec.name,
      code: sec.code,
      capacity: sec.capacity,
      room_number: sec.room_number || "",
    });
  };

  const handleUpdateSection = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingSection) return;
    setLoading(true);
    setError(null);
    try {
      const payload = {
        name: editSectionForm.name.trim(),
        code: editSectionForm.code.trim(),
        capacity: Number(editSectionForm.capacity),
        room_number: editSectionForm.room_number.trim() || null,
      };
      const res = await fetch(`/api/v1/academic-structure/sections/${editingSection.id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Failed to update section.");

      setSuccess("Section updated successfully.");
      setEditingSection(null);
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleDeleteConfirm = async () => {
    if (!deleteTarget) return;
    setError(null);
    try {
      let endpoint = "";
      let method = "DELETE";
      if (deleteTarget.type === "class") endpoint = `/api/v1/academic-structure/classes/${deleteTarget.id}`;
      else if (deleteTarget.type === "section") endpoint = `/api/v1/academic-structure/sections/${deleteTarget.id}`;
      else if (deleteTarget.type === "stream") endpoint = `/api/v1/academic-structure/streams/${deleteTarget.id}`;
      else if (deleteTarget.type === "offering") {
        endpoint = `/api/v1/academic-structure/offerings/${deleteTarget.id}/archive`;
        method = "POST";
      }

      const res = await fetch(endpoint, { method });
      const data = await parseApiResponse(res);
      if (!res.ok) throw new Error(data.detail || data.error?.message || "Operation failed.");

      setSuccess(`${deleteTarget.type} handled successfully.`);
      setDeleteTarget(null);
      fetchData();
    } catch (err: unknown) {
      if (err instanceof Error) setError(err.message);
    }
  };

  const selectedOfferingForSection = offerings.find((o) => o.id === sectionForm.class_offering_id);
  const selectedClassForSection = classes.find((c) => c.id === selectedOfferingForSection?.class_id);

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
            <span className="text-indigo-600 font-bold">Classes & Structure</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <GraduationCap className="w-7 h-7 text-indigo-600" />
            Classes, Offerings & Sections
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
            href="/academics/grade-scales"
            className="px-3.5 py-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-xs font-semibold text-slate-700 transition-colors"
          >
            Grade Scales
          </Link>
          <button
            onClick={fetchData}
            className="p-2 border border-slate-200 hover:bg-slate-50 rounded-xl text-slate-600 transition-colors"
            title="Refresh Data"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* KPI Stat Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Permanent Classes</span>
            <Building className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{classes.length}</div>
          <p className="text-xs text-slate-400 mt-1">Multi-year grade definitions</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Class Offerings</span>
            <Layers className="w-4 h-4 text-blue-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{offerings.length}</div>
          <p className="text-xs text-slate-400 mt-1">Year-specific active grade cohorts</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Configured Sections</span>
            <Grid className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{sections.length}</div>
          <p className="text-xs text-slate-400 mt-1">Classroom groupings with capacity</p>
        </div>

        <div className="bg-white p-5 rounded-2xl border border-slate-200/80 shadow-2xs">
          <div className="flex items-center justify-between text-slate-500 text-xs font-bold uppercase tracking-wider mb-2">
            <span>Academic Streams</span>
            <Sliders className="w-4 h-4 text-purple-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{streams.length}</div>
          <p className="text-xs text-slate-400 mt-1">Specialization branches</p>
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

      

      {/* Main Tabs Navigation */}
      <div className="flex items-center gap-2 border-b border-slate-200/80 pb-px">
        <button
          onClick={() => setActiveTab("classes")}
          className={`px-4 py-2.5 text-sm font-semibold border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === "classes"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Building className="w-4 h-4" />
          Permanent Classes ({classes.length})
        </button>

        <button
          onClick={() => setActiveTab("offerings")}
          className={`px-4 py-2.5 text-sm font-semibold border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === "offerings"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Layers className="w-4 h-4" />
          Yearly Offerings ({offerings.length})
        </button>

        <button
          onClick={() => setActiveTab("sections")}
          className={`px-4 py-2.5 text-sm font-semibold border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === "sections"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Grid className="w-4 h-4" />
          Sections ({sections.length})
        </button>

        <button
          onClick={() => setActiveTab("streams")}
          className={`px-4 py-2.5 text-sm font-semibold border-b-2 transition-colors flex items-center gap-2 ${
            activeTab === "streams"
              ? "border-indigo-600 text-indigo-600"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Sliders className="w-4 h-4" />
          Streams ({streams.length})
        </button>
      </div>

      {/* TAB 1: PERMANENT CLASSES */}
      {activeTab === "classes" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Permanent grade definitions represent stable standards that persist across academic years.
            </p>
            <button
              onClick={() => setIsClassModalOpen(true)}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold rounded-xl text-sm flex items-center gap-1.5 shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> New Class
            </button>
          </div>

          <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
            <table className="w-full text-left text-sm text-slate-600 border-collapse">
              <thead className="bg-slate-50/75 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-6 py-4">Order</th>
                  <th className="px-6 py-4">Class Name</th>
                  <th className="px-6 py-4">Class Type</th>
                  <th className="px-6 py-4">Streams Policy</th>
                  <th className="px-6 py-4">Status</th>
                  <th className="px-6 py-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/70">
                {classes.map((c) => {
                  const type = classTypes.find((t) => t.id === c.class_type_id);
                  return (
                    <tr key={c.id} className="hover:bg-slate-50/50 transition-colors">
                      <td className="px-6 py-4 font-mono font-bold text-slate-400">#{c.order_index}</td>
                      <td className="px-6 py-4 font-bold text-slate-900">{c.name}</td>
                      <td className="px-6 py-4">
                        <span className="px-2.5 py-1 bg-slate-100 rounded-lg text-xs font-semibold text-slate-700">
                          {type ? `${type.name} (${type.code})` : c.class_type_id}
                        </span>
                      </td>
                      <td className="px-6 py-4">
                        {c.has_streams ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold bg-purple-50 text-purple-700 border border-purple-200">
                            <Sparkles className="w-3 h-3" /> Requires Stream
                          </span>
                        ) : (
                          <span className="text-xs text-slate-400">No Streams</span>
                        )}

      
                      </td>
                      <td className="px-6 py-4">
                        <span
                          className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                            c.status === "ACTIVE"
                              ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {c.status}
                        </span>
                      </td>
                      <td className="px-6 py-4 text-right">
                        <button
                          onClick={() => setDeleteTarget({ type: "class", id: c.id, name: c.name })}
                          className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                          title="Archive/Delete Class"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
                {classes.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-6 py-12 text-center text-slate-400">
                      No permanent classes configured yet.
                    </td>
                  </tr>
                )}

      
              </tbody>
            </table>
          </div>
        </div>
      )}

      

      {/* TAB 2: YEARLY OFFERINGS */}
      {activeTab === "offerings" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Offerings connect permanent classes to specific academic sessions where sections are active.
            </p>
            <button
              onClick={() => setIsOfferingModalOpen(true)}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold rounded-xl text-sm flex items-center gap-1.5 shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> New Offering
            </button>
          </div>

          <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
            <table className="w-full text-left text-sm text-slate-600 border-collapse">
              <thead className="bg-slate-50/75 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-6 py-4">Class</th>
                  <th className="px-6 py-4">Academic Session</th>
                  <th className="px-6 py-4">Configured Sections</th>
                  <th className="px-6 py-4">Status</th>
                  <th className="px-6 py-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/70">
                {offerings.map((o) => (
                  <tr key={o.id} className="hover:bg-slate-50/50 transition-colors">
                    <td className="px-6 py-4 font-bold text-slate-900">{o.class_name}</td>
                    <td className="px-6 py-4 font-semibold text-indigo-700">{o.academic_year_name}</td>
                    <td className="px-6 py-4">
                      <span className="px-2.5 py-1 bg-slate-100 rounded-lg text-xs font-bold text-slate-700">
                        {o.sections_count} Section(s)
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {o.status}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-right">
                      <button
                        onClick={() =>
                          setDeleteTarget({ type: "offering", id: o.id, name: `${o.class_name} (${o.academic_year_name})` })
                        }
                        className="p-1.5 text-slate-400 hover:text-slate-700 rounded-lg hover:bg-slate-100 transition-colors"
                        title="Archive Offering"
                      >
                        <Archive className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
                {offerings.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-6 py-12 text-center text-slate-400">
                      No academic class offerings configured.
                    </td>
                  </tr>
                )}

      
              </tbody>
            </table>
          </div>
        </div>
      )}

      

      {/* TAB 3: SECTIONS */}
      {activeTab === "sections" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Sections organize students into classrooms under specific class offerings.
            </p>
            <button
              onClick={() => setIsSectionModalOpen(true)}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold rounded-xl text-sm flex items-center gap-1.5 shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> New Section
            </button>
          </div>

          <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
            <table className="w-full text-left text-sm text-slate-600 border-collapse">
              <thead className="bg-slate-50/75 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-6 py-4">Section Name</th>
                  <th className="px-6 py-4">Code</th>
                  <th className="px-6 py-4">Stream</th>
                  <th className="px-6 py-4">Capacity / Enrollment</th>
                  <th className="px-6 py-4">Room</th>
                  <th className="px-6 py-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/70">
                {sections.map((sec) => (
                  <tr key={sec.id} className="hover:bg-slate-50/50 transition-colors">
                    <td className="px-6 py-4 font-bold text-slate-900">{sec.name}</td>
                    <td className="px-6 py-4 font-mono text-xs text-slate-500">{sec.code}</td>
                    <td className="px-6 py-4">
                      {sec.stream ? (
                        <span className="px-2.5 py-1 bg-purple-50 border border-purple-200 rounded-lg text-xs font-semibold text-purple-700">
                          {sec.stream.name} ({sec.stream.code})
                        </span>
                      ) : (
                        <span className="text-xs text-slate-400">General</span>
                      )}

      
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-800">{sec.current_enrollment}</span>
                        <span className="text-xs text-slate-400">/ {sec.capacity} seats</span>
                      </div>
                    </td>
                    <td className="px-6 py-4 text-xs font-mono text-slate-600">{sec.room_number || "—"}</td>
                    <td className="px-6 py-4 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          onClick={() => handleOpenEditSection(sec)}
                          className="p-1.5 text-slate-400 hover:text-indigo-600 rounded-lg hover:bg-indigo-50 transition-colors"
                          title="Edit Section"
                        >
                          <Pencil className="w-4 h-4" />
                        </button>
                        <button
                          onClick={() => setDeleteTarget({ type: "section", id: sec.id, name: sec.name })}
                          className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                          title="Archive/Delete Section"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
                {sections.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-6 py-12 text-center text-slate-400">
                      No sections configured.
                    </td>
                  </tr>
                )}

      
              </tbody>
            </table>
          </div>
        </div>
      )}

      

      {/* TAB 4: STREAMS */}
      {activeTab === "streams" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Streams define specialized study tracks (e.g., Science, Commerce, Arts) for higher grade levels.
            </p>
            <button
              onClick={() => setIsStreamModalOpen(true)}
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white font-semibold rounded-xl text-sm flex items-center gap-1.5 shadow-xs transition-colors"
            >
              <Plus className="w-4 h-4" /> New Stream
            </button>
          </div>

          <div className="bg-white border border-slate-200/90 rounded-2xl overflow-hidden shadow-2xs">
            <table className="w-full text-left text-sm text-slate-600 border-collapse">
              <thead className="bg-slate-50/75 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-6 py-4">Stream Name</th>
                  <th className="px-6 py-4">Code</th>
                  <th className="px-6 py-4">Description</th>
                  <th className="px-6 py-4">Status</th>
                  <th className="px-6 py-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/70">
                {streams.map((s) => (
                  <tr key={s.id} className="hover:bg-slate-50/50 transition-colors">
                    <td className="px-6 py-4 font-bold text-slate-900">{s.name}</td>
                    <td className="px-6 py-4 font-mono font-bold text-purple-700">{s.code}</td>
                    <td className="px-6 py-4 text-xs text-slate-500">{s.description || "—"}</td>
                    <td className="px-6 py-4">
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {s.status}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-right">
                      <button
                        onClick={() => setDeleteTarget({ type: "stream", id: s.id, name: s.name })}
                        className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 transition-colors"
                        title="Archive/Delete Stream"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
                {streams.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-6 py-12 text-center text-slate-400">
                      No streams created yet.
                    </td>
                  </tr>
                )}

      
              </tbody>
            </table>
          </div>
        </div>
      )}

      

      {/* MODAL: NEW CLASS */}
      {isClassModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Create Permanent Class</h3>
            <p className="text-xs text-slate-500 mb-5">
              Permanent classes define official grade levels valid across all academic years.
            </p>
            <form onSubmit={handleCreateClass} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Class Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Class 11"
                  value={classForm.name}
                  onChange={(e) => setClassForm({ ...classForm, name: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Class Type Wing</label>
                <select
                  required
                  value={classForm.class_type_id}
                  onChange={(e) => setClassForm({ ...classForm, class_type_id: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                >
                  <option value="">Select Wing Category...</option>
                  {classTypes.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.category})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Order Index</label>
                <input
                  type="number"
                  value={classForm.order_index}
                  onChange={(e) => setClassForm({ ...classForm, order_index: parseInt(e.target.value) || 0 })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div className="pt-2">
                <label className="flex items-center gap-3 p-3 bg-purple-50/50 border border-purple-100 rounded-xl cursor-pointer">
                  <input
                    type="checkbox"
                    checked={classForm.has_streams}
                    onChange={(e) => setClassForm({ ...classForm, has_streams: e.target.checked })}
                    className="w-4 h-4 text-purple-600 rounded-sm focus:ring-purple-500"
                  />
                  <div>
                    <span className="text-sm font-semibold text-slate-800">Requires Streams</span>
                    <p className="text-xs text-slate-500">
                      Sections under this class must specify an academic stream (e.g., Science, Commerce).
                    </p>
                  </div>
                </label>
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setIsClassModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Save Class
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      

      {/* MODAL: NEW OFFERING */}
      {isOfferingModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Create Academic Class Offering</h3>
            <p className="text-xs text-slate-500 mb-5">
              Connect a permanent class to an academic session to allow section and enrollment setup.
            </p>
            <form onSubmit={handleCreateOffering} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Permanent Class</label>
                <select
                  required
                  value={offeringForm.class_id}
                  onChange={(e) => setOfferingForm({ ...offeringForm, class_id: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                >
                  <option value="">Select Class...</option>
                  {classes.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Academic Session</label>
                <select
                  required
                  value={offeringForm.academic_year_id}
                  onChange={(e) => setOfferingForm({ ...offeringForm, academic_year_id: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                >
                  <option value="">Select Academic Year...</option>
                  {academicYears.map((y) => (
                    <option key={y.id} value={y.id}>
                      {y.name} ({y.code}) — {y.status}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setIsOfferingModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Create Offering
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      

      {/* MODAL: NEW STREAM */}
      {isStreamModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">New Academic Stream</h3>
            <p className="text-xs text-slate-500 mb-5">Define a specialized track belonging to this school.</p>
            <form onSubmit={handleCreateStream} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Stream Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Science (PCM)"
                  value={streamForm.name}
                  onChange={(e) => setStreamForm({ ...streamForm, name: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Stream Code</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. SCI"
                  value={streamForm.code}
                  onChange={(e) => setStreamForm({ ...streamForm, code: e.target.value })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm font-mono text-slate-900 focus:bg-white"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Description (Optional)</label>
                <textarea
                  rows={2}
                  placeholder="Brief notes regarding subjects or curriculum..."
                  value={streamForm.description}
                  onChange={(e) => setStreamForm({ ...streamForm, description: e.target.value })}
                  className="w-full px-3.5 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                />
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setIsStreamModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Save Stream
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      

      {/* MODAL: NEW SECTION */}
      {isSectionModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Create Section</h3>
            <p className="text-xs text-slate-500 mb-5">
              Add a classroom section under a specific class offering.
            </p>
            <form onSubmit={handleCreateSection} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Academic Class Offering</label>
                <select
                  required
                  disabled={loading || offerings.length === 0}
                  value={sectionForm.class_offering_id}
                  onChange={(e) => setSectionForm({ ...sectionForm, class_offering_id: e.target.value, stream_id: "" })}
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white disabled:opacity-50"
                >
                  <option value="">
                    {loading ? "Loading offerings..." : offerings.length === 0 ? "No offerings configured" : "Select Offering..."}
                  </option>
                  {offerings.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.class_name} — {o.academic_year_name}
                    </option>
                  ))}
                </select>
              </div>

              {selectedClassForSection?.has_streams && (
                <div>
                  <label className="block text-xs font-semibold text-purple-700 uppercase mb-1">
                    Specialized Stream (Required)
                  </label>
                  <select
                    required
                    value={sectionForm.stream_id}
                    onChange={(e) => setSectionForm({ ...sectionForm, stream_id: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-purple-50/50 border border-purple-200 rounded-xl text-sm font-semibold text-purple-900 focus:bg-white"
                  >
                    <option value="">Select Stream...</option>
                    {streams.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name} ({s.code})
                      </option>
                    ))}
                  </select>
                </div>
              )}

      

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Section Name</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Section A"
                    value={sectionForm.name}
                    onChange={(e) => setSectionForm({ ...sectionForm, name: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Section Code</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. 10-A"
                    value={sectionForm.code}
                    onChange={(e) => setSectionForm({ ...sectionForm, code: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm font-mono text-slate-900 focus:bg-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Seat Capacity</label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={sectionForm.capacity}
                    onChange={(e) => setSectionForm({ ...sectionForm, capacity: parseInt(e.target.value) || 40 })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Room Number (Optional)</label>
                  <input
                    type="text"
                    placeholder="e.g. Room 102"
                    value={sectionForm.room_number}
                    onChange={(e) => setSectionForm({ ...sectionForm, room_number: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setIsSectionModalOpen(false)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs"
                >
                  Save Section
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: EDIT SECTION */}
      {editingSection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-lg w-full p-6 border border-slate-200/80">
            <h3 className="text-lg font-bold text-slate-900 mb-1">Edit Section</h3>
            <p className="text-xs text-slate-500 mb-5">
              Update section details, capacity limit, and classroom room number.
            </p>
            <form onSubmit={handleUpdateSection} className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Section Name</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Section A"
                    value={editSectionForm.name}
                    onChange={(e) => setEditSectionForm({ ...editSectionForm, name: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Section Code</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. 10A"
                    value={editSectionForm.code}
                    onChange={(e) => setEditSectionForm({ ...editSectionForm, code: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Capacity</label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={editSectionForm.capacity}
                    onChange={(e) => setEditSectionForm({ ...editSectionForm, capacity: parseInt(e.target.value) || 40 })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 uppercase mb-1">Room Number (Optional)</label>
                  <input
                    type="text"
                    placeholder="e.g. Room 102"
                    value={editSectionForm.room_number}
                    onChange={(e) => setEditSectionForm({ ...editSectionForm, room_number: e.target.value })}
                    className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-sm text-slate-900 focus:bg-white"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setEditingSection(null)}
                  className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={loading}
                  className="px-4 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-sm font-semibold shadow-xs disabled:opacity-50"
                >
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      




      

      {/* MODAL: DELETE / ARCHIVE CONFIRMATION */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-slate-200/80">
            <div className="w-12 h-12 rounded-2xl bg-rose-50 text-rose-600 flex items-center justify-center mb-4">
              <Trash2 className="w-6 h-6" />
            </div>
            <h3 className="text-lg font-bold text-slate-900 mb-2">Confirm {deleteTarget.type.toUpperCase()} Action</h3>
            <p className="text-sm text-slate-600 mb-4">
              Are you sure you want to proceed with <strong>{deleteTarget.name}</strong>?
            </p>
            <div className="p-3 bg-amber-50 border border-amber-200/80 rounded-xl mb-6">
              <p className="text-xs text-amber-800 font-medium">
                <strong>Data Protection Safeguard:</strong> If this entity is referenced by attendance, student enrollments, or historical marks, it will be safely <strong>Archived</strong> rather than deleted to preserve academic integrity.
              </p>
            </div>
            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="px-4 py-2.5 border border-slate-200 rounded-xl text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteConfirm}
                className="px-4 py-2.5 bg-rose-600 hover:bg-rose-700 text-white font-semibold rounded-xl text-sm shadow-xs"
              >
                Confirm
              </button>
            </div>
          </div>
        </div>
      )}

      
    </div>
  );
}
