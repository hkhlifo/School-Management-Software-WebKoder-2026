"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  BookOpen,
  Layers,
  CheckCircle2,
  AlertCircle,
  Search,
  Loader2,
  Lock,
  Eye,
  ShieldCheck,
  Check,
  X,
  Filter,
  Plus,
  Trash2,
  Sparkles,
} from "lucide-react";

interface ClassItem {
  id: string;
  name: string;
  code: string;
  section_count: number;
  mapped_subjects_count: number;
}

interface SectionItem {
  id: string;
  name: string;
}

interface SubjectItem {
  id: string;
  name: string;
  code: string;
  department: string;
  is_mapped?: boolean;
  is_core?: boolean;
}

interface InheritedSubject {
  subject_id: string;
  name: string;
  code: string;
  department: string;
  is_core: boolean;
  inherited_from_class_name: string;
}

export default function PrincipalSubjectsPage() {
  const [classes, setClasses] = useState<ClassItem[]>([]);
  const [selectedClassId, setSelectedClassId] = useState<string>("");
  const [loadingClasses, setLoadingClasses] = useState(true);

  // Class subjects details
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [availableSubjects, setAvailableSubjects] = useState<SubjectItem[]>([]);
  const [selectedSubjectIds, setSelectedSubjectIds] = useState<Set<string>>(new Set());
  const [inheritingSections, setInheritingSections] = useState<SectionItem[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [deptFilter, setDeptFilter] = useState("all");

  // Save state
  const [isSaving, setIsSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; message: string } | null>(null);

  // Create Subject Modal
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [newSubName, setNewSubName] = useState("");
  const [newSubCode, setNewSubCode] = useState("");
  const [newSubDept, setNewSubDept] = useState("General");
  const [newSubIsCore, setNewSubIsCore] = useState(true);
  const [isSubmittingNew, setIsSubmittingNew] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Delete state
  const [deletingSubjectId, setDeletingSubjectId] = useState<string | null>(null);

  // Section Read-Only Inspection Modal
  const [inspectSection, setInspectSection] = useState<SectionItem | null>(null);
  const [inheritedList, setInheritedList] = useState<InheritedSubject[]>([]);
  const [loadingInherited, setLoadingInherited] = useState(false);

  // Load classes on mount
  useEffect(() => {
    fetchClasses();
  }, []);

  const fetchClasses = async () => {
    setLoadingClasses(true);
    try {
      const res = await fetch("/api/v1/principal/classes");
      if (res.ok) {
        const data = await res.json();
        const list: ClassItem[] = data.classes || [];
        setClasses(list);
        if (list.length > 0 && !selectedClassId) {
          setSelectedClassId(list[0].id);
        }
      } else {
        setFeedback({ type: "error", message: "Failed to load academic classes." });
      }
    } catch {
      setFeedback({ type: "error", message: "Network connection error loading classes." });
    } finally {
      setLoadingClasses(false);
    }
  };

  // Load mapping for selected class
  useEffect(() => {
    if (!selectedClassId) return;
    fetchClassSubjects(selectedClassId);
  }, [selectedClassId]);

  const fetchClassSubjects = async (classId: string) => {
    setLoadingDetails(true);
    try {
      const res = await fetch(`/api/v1/principal/classes/${classId}/subjects`);
      if (res.ok) {
        const data = await res.json();
        const allSubjects: SubjectItem[] = data.available_global_subjects || [];
        const mappedList: any[] = data.mapped_subjects || [];
        const mappedSet = new Set<string>(mappedList.map((m) => m.subject_id || m.id));

        setAvailableSubjects(allSubjects);
        setSelectedSubjectIds(mappedSet);
        setInheritingSections(data.inheriting_sections || []);
      } else {
        setFeedback({ type: "error", message: "Failed to load class curriculum." });
      }
    } catch {
      setFeedback({ type: "error", message: "Network error loading class curriculum." });
    } finally {
      setLoadingDetails(false);
    }
  };

  const handleToggleSubject = (subjectId: string) => {
    setSelectedSubjectIds((prev) => {
      const next = new Set(prev);
      if (next.has(subjectId)) {
        next.delete(subjectId);
      } else {
        next.add(subjectId);
      }
      return next;
    });
  };

  const handleSelectAll = () => {
    const allIds = new Set(availableSubjects.map((s) => s.id));
    setSelectedSubjectIds(allIds);
  };

  const handleClearAll = () => {
    setSelectedSubjectIds(new Set());
  };

  const handleSaveClassMapping = async () => {
    if (!selectedClassId) return;
    setIsSaving(true);
    setFeedback(null);

    try {
      const payload = {
        subject_ids: Array.from(selectedSubjectIds),
      };

      const res = await fetch(`/api/v1/principal/classes/${selectedClassId}/subjects`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (res.ok) {
        setFeedback({
          type: "success",
          message: data.message || "Class subjects successfully updated.",
        });
        setClasses((prev) =>
          prev.map((c) =>
            c.id === selectedClassId
              ? { ...c, mapped_subjects_count: selectedSubjectIds.size }
              : c
          )
        );
      } else {
        setFeedback({
          type: "error",
          message: data.detail || "Failed to update class curriculum.",
        });
      }
    } catch {
      setFeedback({
        type: "error",
        message: "Network error persisting class curriculum.",
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleCreateSubject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSubName.trim() || !newSubCode.trim()) {
      setCreateError("Subject name and code are required.");
      return;
    }
    setIsSubmittingNew(true);
    setCreateError(null);

    try {
      const res = await fetch("/api/v1/principal/subjects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newSubName.trim(),
          code: newSubCode.trim().toUpperCase(),
          department: newSubDept.trim() || "General",
          is_core: newSubIsCore,
        }),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Failed to create subject.");
      }

      const created: SubjectItem = data.subject;
      setAvailableSubjects((prev) =>
        [...prev, created].sort((a, b) => a.name.localeCompare(b.name))
      );
      setSelectedSubjectIds((prev) => new Set(prev).add(created.id));
      setIsCreateModalOpen(false);
      setNewSubName("");
      setNewSubCode("");
      setNewSubDept("General");
      setNewSubIsCore(true);
      setFeedback({
        type: "success",
        message: `Subject "${created.name}" (${created.code}) created and added to curriculum. Click "Save Curriculum" to persist.`,
      });
    } catch (err: unknown) {
      setCreateError(err instanceof Error ? err.message : "Error creating subject.");
    } finally {
      setIsSubmittingNew(false);
    }
  };

  const handleDeleteSubject = async (e: React.MouseEvent, subjectId: string, subjectName: string) => {
    e.stopPropagation();
    if (
      !confirm(
        `Are you sure you want to delete subject "${subjectName}"? It will be removed from all class curricula.`
      )
    ) {
      return;
    }
    setDeletingSubjectId(subjectId);

    try {
      const res = await fetch(`/api/v1/principal/subjects/${subjectId}`, {
        method: "DELETE",
      });
      if (res.ok) {
        setAvailableSubjects((prev) => prev.filter((s) => s.id !== subjectId));
        setSelectedSubjectIds((prev) => {
          const next = new Set(prev);
          next.delete(subjectId);
          return next;
        });
        setFeedback({
          type: "success",
          message: `Subject "${subjectName}" removed successfully.`,
        });
      } else {
        const data = await res.json();
        setFeedback({
          type: "error",
          message: data.detail || "Failed to delete subject.",
        });
      }
    } catch {
      setFeedback({ type: "error", message: "Network error deleting subject." });
    } finally {
      setDeletingSubjectId(null);
    }
  };

  const handleInspectSection = async (section: SectionItem) => {
    setInspectSection(section);
    setLoadingInherited(true);
    try {
      const res = await fetch(`/api/v1/principal/sections/${section.id}/subjects`);
      if (res.ok) {
        const data = await res.json();
        setInheritedList(data.inherited_subjects || []);
      } else {
        setFeedback({ type: "error", message: "Could not fetch section curriculum." });
      }
    } catch {
      setFeedback({ type: "error", message: "Network error inspecting section." });
    } finally {
      setLoadingInherited(false);
    }
  };

  const departments = useMemo(() => {
    const set = new Set<string>();
    availableSubjects.forEach((s) => {
      if (s.department) set.add(s.department);
    });
    return Array.from(set).sort();
  }, [availableSubjects]);

  const filteredSubjects = useMemo(() => {
    return availableSubjects.filter((s) => {
      const matchesSearch =
        searchQuery === "" ||
        s.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
        s.code.toLowerCase().includes(searchQuery.toLowerCase());
      const matchesDept = deptFilter === "all" || s.department === deptFilter;
      return matchesSearch && matchesDept;
    });
  }, [availableSubjects, searchQuery, deptFilter]);

  const selectedClass = classes.find((c) => c.id === selectedClassId);

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">
              Subject Management &amp; Class Mapping
            </h1>
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100 flex items-center gap-1">
              <ShieldCheck className="w-3 h-3 text-indigo-600" />
              Principal Authority
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Create institutional subjects and configure Class curriculum distribution. All sections strictly inherit their parent Class's mapping.
          </p>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => {
              setCreateError(null);
              setIsCreateModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold shadow-xs transition-all cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            <span>Create Subject</span>
          </button>

          {selectedClass && (
            <button
              onClick={handleSaveClassMapping}
              disabled={isSaving || loadingDetails}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-xs transition-all disabled:opacity-50 cursor-pointer"
            >
              {isSaving ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Check className="w-3.5 h-3.5" />
              )}
              <span>Save {selectedClass.name} Curriculum</span>
            </button>
          )}
        </div>
      </div>

      {/* Feedback Banner */}
      {feedback && (
        <div
          className={`p-3.5 rounded-xl text-xs font-medium flex items-center gap-2.5 transition-all ${
            feedback.type === "success"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "bg-rose-50 text-rose-800 border border-rose-200"
          }`}
        >
          {feedback.type === "success" ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          ) : (
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
          )}
          <span>{feedback.message}</span>
        </div>
      )}

      {/* Main Two-Column Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Column: Permanent Classes Selector */}
        <div className="lg:col-span-4 space-y-3">
          <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs">
            <div className="flex items-center justify-between mb-3 px-1">
              <span className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-600" />
                Permanent Classes
              </span>
              <span className="text-[11px] font-semibold text-slate-400">
                {classes.length} Total
              </span>
            </div>

            {loadingClasses ? (
              <div className="py-12 flex flex-col items-center justify-center">
                <Loader2 className="w-6 h-6 text-indigo-600 animate-spin mb-2" />
                <p className="text-xs text-slate-400 font-medium">Loading classes...</p>
              </div>
            ) : (
              <div className="space-y-1.5 max-h-[620px] overflow-y-auto pr-1">
                {classes.map((cls) => {
                  const isSelected = cls.id === selectedClassId;
                  return (
                    <button
                      key={cls.id}
                      onClick={() => setSelectedClassId(cls.id)}
                      className={`w-full text-left p-3 rounded-xl border transition-all flex items-center justify-between cursor-pointer ${
                        isSelected
                          ? "bg-indigo-50/70 border-indigo-200 shadow-xs"
                          : "bg-white border-slate-100 hover:bg-slate-50 hover:border-slate-200"
                      }`}
                    >
                      <div>
                        <div
                          className={`text-xs font-bold ${
                            isSelected ? "text-indigo-950" : "text-slate-800"
                          }`}
                        >
                          {cls.name}
                        </div>
                        <div className="text-[10px] text-slate-400 mt-0.5">
                          {cls.section_count} {cls.section_count === 1 ? "Section" : "Sections"} inheriting
                        </div>
                      </div>
                      <div className="text-right">
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                            isSelected
                              ? "bg-indigo-600 text-white"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {isSelected ? selectedSubjectIds.size : cls.mapped_subjects_count} Subjects
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Class Mapping Workspace */}
        <div className="lg:col-span-8 space-y-4">
          {selectedClass && (
            <>
              {/* Class Header & Inheriting Sections Banner */}
              <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h2 className="text-base font-bold text-slate-900">
                      {selectedClass.name} Curriculum Allocation
                    </h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Toggle subjects to include in {selectedClass.name}. All child sections automatically inherit this mapping.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-indigo-600 px-3 py-1 bg-indigo-50 border border-indigo-100 rounded-xl">
                      {selectedSubjectIds.size} / {availableSubjects.length} Selected
                    </span>
                  </div>
                </div>

                {/* Inheriting Sections Read-Only Pills */}
                <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center gap-2">
                  <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider flex items-center gap-1">
                    <Lock className="w-3 h-3 text-slate-400" />
                    Strict Section Inheritance:
                  </span>
                  {inheritingSections.length === 0 ? (
                    <span className="text-xs text-slate-400 italic">No sections created under this class.</span>
                  ) : (
                    inheritingSections.map((sec) => (
                      <button
                        key={sec.id}
                        onClick={() => handleInspectSection(sec)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium bg-slate-50 hover:bg-slate-100 text-slate-700 border border-slate-200 transition-colors cursor-pointer"
                        title="Click to view Read-Only Section Curriculum"
                      >
                        <Eye className="w-3 h-3 text-slate-400" />
                        <span>{sec.name}</span>
                        <span className="text-[10px] text-emerald-600 bg-emerald-50 px-1 rounded-xs">Inherited</span>
                      </button>
                    ))
                  )}
                </div>
              </div>

              {/* Filters & Quick Controls */}
              <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs flex flex-col sm:flex-row items-center justify-between gap-3">
                <div className="flex items-center gap-3 w-full sm:w-auto flex-1">
                  <div className="relative flex-1 max-w-xs">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-3" />
                    <input
                      type="text"
                      placeholder="Search subjects or code..."
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      className="w-full text-xs pl-8 pr-3 py-2 bg-slate-50 border border-slate-200 rounded-xl outline-hidden focus:border-indigo-500 focus:bg-white text-slate-800"
                    />
                  </div>

                  <div className="flex items-center gap-1.5">
                    <Filter className="w-3.5 h-3.5 text-slate-400" />
                    <select
                      value={deptFilter}
                      onChange={(e) => setDeptFilter(e.target.value)}
                      className="text-xs px-2.5 py-2 bg-slate-50 border border-slate-200 rounded-xl text-slate-700 outline-hidden focus:border-indigo-500"
                    >
                      <option value="all">All Departments</option>
                      {departments.map((dept) => (
                        <option key={dept} value={dept}>
                          {dept}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="flex items-center gap-2 self-end sm:self-auto">
                  <button
                    onClick={handleSelectAll}
                    type="button"
                    className="px-2.5 py-1.5 text-xs font-medium text-indigo-600 hover:bg-indigo-50 rounded-lg transition-colors cursor-pointer"
                  >
                    Select All
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    onClick={handleClearAll}
                    type="button"
                    className="px-2.5 py-1.5 text-xs font-medium text-slate-500 hover:bg-slate-100 rounded-lg transition-colors cursor-pointer"
                  >
                    Clear All
                  </button>
                </div>
              </div>

              {/* Subject Grid with Toggle Controls */}
              {loadingDetails ? (
                <div className="bg-white border border-slate-200/80 rounded-2xl p-16 flex flex-col items-center justify-center shadow-xs">
                  <Loader2 className="w-7 h-7 text-indigo-600 animate-spin mb-3" />
                  <p className="text-xs text-slate-500 font-medium">Loading subjects repository...</p>
                </div>
              ) : filteredSubjects.length === 0 ? (
                <div className="bg-white border border-slate-200/80 rounded-2xl p-12 text-center shadow-xs">
                  <BookOpen className="w-8 h-8 text-slate-300 mx-auto mb-2" />
                  <h4 className="text-xs font-semibold text-slate-700">No subjects found</h4>
                  <p className="text-[11px] text-slate-400 mt-0.5">Click &ldquo;Create Subject&rdquo; above to add a new subject.</p>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {filteredSubjects.map((sub) => {
                    const isMapped = selectedSubjectIds.has(sub.id);

                    return (
                      <div
                        key={sub.id}
                        onClick={() => handleToggleSubject(sub.id)}
                        className={`p-3.5 rounded-xl border transition-all cursor-pointer flex items-center justify-between gap-3 ${
                          isMapped
                            ? "bg-indigo-50/40 border-indigo-200 shadow-2xs hover:border-indigo-300"
                            : "bg-white border-slate-200/80 hover:border-slate-300 hover:bg-slate-50/50"
                        }`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div
                            className={`w-5 h-5 rounded-md flex items-center justify-center shrink-0 border transition-colors ${
                              isMapped
                                ? "bg-indigo-600 border-indigo-600 text-white"
                                : "border-slate-300 bg-white"
                            }`}
                          >
                            {isMapped && <Check className="w-3.5 h-3.5 stroke-[3]" />}
                          </div>

                          <div className="min-w-0">
                            <div className="text-xs font-bold text-slate-900 truncate">
                              {sub.name}
                            </div>
                            <div className="text-[10px] text-slate-400 flex items-center gap-2 mt-0.5">
                              <span className="font-mono bg-slate-100 px-1 py-0.2 rounded text-slate-700">{sub.code}</span>
                              <span>•</span>
                              <span>{sub.department}</span>
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <span
                            className={`text-[10px] font-semibold px-2 py-0.5 rounded-full shrink-0 ${
                              isMapped
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-100"
                                : "bg-slate-100 text-slate-500"
                            }`}
                          >
                            {isMapped ? "Included" : "Excluded"}
                          </span>
                          <button
                            type="button"
                            onClick={(e) => handleDeleteSubject(e, sub.id, sub.name)}
                            disabled={deletingSubjectId === sub.id}
                            className="p-1 text-slate-300 hover:text-rose-600 hover:bg-rose-50 rounded-md transition-colors cursor-pointer"
                            title="Delete subject"
                          >
                            {deletingSubjectId === sub.id ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="w-3.5 h-3.5" />
                            )}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Create Subject Modal */}
      {isCreateModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 max-w-md w-full overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            <div className="p-5 border-b border-slate-100 bg-slate-50/80 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="p-2 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600">
                  <BookOpen className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Create New Subject</h3>
                  <p className="text-[11px] text-slate-500">Define a custom institutional subject</p>
                </div>
              </div>
              <button
                onClick={() => setIsCreateModalOpen(false)}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-400 hover:text-slate-600 hover:bg-slate-200/50 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreateSubject} className="p-5 space-y-4">
              {createError && (
                <div className="p-3 bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-xl flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>{createError}</span>
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Subject Name
                </label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Artificial Intelligence, French, EVS"
                  value={newSubName}
                  onChange={(e) => setNewSubName(e.target.value)}
                  className="w-full text-xs px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 focus:outline-none focus:border-indigo-500 focus:bg-white"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Subject Code
                  </label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. AI, FRN, EVS"
                    value={newSubCode}
                    onChange={(e) => setNewSubCode(e.target.value.toUpperCase())}
                    className="w-full text-xs px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 font-mono uppercase focus:outline-none focus:border-indigo-500 focus:bg-white"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Department
                  </label>
                  <select
                    value={newSubDept}
                    onChange={(e) => setNewSubDept(e.target.value)}
                    className="w-full text-xs px-3 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 focus:outline-none focus:border-indigo-500 focus:bg-white"
                  >
                    <option value="General">General</option>
                    <option value="STEM">STEM</option>
                    <option value="Languages">Languages</option>
                    <option value="Humanities">Humanities</option>
                    <option value="Technology">Technology</option>
                    <option value="Arts">Arts</option>
                    <option value="Athletics">Athletics</option>
                  </select>
                </div>
              </div>

              <div className="flex items-center gap-3 pt-1">
                <input
                  type="checkbox"
                  id="core_subject"
                  checked={newSubIsCore}
                  onChange={(e) => setNewSubIsCore(e.target.checked)}
                  className="w-4 h-4 rounded text-indigo-600 focus:ring-indigo-500"
                />
                <label htmlFor="core_subject" className="text-xs text-slate-700 font-medium">
                  Core curriculum subject (Compulsory)
                </label>
              </div>

              <div className="pt-3 border-t border-slate-100 flex items-center justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setIsCreateModalOpen(false)}
                  className="px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 rounded-xl transition-colors cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingNew}
                  className="inline-flex items-center gap-1.5 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-xl shadow-xs transition-colors disabled:opacity-50 cursor-pointer"
                >
                  {isSubmittingNew ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
                  <span>Create Subject</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Section Read-Only Inspection Modal */}
      {inspectSection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs">
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 max-w-lg w-full overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            {/* Modal Header */}
            <div className="p-5 border-b border-slate-100 bg-slate-50/80 flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-sm font-bold text-slate-900">
                    Section Curriculum (Read-Only)
                  </h3>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                    <Lock className="w-2.5 h-2.5" />
                    Strictly Inherited
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-0.5">
                  Target: {selectedClass?.name} • {inspectSection.name}
                </p>
              </div>
              <button
                onClick={() => setInspectSection(null)}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-400 hover:text-slate-600 hover:bg-slate-200/50 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Modal Content */}
            <div className="p-5 max-h-[460px] overflow-y-auto">
              {loadingInherited ? (
                <div className="py-12 flex flex-col items-center justify-center">
                  <Loader2 className="w-6 h-6 text-indigo-600 animate-spin mb-2" />
                  <p className="text-xs text-slate-400 font-medium">Resolving inherited subjects...</p>
                </div>
              ) : inheritedList.length === 0 ? (
                <div className="py-8 text-center text-slate-400 text-xs">
                  No subjects currently mapped to parent {selectedClass?.name}.
                </div>
              ) : (
                <div className="space-y-2">
                  {inheritedList.map((sub) => (
                    <div
                      key={sub.subject_id}
                      className="p-3 bg-slate-50 border border-slate-200/80 rounded-xl flex items-center justify-between"
                    >
                      <div>
                        <div className="text-xs font-bold text-slate-800">{sub.name}</div>
                        <div className="text-[10px] text-slate-400 mt-0.5">
                          {sub.code} • {sub.department}
                        </div>
                      </div>
                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-200/60 text-slate-600">
                        {sub.is_core ? "Core" : "Elective"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Modal Footer */}
            <div className="p-4 border-t border-slate-100 bg-slate-50/50 flex items-center justify-end">
              <button
                onClick={() => setInspectSection(null)}
                className="px-4 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-200 rounded-xl hover:bg-slate-50 transition-colors cursor-pointer"
              >
                Close Inspection
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
