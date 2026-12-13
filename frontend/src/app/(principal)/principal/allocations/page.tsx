"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  UserCheck,
  BookOpen,
  Users,
  Search,
  CheckCircle2,
  AlertCircle,
  X,
  Loader2,
  ChevronRight,
  ShieldCheck,
  Layers,
} from "lucide-react";

interface Teacher {
  id: string;
  name: string;
  employee_code: string;
  department?: string;
  specialization?: string;
  weekly_load?: number;
  current_class_teacher_section?: string | null;
  assigned_sections_count?: number;
}

function normalizeSubjectKey(term?: string | null): string {
  if (!term) return "";
  const t = term.toLowerCase().trim().replace(/[-_]/g, " ");
  const words = t.split(/\s+/).filter(Boolean);
  if (words.length === 0) return "";
  if (words.includes("social")) return "social_science";
  if (words.includes("computer") || words.includes("cs")) return "computer_science";
  if (words.some((w) => w.startsWith("math"))) return "mathematics";
  if (words.some((w) => w.startsWith("sci"))) return "science";
  if (words.some((w) => w.startsWith("kann"))) return "kannada";
  if (words.some((w) => w.startsWith("hind"))) return "hindi";
  if (words.some((w) => w.startsWith("eng"))) return "english";
  if (words.some((w) => w.startsWith("phy"))) return "physics";
  if (words.some((w) => w.startsWith("chem"))) return "chemistry";
  if (words.some((w) => w.startsWith("bio"))) return "biology";
  return words.join(" ");
}

interface SectionAllocation {
  id: string;
  name: string;
  class_id: string;
  class_name: string;
  student_count: number;
  class_teacher_id: string | null;
  class_teacher_name: string | null;
  subject_assignments_count: number;
  total_subjects_count: number;
}

interface SubjectItem {
  id: string;
  name: string;
  code: string;
  assigned_teacher_id: string | null;
  assigned_teacher_name: string | null;
}

export default function AllocationsPage() {
  const [sections, setSections] = useState<SectionAllocation[]>([]);
  const [teachers, setTeachers] = useState<Teacher[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [savingSectionId, setSavingSectionId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; message: string } | null>(null);

  // Drawer state for Subject Teacher Mapping
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedSection, setSelectedSection] = useState<SectionAllocation | null>(null);
  const [subjectList, setSubjectList] = useState<SubjectItem[]>([]);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerSaving, setDrawerSaving] = useState(false);
  const [subjectDraft, setSubjectDraft] = useState<Record<string, string>>({});

  useEffect(() => {
    fetchInitialData();
  }, []);

  const fetchInitialData = async () => {
    setLoading(true);
    try {
      const [secRes, teachRes] = await Promise.all([
        fetch("/api/v1/principal/allocations/sections"),
        fetch("/api/v1/principal/allocations/teachers-list"),
      ]);

      if (secRes.ok && teachRes.ok) {
        const secJson = await secRes.json();
        const teachJson = await teachRes.json();

        const rawSecs = Array.isArray(secJson) ? secJson : secJson.sections || [];
        const rawTeachers = Array.isArray(teachJson) ? teachJson : teachJson.teachers || [];

        const normalizedSecs: SectionAllocation[] = rawSecs.map((s: any) => ({
          id: s.section_id || s.id,
          name: s.section_name || s.name,
          class_id: s.class_id,
          class_name: s.class_name,
          student_count: s.enrolled_students ?? s.student_count ?? 0,
          class_teacher_id: s.class_teacher_id || null,
          class_teacher_name: s.class_teacher_name === "Unassigned" ? null : s.class_teacher_name,
          subject_assignments_count: s.assigned_subjects ?? s.subject_assignments_count ?? 0,
          total_subjects_count: s.total_subjects ?? s.total_subjects_count ?? 0,
        }));

        const normalizedTeachers: Teacher[] = rawTeachers.map((t: any) => ({
          id: t.user_id || t.id,
          name: t.name || t.full_name || "Faculty Member",
          employee_code: t.employee_code || "EMP",
          department: t.department || "Academics",
          specialization: t.specialization || t.department || "General",
          weekly_load: t.weekly_load ?? 0,
          current_class_teacher_section: t.current_class_teacher_section || t.assigned_class_teacher_section || null,
          assigned_sections_count: t.assigned_sections_count ?? 0,
        }));

        setSections(normalizedSecs);
        setTeachers(normalizedTeachers);
      } else {
        setFeedback({ type: "error", message: "Failed to load allocation datasets." });
      }
    } catch {
      setFeedback({ type: "error", message: "Network connection error." });
    } finally {
      setLoading(false);
    }
  };

  const handleClassTeacherChange = async (sectionId: string, newTeacherId: string) => {
    setSavingSectionId(sectionId);
    setFeedback(null);
    try {
      const res = await fetch(`/api/v1/principal/allocations/sections/${sectionId}/class-teacher`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ teacher_id: newTeacherId || null }),
      });

      if (res.ok) {
        const selectedTeacher = teachers.find((t) => t.id === newTeacherId);
        setSections((prev) =>
          prev.map((s) =>
            s.id === sectionId
              ? {
                  ...s,
                  class_teacher_id: newTeacherId || null,
                  class_teacher_name: selectedTeacher ? selectedTeacher.name : null,
                }
              : s
          )
        );
        // refresh teachers list to update badge
        const teachRes = await fetch("/api/v1/principal/allocations/teachers-list");
        if (teachRes.ok) {
          const teachJson = await teachRes.json();
          const rawTeachers = Array.isArray(teachJson) ? teachJson : teachJson.teachers || [];
          setTeachers(
            rawTeachers.map((t: any) => ({
              id: t.user_id || t.id,
              name: t.name || t.full_name || "Faculty Member",
              employee_code: t.employee_code || "EMP",
              department: t.department || "Academics",
              specialization: t.specialization || t.department || "General",
              weekly_load: t.weekly_load ?? 0,
              current_class_teacher_section: t.current_class_teacher_section || t.assigned_class_teacher_section || null,
              assigned_sections_count: t.assigned_sections_count ?? 0,
            }))
          );
        }

        setFeedback({
          type: "success",
          message: newTeacherId
            ? `Assigned ${selectedTeacher?.name} as Class Teacher.`
            : "Class Teacher assignment cleared.",
        });
      } else {
        const err = await res.json();
        setFeedback({ type: "error", message: err.detail || "Could not update assignment." });
      }
    } catch {
      setFeedback({ type: "error", message: "Update operation failed." });
    } finally {
      setSavingSectionId(null);
      setTimeout(() => setFeedback(null), 4000);
    }
  };

  const openSubjectDrawer = async (section: SectionAllocation) => {
    setSelectedSection(section);
    setDrawerOpen(true);
    setDrawerLoading(true);
    try {
      const res = await fetch(`/api/v1/principal/allocations/sections/${section.id}/subjects`);
      if (res.ok) {
        const data = await res.json();
        const subjects: SubjectItem[] = (data.subjects || []).map((s: any) => ({
          id: s.offering_id || s.id,
          name: s.subject_name || s.name,
          code: s.subject_code || s.code,
          assigned_teacher_id: s.teacher_id || s.assigned_teacher_id || null,
          assigned_teacher_name: s.teacher_name || s.assigned_teacher_name || null,
        }));
        setSubjectList(subjects);
        const draft: Record<string, string> = {};
        subjects.forEach((s) => {
          draft[s.id] = s.assigned_teacher_id || "";
        });
        setSubjectDraft(draft);
      }
    } catch {
      setFeedback({ type: "error", message: "Could not load subject curriculum." });
    } finally {
      setDrawerLoading(false);
    }
  };

  const saveSubjectAllocations = async () => {
    if (!selectedSection) return;
    setDrawerSaving(true);
    try {
      const payload = {
        assignments: Object.entries(subjectDraft).map(([offering_id, teacher_id]) => ({
          offering_id,
          teacher_id: teacher_id || null,
        })),
      };

      const res = await fetch(`/api/v1/principal/allocations/sections/${selectedSection.id}/subjects`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (res.ok) {
        setDrawerOpen(false);
        setFeedback({
          type: "success",
          message: `Updated subject teachers for ${selectedSection.class_name} - ${selectedSection.name}.`,
        });
        fetchInitialData();
      } else {
        const err = await res.json();
        setFeedback({ type: "error", message: err.detail || "Subject mapping failed." });
      }
    } catch {
      setFeedback({ type: "error", message: "Failed to persist subject mapping." });
    } finally {
      setDrawerSaving(false);
    }
  };

  // Group sections by Class
  const groupedSections = useMemo(() => {
    const filtered = sections.filter((s) => {
      if (!searchQuery) return true;
      const q = searchQuery.toLowerCase();
      return (
        s.class_name.toLowerCase().includes(q) ||
        s.name.toLowerCase().includes(q) ||
        (s.class_teacher_name && s.class_teacher_name.toLowerCase().includes(q))
      );
    });

    const groups: Record<string, SectionAllocation[]> = {};
    filtered.forEach((sec) => {
      if (!groups[sec.class_name]) groups[sec.class_name] = [];
      groups[sec.class_name].push(sec);
    });
    return groups;
  }, [sections, searchQuery]);

  const totalAssignedClassTeachers = sections.filter((s) => s.class_teacher_id).length;

  return (
    <div className="space-y-6">
      {/* Header bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight flex items-center gap-2">
            <UserCheck className="w-5 h-5 text-indigo-600" />
            Faculty Allocation Matrix
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Assign active Class Teachers and configure Subject Faculty mappings for Academic Session 2026-2027.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="bg-indigo-50/70 border border-indigo-100 rounded-xl px-3.5 py-1.5 flex items-center gap-2 text-xs font-semibold text-indigo-800">
            <ShieldCheck className="w-4 h-4 text-indigo-600" />
            <span>Class Teachers: {totalAssignedClassTeachers} / {sections.length}</span>
          </div>
        </div>
      </div>

      {/* Global alert feedback */}
      {feedback && (
        <div
          className={`p-3.5 rounded-xl border flex items-center justify-between text-xs font-medium transition-all ${
            feedback.type === "success"
              ? "bg-emerald-50/80 border-emerald-200 text-emerald-800"
              : "bg-rose-50/80 border-rose-200 text-rose-800"
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === "success" ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            )}
            <span>{feedback.message}</span>
          </div>
          <button onClick={() => setFeedback(null)} className="text-slate-400 hover:text-slate-600">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Search & filter bar */}
      <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs flex items-center gap-3">
        <Search className="w-4 h-4 text-slate-400" />
        <input
          type="text"
          placeholder="Filter classes, sections, or teacher names..."
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="w-full text-xs bg-transparent border-none outline-hidden placeholder:text-slate-400 text-slate-800"
        />
        {searchQuery && (
          <button onClick={() => setSearchQuery("")} className="text-xs text-slate-400 hover:text-slate-600">
            Clear
          </button>
        )}
      </div>

      {/* Allocation Matrix Table */}
      {loading ? (
        <div className="bg-white border border-slate-200/80 rounded-2xl p-16 flex flex-col items-center justify-center shadow-xs">
          <Loader2 className="w-7 h-7 text-indigo-600 animate-spin mb-3" />
          <p className="text-xs text-slate-500 font-medium">Loading session allocations...</p>
        </div>
      ) : Object.keys(groupedSections).length === 0 ? (
        <div className="bg-white border border-slate-200/80 rounded-2xl p-12 text-center shadow-xs">
          <Layers className="w-10 h-10 text-slate-300 mx-auto mb-2" />
          <h3 className="text-sm font-semibold text-slate-800">No matching sections found</h3>
          <p className="text-xs text-slate-400 mt-1">Try refining search criteria.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {Object.entries(groupedSections).map(([className, classSecs]) => (
            <div key={className} className="bg-white border border-slate-200/80 rounded-2xl overflow-hidden shadow-xs">
              <div className="bg-slate-50/70 px-5 py-3 border-b border-slate-200/80 flex items-center justify-between">
                <span className="text-xs font-bold text-slate-800 uppercase tracking-wider">{className}</span>
                <span className="text-[11px] font-medium text-slate-500">
                  {classSecs.length} {classSecs.length === 1 ? "Section" : "Sections"}
                </span>
              </div>

              <div className="divide-y divide-slate-100">
                {classSecs.map((sec) => (
                  <div
                    key={sec.id}
                    className="p-4 px-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4 hover:bg-slate-50/40 transition-colors"
                  >
                    <div className="flex items-center gap-4 min-w-[200px]">
                      <div className="w-9 h-9 rounded-xl bg-indigo-50 border border-indigo-100/60 flex items-center justify-center text-indigo-600 font-bold text-xs">
                        {sec.name.replace("Section ", "")}
                      </div>
                      <div>
                        <div className="text-xs font-semibold text-slate-900">{sec.name}</div>
                        <div className="text-[11px] text-slate-400 flex items-center gap-1.5 mt-0.5">
                          <Users className="w-3 h-3 text-slate-400" />
                          <span>{sec.student_count} Enrolled</span>
                        </div>
                      </div>
                    </div>

                    {/* Class Teacher Allocation Dropdown */}
                    <div className="flex-1 max-w-sm">
                      <label className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 block mb-1">
                        Class Teacher
                      </label>
                      <div className="relative">
                        <select
                          disabled={savingSectionId === sec.id}
                          value={sec.class_teacher_id || ""}
                          onChange={(e) => handleClassTeacherChange(sec.id, e.target.value)}
                          className={`w-full text-xs font-medium rounded-xl border px-3 py-2 bg-white appearance-none outline-hidden transition-all ${
                            sec.class_teacher_id
                              ? "border-emerald-200 text-emerald-900 bg-emerald-50/30 focus:border-emerald-500"
                              : "border-slate-200 text-slate-500 focus:border-indigo-500"
                          } ${savingSectionId === sec.id ? "opacity-50 cursor-wait" : ""}`}
                        >
                          <option value="">— Unassigned —</option>
                          {teachers
                            .filter(
                              (t) =>
                                !t.current_class_teacher_section ||
                                t.id === sec.class_teacher_id
                            )
                            .map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.name} ({t.employee_code})
                              </option>
                            ))}
                        </select>
                        {savingSectionId === sec.id && (
                          <Loader2 className="w-3.5 h-3.5 text-indigo-600 animate-spin absolute right-3 top-2.5" />
                        )}
                      </div>
                    </div>

                    {/* Subject Mappings Status & Trigger */}
                    <div className="flex items-center justify-between lg:justify-end gap-3 min-w-[240px]">
                      <div className="text-right">
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 block">
                          Subject Mapping
                        </span>
                        <span className="text-xs font-semibold text-slate-700">
                          {sec.subject_assignments_count} / {sec.total_subjects_count} Assigned
                        </span>
                      </div>

                      <button
                        onClick={() => openSubjectDrawer(sec)}
                        className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium rounded-xl border border-slate-200 hover:border-indigo-200 hover:bg-indigo-50/40 text-slate-700 hover:text-indigo-600 transition-colors"
                      >
                        <BookOpen className="w-3.5 h-3.5" />
                        <span>Subjects</span>
                        <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Slide-over Drawer for Subject Mapping */}
      {drawerOpen && selectedSection && (
        <div className="fixed inset-0 z-50 overflow-hidden flex justify-end">
          <div className="fixed inset-0 bg-slate-900/30 backdrop-blur-xs transition-opacity" onClick={() => setDrawerOpen(false)} />
          <div className="relative w-full max-w-md bg-white shadow-2xl h-full flex flex-col z-10 animate-in slide-in-from-right duration-200">
            {/* Drawer Header */}
            <div className="p-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/70">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Subject Faculty Mapping
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  {selectedSection.class_name} • {selectedSection.name}
                </p>
              </div>
              <button
                onClick={() => setDrawerOpen(false)}
                className="w-8 h-8 rounded-lg flex items-center justify-center text-slate-400 hover:text-slate-600 hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Drawer Content */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {drawerLoading ? (
                <div className="py-20 flex flex-col items-center justify-center">
                  <Loader2 className="w-6 h-6 text-indigo-600 animate-spin mb-2" />
                  <p className="text-xs text-slate-500">Loading curriculum offerings...</p>
                </div>
              ) : subjectList.length === 0 ? (
                <div className="text-center py-16 text-slate-400 text-xs">
                  No subjects configured for this class level.
                </div>
              ) : (
                subjectList.map((sub) => {
                  const assignedTeacherId = subjectDraft[sub.id] || "";
                  const normSubj = normalizeSubjectKey(sub.name) || normalizeSubjectKey(sub.code);
                  const qualifiedTeachers = teachers.filter((t) => {
                    const normSpec = normalizeSubjectKey(t.specialization) || normalizeSubjectKey(t.department);
                    return normSubj && normSpec && normSubj === normSpec;
                  });

                  return (
                    <div key={sub.id} className="p-3.5 rounded-xl border border-slate-200/80 bg-white space-y-2">
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="text-xs font-bold text-slate-900">{sub.name}</div>
                          <div className="text-[10px] font-mono text-slate-400">{sub.code}</div>
                        </div>
                        <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 font-medium">
                          {qualifiedTeachers.length} {qualifiedTeachers.length === 1 ? "Teacher" : "Teachers"} Qualified
                        </span>
                      </div>

                      <select
                        value={assignedTeacherId}
                        onChange={(e) =>
                          setSubjectDraft((prev) => ({
                            ...prev,
                            [sub.id]: e.target.value,
                          }))
                        }
                        className="w-full text-xs font-medium rounded-lg border border-slate-200 px-2.5 py-1.5 bg-slate-50/50 text-slate-800 outline-hidden focus:border-indigo-500 focus:bg-white"
                      >
                        <option value="">— No Subject Teacher Assigned —</option>
                        {qualifiedTeachers.length === 0 ? (
                          <option value="" disabled>
                            No registered faculty specialized in {sub.name}
                          </option>
                        ) : (
                          qualifiedTeachers.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.name} ({t.employee_code} • {t.specialization || t.department}) [Assigned: {t.assigned_sections_count || 0} Sections]
                            </option>
                          ))
                        )}
                      </select>
                    </div>
                  );
                })
              )}
            </div>

            {/* Drawer Footer */}
            <div className="p-4 border-t border-slate-100 bg-slate-50/70 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="px-4 py-2 text-xs font-medium text-slate-600 hover:text-slate-800 rounded-xl hover:bg-slate-200/60"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={drawerSaving || drawerLoading}
                onClick={saveSubjectAllocations}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl shadow-xs transition-colors disabled:opacity-50"
              >
                {drawerSaving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                <span>Save All Mappings</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
