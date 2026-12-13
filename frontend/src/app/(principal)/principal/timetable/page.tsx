"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  Calendar,
  Clock,
  User,
  BookOpen,
  Filter,
  CheckCircle2,
  AlertTriangle,
  X,
  Loader2,
  Plus,
  Trash2,
  Check,
  CalendarDays,
  Settings2,
  Layers,
  ArrowRight,
  Sparkles,
} from "lucide-react";

interface SectionItem {
  id: string;
  name: string;
  class_id: string;
  class_name: string;
}

interface TeacherItem {
  id: string;
  full_name: string;
  employee_code: string;
}

interface PeriodInfo {
  period_number: number;
  slot_id: string;
  name: string;
  slot_type: "ACADEMIC" | "BREAK" | "ASSEMBLY" | "ACTIVITY" | "OTHER";
  start_time: string;
  end_time: string;
  time_range: string;
}

interface BellScheduleMeta {
  template_id: string | null;
  template_name: string;
  slot_count: number;
}

interface TimetableSlot {
  id: string;
  day_of_week: number;
  period_number: number;
  offering_id: string | null;
  subject_name: string | null;
  subject_code: string | null;
  teacher_id: string | null;
  teacher_name: string | null;
  room?: string | null;
}

interface TeacherScheduleSlot {
  id: string;
  day_of_week: number;
  period_number: number;
  start_time: string;
  end_time: string;
  section_id: string;
  class_name: string;
  section_name: string;
  subject_name: string | null;
}

interface SectionSubject {
  id: string;
  name: string;
  code: string;
  assigned_teacher_id: string | null;
  assigned_teacher_name: string | null;
}

interface BellScheduleSlotInput {
  name: string;
  slot_type: "ACADEMIC" | "BREAK" | "ASSEMBLY" | "ACTIVITY" | "OTHER";
  start_time: string;
  end_time: string;
  order_index: number;
}

interface BellScheduleTemplate {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  slot_count: number;
  slots: {
    id: string;
    name: string;
    slot_type: "ACADEMIC" | "BREAK" | "ASSEMBLY" | "ACTIVITY" | "OTHER";
    start_time: string;
    end_time: string;
    order_index: number;
  }[];
  mapped_class_count: number;
  mapped_classes: { class_id: string; class_name: string }[];
}

interface ClassAllocation {
  class_id: string;
  class_name: string;
  assigned_template_id: string | null;
  assigned_template_name: string | null;
  slot_count: number;
}

const DAYS = [
  { id: 1, name: "Monday", short: "Mon" },
  { id: 2, name: "Tuesday", short: "Tue" },
  { id: 3, name: "Wednesday", short: "Wed" },
  { id: 4, name: "Thursday", short: "Thu" },
  { id: 5, name: "Friday", short: "Fri" },
  { id: 6, name: "Saturday", short: "Sat" },
];

export default function TimetablePage() {
  const [activeTab, setActiveTab] = useState<"section" | "teacher" | "builder" | "allocation">("section");
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [teachers, setTeachers] = useState<TeacherItem[]>([]);
  const [loading, setLoading] = useState(true);

  // Active selections
  const [selectedSectionId, setSelectedSectionId] = useState<string>("");
  const [selectedTeacherId, setSelectedTeacherId] = useState<string>("");

  // Section Timetable data
  const [sectionSlots, setSectionSlots] = useState<TimetableSlot[]>([]);
  const [sectionPeriods, setSectionPeriods] = useState<PeriodInfo[]>([]);
  const [sectionBellSchedule, setSectionBellSchedule] = useState<BellScheduleMeta | null>(null);
  const [teacherSlots, setTeacherSlots] = useState<TeacherScheduleSlot[]>([]);
  const [sectionSubjects, setSectionSubjects] = useState<SectionSubject[]>([]);
  const [slotsLoading, setSlotsLoading] = useState(false);

  // Edit Slot Modal
  const [editingSlot, setEditingSlot] = useState<{
    day: number;
    period: number;
    periodInfo?: PeriodInfo;
    existing?: TimetableSlot;
  } | null>(null);
  const [slotOfferingId, setSlotOfferingId] = useState<string>("");
  const [slotTeacherId, setSlotTeacherId] = useState<string>("");
  const [savingSlot, setSavingSlot] = useState(false);
  const [conflictError, setConflictError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; message: string } | null>(null);

  // Bell Schedules Builder State
  const [templates, setTemplates] = useState<BellScheduleTemplate[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>("new");
  const [builderName, setBuilderName] = useState<string>("");
  const [builderDesc, setBuilderDesc] = useState<string>("");
  const [builderSlots, setBuilderSlots] = useState<BellScheduleSlotInput[]>([
    { name: "Morning Assembly", slot_type: "ASSEMBLY", start_time: "08:00", end_time: "08:30", order_index: 1 },
    { name: "Period 1", slot_type: "ACADEMIC", start_time: "08:30", end_time: "09:15", order_index: 2 },
    { name: "Period 2", slot_type: "ACADEMIC", start_time: "09:15", end_time: "10:00", order_index: 3 },
    { name: "Short Break", slot_type: "BREAK", start_time: "10:00", end_time: "10:15", order_index: 4 },
    { name: "Period 3", slot_type: "ACADEMIC", start_time: "10:15", end_time: "11:00", order_index: 5 },
    { name: "Period 4", slot_type: "ACADEMIC", start_time: "11:00", end_time: "11:45", order_index: 6 },
    { name: "Lunch Break", slot_type: "BREAK", start_time: "11:45", end_time: "12:30", order_index: 7 },
    { name: "Period 5", slot_type: "ACADEMIC", start_time: "12:30", end_time: "13:15", order_index: 8 },
  ]);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [builderError, setBuilderError] = useState<string | null>(null);

  // Class Allocation State
  const [classAllocations, setClassAllocations] = useState<ClassAllocation[]>([]);
  const [allocationChanges, setAllocationChanges] = useState<Record<string, string>>({});
  const [savingAllocations, setSavingAllocations] = useState(false);

  useEffect(() => {
    fetchMetadata();
    fetchTemplates();
    fetchAllocations();
  }, []);

  const fetchMetadata = async () => {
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

        const normalizedSecs: SectionItem[] = rawSecs.map((s: any) => ({
          id: s.section_id || s.id,
          name: s.section_name || s.name,
          class_id: s.class_id,
          class_name: s.class_name,
        }));

        const normalizedTeachers: TeacherItem[] = rawTeachers.map((t: any) => ({
          id: t.user_id || t.id,
          full_name: t.name || t.full_name || "Faculty Member",
          employee_code: t.employee_code || "EMP",
        }));

        setSections(normalizedSecs);
        setTeachers(normalizedTeachers);

        if (normalizedSecs.length > 0) setSelectedSectionId(normalizedSecs[0].id);
        if (normalizedTeachers.length > 0) setSelectedTeacherId(normalizedTeachers[0].id);
      }
    } catch {
      setFeedback({ type: "error", message: "Failed to initialize timetable settings." });
    } finally {
      setLoading(false);
    }
  };

  const fetchTemplates = async () => {
    try {
      const res = await fetch("/api/v1/principal/bell-schedules");
      if (res.ok) {
        const data = await res.json();
        const tList: BellScheduleTemplate[] = data.templates || [];
        setTemplates(tList);
        if (tList.length > 0 && selectedTemplateId === "new") {
          loadTemplateIntoBuilder(tList[0]);
        }
      }
    } catch {
      // ignore
    }
  };

  const fetchAllocations = async () => {
    try {
      const res = await fetch("/api/v1/principal/bell-schedules/allocations/matrix");
      if (res.ok) {
        const data = await res.json();
        setClassAllocations(data.classes || []);
        const initialMap: Record<string, string> = {};
        (data.classes || []).forEach((c: ClassAllocation) => {
          initialMap[c.class_id] = c.assigned_template_id || "";
        });
        setAllocationChanges(initialMap);
      }
    } catch {
      // ignore
    }
  };

  const loadTemplateIntoBuilder = (t: BellScheduleTemplate) => {
    setSelectedTemplateId(t.id);
    setBuilderName(t.name);
    setBuilderDesc(t.description || "");
    setBuilderSlots(
      (t.slots || []).map((s, idx) => ({
        name: s.name,
        slot_type: s.slot_type,
        start_time: s.start_time,
        end_time: s.end_time,
        order_index: idx + 1,
      }))
    );
    setBuilderError(null);
  };

  const startNewTemplate = () => {
    setSelectedTemplateId("new");
    setBuilderName("");
    setBuilderDesc("");
    setBuilderSlots([
      { name: "Period 1", slot_type: "ACADEMIC", start_time: "08:30", end_time: "09:15", order_index: 1 },
      { name: "Period 2", slot_type: "ACADEMIC", start_time: "09:15", end_time: "10:00", order_index: 2 },
      { name: "Recess", slot_type: "BREAK", start_time: "10:00", end_time: "10:30", order_index: 3 },
      { name: "Period 3", slot_type: "ACADEMIC", start_time: "10:30", end_time: "11:15", order_index: 4 },
    ]);
    setBuilderError(null);
  };

  // Fetch Section Timetable when section changes
  useEffect(() => {
    if (activeTab === "section" && selectedSectionId) {
      loadSectionTimetable(selectedSectionId);
    }
  }, [activeTab, selectedSectionId]);

  // Fetch Teacher Timetable when teacher changes
  useEffect(() => {
    if (activeTab === "teacher" && selectedTeacherId) {
      loadTeacherTimetable(selectedTeacherId);
    }
  }, [activeTab, selectedTeacherId]);

  const loadSectionTimetable = async (secId: string) => {
    setSlotsLoading(true);
    try {
      const [gridRes, subRes] = await Promise.all([
        fetch(`/api/v1/principal/timetable/section/${secId}`),
        fetch(`/api/v1/principal/allocations/sections/${secId}/subjects`),
      ]);

      if (gridRes.ok) {
        const data = await gridRes.json();
        setSectionSlots(data.slots || []);
        setSectionPeriods(data.periods || []);
        setSectionBellSchedule(data.bell_schedule || null);
      }
      if (subRes.ok) {
        const data = await subRes.json();
        const subs = (data.subjects || []).map((s: any) => ({
          id: s.offering_id || s.id,
          name: s.subject_name || s.name,
          code: s.code || s.subject_code,
          assigned_teacher_id: s.assigned_teacher_id || s.teacher_id || null,
          assigned_teacher_name: s.assigned_teacher_name || s.teacher_name || null,
        }));
        setSectionSubjects(subs);
      }
    } catch {
      setFeedback({ type: "error", message: "Error loading section schedule." });
    } finally {
      setSlotsLoading(false);
    }
  };

  const loadTeacherTimetable = async (teachId: string) => {
    setSlotsLoading(true);
    try {
      const res = await fetch(`/api/v1/principal/timetable/teacher/${teachId}`);
      if (res.ok) {
        const data = await res.json();
        setTeacherSlots(data.slots || []);
      }
    } catch {
      setFeedback({ type: "error", message: "Error loading faculty timetable." });
    } finally {
      setSlotsLoading(false);
    }
  };

  const openSlotEditor = (day: number, period: number, pInfo?: PeriodInfo) => {
    const existing = sectionSlots.find((s) => s.day_of_week === day && s.period_number === period);
    setConflictError(null);
    setEditingSlot({ day, period, periodInfo: pInfo, existing });
    setSlotOfferingId(existing?.offering_id || "");
    setSlotTeacherId(existing?.teacher_id || "");
  };

  const handleOfferingSelect = (offeringId: string) => {
    setSlotOfferingId(offeringId);
    const matched = sectionSubjects.find((s) => s.id === offeringId);
    if (matched && matched.assigned_teacher_id) {
      setSlotTeacherId(matched.assigned_teacher_id);
    }
  };

  const saveSlot = async (clearSlot = false) => {
    if (!editingSlot || !selectedSectionId) return;
    setSavingSlot(true);
    setConflictError(null);

    const payload = {
      day_of_week: editingSlot.day,
      period_number: editingSlot.period,
      offering_id: clearSlot ? null : slotOfferingId || null,
      teacher_id: clearSlot ? null : slotTeacherId || null,
      slot_id: editingSlot.periodInfo?.slot_id || null,
    };

    try {
      const res = await fetch(`/api/v1/principal/timetable/section/${selectedSectionId}/slot`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (!res.ok) {
        if (res.status === 409) {
          setConflictError(data.detail || "Teacher collision detected during this slot.");
        } else {
          setConflictError(data.detail || "Failed to schedule slot.");
        }
        return;
      }

      setFeedback({
        type: "success",
        message: clearSlot ? "Slot removed from schedule." : "Slot successfully scheduled.",
      });
      setEditingSlot(null);
      await loadSectionTimetable(selectedSectionId);
    } catch {
      setConflictError("Server network error while saving timetable slot.");
    } finally {
      setSavingSlot(false);
    }
  };

  // Period Builder Methods
  const addBuilderRow = () => {
    const nextIdx = builderSlots.length + 1;
    setBuilderSlots([
      ...builderSlots,
      {
        name: `Period ${nextIdx}`,
        slot_type: "ACADEMIC",
        start_time: "13:15",
        end_time: "14:00",
        order_index: nextIdx,
      },
    ]);
  };

  const updateBuilderRow = (index: number, field: keyof BellScheduleSlotInput, value: any) => {
    const copy = [...builderSlots];
    copy[index] = { ...copy[index], [field]: value };
    setBuilderSlots(copy);
  };

  const removeBuilderRow = (index: number) => {
    if (builderSlots.length <= 1) {
      setBuilderError("Schedule must contain at least 1 period slot.");
      return;
    }
    const filtered = builderSlots.filter((_, i) => i !== index);
    const reindexed = filtered.map((s, idx) => ({ ...s, order_index: idx + 1 }));
    setBuilderSlots(reindexed);
  };

  const saveBellScheduleTemplate = async () => {
    if (!builderName.trim()) {
      setBuilderError("Template name is required.");
      return;
    }
    setSavingTemplate(true);
    setBuilderError(null);

    const payload = {
      name: builderName.trim(),
      description: builderDesc.trim() || null,
      is_active: true,
      slots: builderSlots.map((s, idx) => ({
        name: s.name.trim(),
        slot_type: s.slot_type,
        start_time: s.start_time,
        end_time: s.end_time,
        order_index: idx + 1,
      })),
    };

    try {
      const isNew = selectedTemplateId === "new";
      const url = isNew
        ? "/api/v1/principal/bell-schedules"
        : `/api/v1/principal/bell-schedules/${selectedTemplateId}`;
      const method = isNew ? "POST" : "PUT";

      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await res.json();
      if (!res.ok) {
        setBuilderError(data.detail || "Validation error saving bell schedule.");
        return;
      }

      setFeedback({
        type: "success",
        message: `Bell Schedule '${builderName}' successfully ${isNew ? "created" : "updated"}!`,
      });
      await fetchTemplates();
      await fetchAllocations();
      if (data.template) {
        setSelectedTemplateId(data.template.id);
      }
    } catch {
      setBuilderError("Server connection failure while saving bell schedule.");
    } finally {
      setSavingTemplate(false);
    }
  };

  const deleteCurrentTemplate = async () => {
    if (selectedTemplateId === "new") return;
    if (!confirm(`Are you sure you want to delete bell schedule '${builderName}'?`)) return;

    try {
      const res = await fetch(`/api/v1/principal/bell-schedules/${selectedTemplateId}`, {
        method: "DELETE",
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Cannot delete schedule.");
        return;
      }
      setFeedback({ type: "success", message: "Bell Schedule deleted." });
      startNewTemplate();
      await fetchTemplates();
      await fetchAllocations();
    } catch {
      alert("Error deleting bell schedule.");
    }
  };

  const saveAllocations = async () => {
    setSavingAllocations(true);
    try {
      const allocationsPayload = Object.entries(allocationChanges).map(([cId, tId]) => ({
        class_id: cId,
        template_id: tId,
      }));

      const res = await fetch("/api/v1/principal/bell-schedules/allocations/matrix", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allocations: allocationsPayload }),
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || "Failed to update allocations.");
        return;
      }
      setFeedback({
        type: "success",
        message: "Class schedule allocations saved! All sections inherit automatically.",
      });
      await fetchAllocations();
      if (selectedSectionId) {
        await loadSectionTimetable(selectedSectionId);
      }
    } catch {
      alert("Error saving allocations.");
    } finally {
      setSavingAllocations(false);
    }
  };

  // Section Slot Map
  const sectionSlotMap = useMemo(() => {
    const map: Record<string, TimetableSlot> = {};
    sectionSlots.forEach((s) => {
      map[`${s.day_of_week}-${s.period_number}`] = s;
    });
    return map;
  }, [sectionSlots]);

  // Teacher Slot Map
  const teacherSlotMap = useMemo(() => {
    const map: Record<string, TeacherScheduleSlot> = {};
    teacherSlots.forEach((s) => {
      map[`${s.day_of_week}-${s.period_number}`] = s;
    });
    return map;
  }, [teacherSlots]);

  const selectedSection = sections.find((s) => s.id === selectedSectionId);
  const selectedTeacher = teachers.find((t) => t.id === selectedTeacherId);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 flex items-center gap-2.5">
            <Calendar className="w-5 h-5 text-indigo-600" />
            Timetable & Bell Schedule Management
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Dynamic bell schedules, class-specific timing allocation, and conflict-free master timetable grid.
          </p>
        </div>

        {/* Tab Switcher */}
        <div className="flex bg-slate-100 p-1 rounded-xl text-xs font-medium self-start md:self-auto border border-slate-200/60">
          <button
            onClick={() => setActiveTab("section")}
            className={`px-3.5 py-1.5 rounded-lg transition-all ${
              activeTab === "section"
                ? "bg-white text-indigo-600 font-semibold shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Section Timetable
          </button>
          <button
            onClick={() => setActiveTab("teacher")}
            className={`px-3.5 py-1.5 rounded-lg transition-all ${
              activeTab === "teacher"
                ? "bg-white text-indigo-600 font-semibold shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            Faculty Schedule
          </button>
          <button
            onClick={() => setActiveTab("builder")}
            className={`px-3.5 py-1.5 rounded-lg transition-all flex items-center gap-1.5 ${
              activeTab === "builder"
                ? "bg-white text-indigo-600 font-semibold shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Clock className="w-3.5 h-3.5" />
            Bell Schedules & Timings
          </button>
          <button
            onClick={() => setActiveTab("allocation")}
            className={`px-3.5 py-1.5 rounded-lg transition-all flex items-center gap-1.5 ${
              activeTab === "allocation"
                ? "bg-white text-indigo-600 font-semibold shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            Class Allocation
          </button>
        </div>
      </div>

      {/* Global Feedback Banner */}
      {feedback && (
        <div
          className={`p-3.5 rounded-xl text-xs font-medium flex items-center justify-between shadow-xs ${
            feedback.type === "success"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "bg-rose-50 text-rose-800 border border-rose-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === "success" ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            ) : (
              <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
            )}
            <span>{feedback.message}</span>
          </div>
          <button onClick={() => setFeedback(null)} className="text-slate-400 hover:text-slate-600">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* TAB 1: SECTION TIMETABLE */}
      {activeTab === "section" && (
        <div className="space-y-4">
          <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-center gap-3 w-full md:w-auto">
              <span className="text-xs font-semibold text-slate-600 whitespace-nowrap">Class & Section:</span>
              <select
                value={selectedSectionId}
                onChange={(e) => setSelectedSectionId(e.target.value)}
                className="w-full md:w-72 text-xs font-medium rounded-xl border border-slate-200 px-3 py-2 bg-slate-50/50 text-slate-800 outline-hidden focus:border-indigo-500 focus:bg-white"
              >
                {sections.map((sec) => (
                  <option key={sec.id} value={sec.id}>
                    {sec.class_name} — {sec.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center gap-3 text-xs">
              {sectionBellSchedule && (
                <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-indigo-50/80 text-indigo-700 font-medium border border-indigo-100">
                  <Clock className="w-3.5 h-3.5 text-indigo-600" />
                  <span>
                    Schedule: <strong className="font-semibold">{sectionBellSchedule.template_name}</strong> (
                    {sectionPeriods.length} Periods)
                  </span>
                </div>
              )}
              <div className="text-slate-500 flex items-center gap-1.5">
                <CalendarDays className="w-4 h-4 text-indigo-500" />
                <span>
                  {selectedSection ? `${selectedSection.class_name} • ${selectedSection.name}` : ""} Weekly Grid
                </span>
              </div>
            </div>
          </div>

          {slotsLoading || loading ? (
            <div className="bg-white border border-slate-200/80 rounded-2xl p-16 flex flex-col items-center justify-center shadow-xs">
              <Loader2 className="w-7 h-7 text-indigo-600 animate-spin mb-3" />
              <p className="text-xs text-slate-500 font-medium">Loading section schedule...</p>
            </div>
          ) : sectionPeriods.length === 0 ? (
            <div className="bg-white border border-slate-200/80 rounded-2xl p-12 text-center shadow-xs">
              <Clock className="w-8 h-8 text-slate-300 mx-auto mb-3" />
              <p className="text-sm font-semibold text-slate-700">No Bell Schedule configured for this class</p>
              <p className="text-xs text-slate-500 mt-1 max-w-md mx-auto">
                Head to the <strong>Bell Schedules & Timings</strong> tab to create custom periods or allocate an
                existing template.
              </p>
            </div>
          ) : (
            <div className="bg-white border border-slate-200/80 rounded-2xl overflow-x-auto shadow-xs">
              <table className="w-full border-collapse min-w-[900px] text-xs">
                <thead>
                  <tr className="border-b border-slate-200/80 bg-slate-50/70 text-slate-600">
                    <th className="p-3.5 text-left font-bold w-24 border-r border-slate-200/60">Day</th>
                    {sectionPeriods.map((p) => {
                      const isNonAcademic = p.slot_type !== "ACADEMIC";
                      return (
                        <th
                          key={p.period_number}
                          className={`p-3 text-center font-bold border-r border-slate-200/60 last:border-r-0 ${
                            isNonAcademic ? "bg-amber-50/40" : ""
                          }`}
                        >
                          <div className="flex items-center justify-center gap-1.5">
                            <span>{p.name}</span>
                            {isNonAcademic && (
                              <span className="text-[9px] font-semibold px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-800">
                                {p.slot_type}
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] font-normal text-slate-400 mt-0.5">{p.time_range}</div>
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {DAYS.map((day) => (
                    <tr key={day.id} className="hover:bg-slate-50/30 transition-colors">
                      <td className="p-3.5 font-bold text-slate-800 bg-slate-50/40 border-r border-slate-200/60">
                        <div>{day.short}</div>
                        <div className="text-[10px] font-normal text-slate-400">{day.name}</div>
                      </td>

                      {sectionPeriods.map((period) => {
                        const key = `${day.id}-${period.period_number}`;
                        const slot = sectionSlotMap[key];
                        const hasContent = slot && (slot.subject_name || slot.teacher_name);
                        const isBreak = period.slot_type === "BREAK";

                        return (
                          <td
                            key={period.period_number}
                            onClick={() => !isBreak && openSlotEditor(day.id, period.period_number, period)}
                            className={`p-2 border-r border-slate-100 last:border-r-0 align-top h-24 transition-colors relative group ${
                              isBreak
                                ? "bg-amber-50/30 cursor-not-allowed text-center"
                                : "hover:bg-indigo-50/30 cursor-pointer"
                            }`}
                          >
                            {isBreak ? (
                              <div className="h-full rounded-xl border border-dashed border-amber-200/70 flex flex-col items-center justify-center text-amber-700/80">
                                <span className="font-semibold text-[11px]">{period.name}</span>
                                <span className="text-[10px] text-amber-600/70">{period.time_range}</span>
                              </div>
                            ) : hasContent ? (
                              <div className="h-full bg-indigo-50/60 border border-indigo-100/80 rounded-xl p-2 flex flex-col justify-between">
                                <div>
                                  <div className="font-bold text-indigo-950 truncate text-[11px]">
                                    {slot.subject_name || "Assigned"}
                                  </div>
                                  <div className="text-[10px] text-indigo-600/80 font-mono">
                                    {slot.subject_code}
                                  </div>
                                </div>
                                <div className="text-[10px] text-slate-600 truncate mt-1 flex items-center gap-1">
                                  <User className="w-2.5 h-2.5 text-indigo-500 shrink-0" />
                                  <span className="truncate">{slot.teacher_name || "No teacher"}</span>
                                </div>
                              </div>
                            ) : (
                              <div className="h-full rounded-xl border border-dashed border-slate-200 flex items-center justify-center text-slate-300 group-hover:border-indigo-300 group-hover:text-indigo-400 transition-colors">
                                <Plus className="w-4 h-4 opacity-0 group-hover:opacity-100 transition-opacity" />
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: FACULTY SCHEDULE */}
      {activeTab === "teacher" && (
        <div className="space-y-4">
          <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div className="flex items-center gap-3 w-full md:w-auto">
              <span className="text-xs font-semibold text-slate-600 whitespace-nowrap">Faculty Member:</span>
              <select
                value={selectedTeacherId}
                onChange={(e) => setSelectedTeacherId(e.target.value)}
                className="w-full md:w-72 text-xs font-medium rounded-xl border border-slate-200 px-3 py-2 bg-slate-50/50 text-slate-800 outline-hidden focus:border-indigo-500 focus:bg-white"
              >
                {teachers.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.full_name} ({t.employee_code})
                  </option>
                ))}
              </select>
            </div>

            <div className="text-xs text-slate-500 flex items-center gap-1.5">
              <CalendarDays className="w-4 h-4 text-indigo-500" />
              <span>{selectedTeacher ? selectedTeacher.full_name : ""} Cross-Class Schedule</span>
            </div>
          </div>

          {slotsLoading || loading ? (
            <div className="bg-white border border-slate-200/80 rounded-2xl p-16 flex flex-col items-center justify-center shadow-xs">
              <Loader2 className="w-7 h-7 text-indigo-600 animate-spin mb-3" />
              <p className="text-xs text-slate-500 font-medium">Loading faculty schedule...</p>
            </div>
          ) : (
            <div className="bg-white border border-slate-200/80 rounded-2xl overflow-x-auto shadow-xs">
              <table className="w-full border-collapse min-w-[900px] text-xs">
                <thead>
                  <tr className="border-b border-slate-200/80 bg-slate-50/70 text-slate-600">
                    <th className="p-3.5 text-left font-bold w-24 border-r border-slate-200/60">Day</th>
                    {[1, 2, 3, 4, 5, 6, 7, 8].map((p) => (
                      <th key={p} className="p-3 text-center font-bold border-r border-slate-200/60 last:border-r-0">
                        <div>Period {p}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {DAYS.map((day) => (
                    <tr key={day.id} className="hover:bg-slate-50/30 transition-colors">
                      <td className="p-3.5 font-bold text-slate-800 bg-slate-50/40 border-r border-slate-200/60">
                        <div>{day.short}</div>
                        <div className="text-[10px] font-normal text-slate-400">{day.name}</div>
                      </td>

                      {[1, 2, 3, 4, 5, 6, 7, 8].map((period) => {
                        const key = `${day.id}-${period}`;
                        const slot = teacherSlotMap[key];

                        return (
                          <td
                            key={period}
                            className="p-2 border-r border-slate-100 last:border-r-0 align-top h-24"
                          >
                            {slot ? (
                              <div className="h-full bg-emerald-50/60 border border-emerald-100/80 rounded-xl p-2 flex flex-col justify-between">
                                <div>
                                  <div className="font-bold text-emerald-950 truncate text-[11px]">
                                    {slot.class_name} — {slot.section_name}
                                  </div>
                                  <div className="text-[10px] text-emerald-700/80 truncate font-medium">
                                    {slot.subject_name || "Teaching"}
                                  </div>
                                </div>
                                <div className="text-[10px] text-emerald-600 font-mono mt-1">
                                  {slot.start_time} - {slot.end_time}
                                </div>
                              </div>
                            ) : (
                              <div className="h-full rounded-xl bg-slate-50/40 border border-slate-100 flex items-center justify-center text-slate-400 text-[10px]">
                                Available
                              </div>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: BELL SCHEDULES & TIMINGS (DYNAMIC BUILDER) */}
      {activeTab === "builder" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left: Templates List */}
          <div className="lg:col-span-4 space-y-4">
            <div className="bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600">Schedule Templates</h3>
                <button
                  onClick={startNewTemplate}
                  className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-indigo-50 text-indigo-600 hover:bg-indigo-100 transition-colors flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" />
                  New Template
                </button>
              </div>

              <div className="space-y-2">
                {templates.map((t) => (
                  <div
                    key={t.id}
                    onClick={() => loadTemplateIntoBuilder(t)}
                    className={`p-3 rounded-xl border text-xs cursor-pointer transition-all ${
                      selectedTemplateId === t.id
                        ? "border-indigo-500 bg-indigo-50/40 shadow-xs"
                        : "border-slate-200/80 hover:border-slate-300 bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between font-bold text-slate-800">
                      <span>{t.name}</span>
                      <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-[10px]">
                        {t.slot_count} periods
                      </span>
                    </div>
                    {t.description && <p className="text-[11px] text-slate-500 mt-0.5 truncate">{t.description}</p>}
                    <div className="text-[10px] text-slate-400 mt-2 flex items-center justify-between">
                      <span>
                        Mapped: <strong>{t.mapped_class_count} classes</strong>
                      </span>
                      {selectedTemplateId === t.id && (
                        <span className="text-indigo-600 font-semibold flex items-center gap-0.5">
                          Editing <ArrowRight className="w-3 h-3" />
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Right: Period Builder Form */}
          <div className="lg:col-span-8 space-y-4">
            <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs space-y-4">
              <div className="flex items-center justify-between border-b border-slate-100 pb-4">
                <div>
                  <h3 className="text-sm font-bold text-slate-800">
                    {selectedTemplateId === "new" ? "Create New Bell Schedule" : `Edit Schedule: ${builderName}`}
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Define periods, non-overlapping start/end timings, and period classification.
                  </p>
                </div>
                {selectedTemplateId !== "new" && (
                  <button
                    onClick={deleteCurrentTemplate}
                    className="px-3 py-1.5 rounded-xl border border-rose-200 text-rose-600 hover:bg-rose-50 text-xs font-semibold transition-colors flex items-center gap-1.5"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    Delete Template
                  </button>
                )}
              </div>

              {builderError && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
                  <span>{builderError}</span>
                </div>
              )}

              {/* Template Metadata */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Schedule Name *</label>
                  <input
                    type="text"
                    value={builderName}
                    onChange={(e) => setBuilderName(e.target.value)}
                    placeholder="e.g. Primary Wing Schedule, High School Schedule"
                    className="w-full text-xs rounded-xl border border-slate-200 px-3 py-2 text-slate-800 outline-hidden focus:border-indigo-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Description</label>
                  <input
                    type="text"
                    value={builderDesc}
                    onChange={(e) => setBuilderDesc(e.target.value)}
                    placeholder="e.g. 45-min academic blocks with 30-min lunch"
                    className="w-full text-xs rounded-xl border border-slate-200 px-3 py-2 text-slate-800 outline-hidden focus:border-indigo-500"
                  />
                </div>
              </div>

              {/* Periods Table */}
              <div className="pt-2">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-bold text-slate-700">Configured Time Slots ({builderSlots.length})</span>
                  <button
                    onClick={addBuilderRow}
                    className="text-xs font-semibold text-indigo-600 hover:text-indigo-700 flex items-center gap-1"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    Add Period Row
                  </button>
                </div>

                <div className="border border-slate-200/80 rounded-xl overflow-hidden">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="bg-slate-50/80 border-b border-slate-200/80 text-slate-600 font-semibold">
                        <th className="p-2.5 text-center w-12">#</th>
                        <th className="p-2.5 text-left">Period Name</th>
                        <th className="p-2.5 text-left">Type</th>
                        <th className="p-2.5 text-left w-28">Start Time</th>
                        <th className="p-2.5 text-left w-28">End Time</th>
                        <th className="p-2.5 text-center w-12">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {builderSlots.map((slot, idx) => (
                        <tr key={idx} className="hover:bg-slate-50/30">
                          <td className="p-2.5 text-center font-bold text-slate-400">{idx + 1}</td>
                          <td className="p-2.5">
                            <input
                              type="text"
                              value={slot.name}
                              onChange={(e) => updateBuilderRow(idx, "name", e.target.value)}
                              className="w-full text-xs rounded-lg border border-slate-200 px-2 py-1 outline-hidden focus:border-indigo-500"
                            />
                          </td>
                          <td className="p-2.5">
                            <select
                              value={slot.slot_type}
                              onChange={(e) => updateBuilderRow(idx, "slot_type", e.target.value)}
                              className="text-xs rounded-lg border border-slate-200 px-2 py-1 outline-hidden focus:border-indigo-500 bg-white"
                            >
                              <option value="ACADEMIC">ACADEMIC</option>
                              <option value="BREAK">BREAK</option>
                              <option value="ASSEMBLY">ASSEMBLY</option>
                              <option value="ACTIVITY">ACTIVITY</option>
                              <option value="OTHER">OTHER</option>
                            </select>
                          </td>
                          <td className="p-2.5">
                            <input
                              type="time"
                              value={slot.start_time}
                              onChange={(e) => updateBuilderRow(idx, "start_time", e.target.value)}
                              className="w-full text-xs font-mono rounded-lg border border-slate-200 px-2 py-1 outline-hidden focus:border-indigo-500"
                            />
                          </td>
                          <td className="p-2.5">
                            <input
                              type="time"
                              value={slot.end_time}
                              onChange={(e) => updateBuilderRow(idx, "end_time", e.target.value)}
                              className="w-full text-xs font-mono rounded-lg border border-slate-200 px-2 py-1 outline-hidden focus:border-indigo-500"
                            />
                          </td>
                          <td className="p-2.5 text-center">
                            <button
                              onClick={() => removeBuilderRow(idx)}
                              className="text-slate-400 hover:text-rose-600 transition-colors"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Action */}
              <div className="flex justify-end pt-2">
                <button
                  disabled={savingTemplate}
                  onClick={saveBellScheduleTemplate}
                  className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-xs transition-colors flex items-center gap-2 disabled:opacity-50"
                >
                  {savingTemplate ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Check className="w-4 h-4" />
                  )}
                  Save Bell Schedule Template
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: CLASS ALLOCATION */}
      {activeTab === "allocation" && (
        <div className="space-y-4">
          <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-100 pb-4 mb-4">
              <div>
                <h3 className="text-sm font-bold text-slate-800">Class Bell Schedule Allocations</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Allocate Bell Schedules to Classes. <strong>Strict Section Inheritance:</strong> All child sections
                  (e.g., 9A, 9B) inherit their parent Class's schedule automatically.
                </p>
              </div>
              <button
                disabled={savingAllocations}
                onClick={saveAllocations}
                className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-xs transition-colors flex items-center gap-2 disabled:opacity-50 self-start md:self-auto"
              >
                {savingAllocations ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                Save All Allocations
              </button>
            </div>

            <div className="border border-slate-200/80 rounded-xl overflow-hidden">
              <table className="w-full text-xs">
                <thead>
                  <tr className="bg-slate-50/80 border-b border-slate-200/80 text-slate-600 font-semibold">
                    <th className="p-3 text-left w-48">Permanent Class</th>
                    <th className="p-3 text-left">Assigned Bell Schedule Template</th>
                    <th className="p-3 text-left w-36">Period Slots</th>
                    <th className="p-3 text-left w-44">Inheritance Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {classAllocations.map((c) => {
                    const assignedId = allocationChanges[c.class_id] || "";
                    const matchedTemplate = templates.find((t) => t.id === assignedId);

                    return (
                      <tr key={c.class_id} className="hover:bg-slate-50/30">
                        <td className="p-3 font-bold text-slate-800">{c.class_name}</td>
                        <td className="p-3">
                          <select
                            value={assignedId}
                            onChange={(e) =>
                              setAllocationChanges({ ...allocationChanges, [c.class_id]: e.target.value })
                            }
                            className="w-full max-w-sm text-xs rounded-lg border border-slate-200 px-3 py-1.5 bg-white text-slate-800 outline-hidden focus:border-indigo-500"
                          >
                            <option value="">-- No Schedule (Default Session General) --</option>
                            {templates.map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.name} ({t.slot_count} periods)
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="p-3 text-slate-600 font-medium">
                          {matchedTemplate ? `${matchedTemplate.slot_count} Dynamic Periods` : "Default (8 Periods)"}
                        </td>
                        <td className="p-3 text-emerald-700 font-semibold flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>All Sections Inherit</span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* SLOT EDIT MODAL */}
      {editingSlot && (
        <div className="fixed inset-0 bg-slate-950/40 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-in fade-in duration-150">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-100 overflow-hidden">
            <div className="p-5 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-slate-800">
                  {editingSlot.existing ? "Edit Timetable Slot" : "Assign Timetable Slot"}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  {DAYS.find((d) => d.id === editingSlot.day)?.name} • Period {editingSlot.period}
                  {editingSlot.periodInfo && ` (${editingSlot.periodInfo.time_range})`}
                </p>
              </div>
              <button
                onClick={() => setEditingSlot(null)}
                className="text-slate-400 hover:text-slate-600 transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              {conflictError && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0 text-rose-600" />
                  <span>{conflictError}</span>
                </div>
              )}

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Subject Offering *</label>
                <select
                  value={slotOfferingId}
                  onChange={(e) => handleOfferingSelect(e.target.value)}
                  className="w-full text-xs rounded-xl border border-slate-200 px-3 py-2 bg-slate-50/50 text-slate-800 outline-hidden focus:border-indigo-500 focus:bg-white"
                >
                  <option value="">-- Select Subject --</option>
                  {sectionSubjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.code})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Assigned Teacher *</label>
                <select
                  value={slotTeacherId}
                  onChange={(e) => setSlotTeacherId(e.target.value)}
                  className="w-full text-xs rounded-xl border border-slate-200 px-3 py-2 bg-slate-50/50 text-slate-800 outline-hidden focus:border-indigo-500 focus:bg-white"
                >
                  <option value="">-- Select Faculty Member --</option>
                  {teachers.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.full_name} ({t.employee_code})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="p-4 bg-slate-50/70 border-t border-slate-100 flex items-center justify-between">
              {editingSlot.existing ? (
                <button
                  type="button"
                  disabled={savingSlot}
                  onClick={() => saveSlot(true)}
                  className="px-3.5 py-1.5 rounded-xl border border-rose-200 text-rose-600 hover:bg-rose-50 font-semibold text-xs transition-colors flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Clear Slot
                </button>
              ) : (
                <div />
              )}

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setEditingSlot(null)}
                  className="px-3.5 py-1.5 rounded-xl text-slate-600 hover:bg-slate-200/60 font-semibold text-xs transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={savingSlot || !slotOfferingId || !slotTeacherId}
                  onClick={() => saveSlot(false)}
                  className="px-4 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-xs transition-colors flex items-center gap-1.5 disabled:opacity-50"
                >
                  {savingSlot ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                  Save Slot
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
