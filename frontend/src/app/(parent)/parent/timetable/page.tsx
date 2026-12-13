"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  Clock,
  Calendar,
  GraduationCap,
  MapPin,
  User,
  BookOpen,
  Loader2,
  AlertCircle,
  RefreshCw,
  Layers,
} from "lucide-react";

interface SlotInfo {
  slot_id: string;
  period_number: number;
  start_time: string;
  end_time: string;
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
  teacher_id?: string | null;
  teacher_name?: string | null;
  room_number?: string | null;
}

interface SubjectItem {
  subject_id: string;
  subject_name: string;
  subject_code?: string | null;
  teacher_name?: string | null;
  teacher_email?: string | null;
}

interface TimetableData {
  student_id: string;
  student_name: string;
  admission_number?: string;
  academic_year: string;
  class_name: string;
  section_name: string;
  homeroom_teacher?: {
    teacher_id: string;
    teacher_name: string;
    email?: string;
  } | null;
  schedule: Record<string, Record<string, SlotInfo | null>>;
  subjects: SubjectItem[];
}

const DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"];
const PERIODS = [1, 2, 3, 4, 5, 6, 7, 8];

const PERIOD_TIMES: Record<number, string> = {
  1: "08:30 - 09:15",
  2: "09:15 - 10:00",
  3: "10:15 - 11:00",
  4: "11:00 - 11:45",
  5: "12:30 - 13:15",
  6: "13:15 - 14:00",
  7: "14:15 - 15:00",
  8: "15:00 - 15:45",
};

export default function ParentTimetablePage() {
  const [timetable, setTimetable] = useState<TimetableData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedDay, setSelectedDay] = useState<string>("MONDAY");
  const [viewFormat, setViewFormat] = useState<"GRID" | "DAY">("GRID");

  const fetchTimetable = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      // 1. Resolve active ward id
      let studentId =
        typeof window !== "undefined"
          ? localStorage.getItem("educore_parent_active_ward_id")
          : null;

      if (!studentId) {
        const ctxRes = await fetch("/api/v1/parent/context");
        if (ctxRes.ok) {
          const ctxData = await ctxRes.json();
          const activeWard = ctxData.data?.active_ward_id || ctxData.active_ward_id;
          if (activeWard) {
            studentId = activeWard;
            if (typeof window !== "undefined") {
              localStorage.setItem("educore_parent_active_ward_id", activeWard);
            }
          }
        }
      }

      if (!studentId) {
        setError("No ward linked to your guardian account.");
        setLoading(false);
        return;
      }

      // 2. Fetch timetable
      const res = await fetch(
        `/api/v1/parent/timetable?student_id=${encodeURIComponent(studentId)}`
      );

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || "Failed to load ward timetable.");
      }

      const json = await res.json();
      setTimetable(json.data || json);
    } catch (err: any) {
      console.error("Timetable fetch error", err);
      setError(err.message || "An unexpected error occurred.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchTimetable();
  }, [fetchTimetable]);

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-slate-500 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-emerald-600" />
        <p className="text-xs font-semibold">Loading conflict-free academic schedule...</p>
      </div>
    );
  }

  if (error || !timetable) {
    return (
      <div className="max-w-xl mx-auto bg-white rounded-3xl border border-slate-200 p-8 text-center space-y-4 shadow-xs">
        <div className="w-12 h-12 rounded-2xl bg-amber-50 text-amber-600 flex items-center justify-center mx-auto">
          <AlertCircle className="w-6 h-6" />
        </div>
        <div>
          <h3 className="text-sm font-bold text-slate-800">Schedule Unavailable</h3>
          <p className="text-xs text-slate-500 mt-1">{error || "Could not retrieve schedule."}</p>
        </div>
        <button
          type="button"
          onClick={() => fetchTimetable()}
          className="inline-flex items-center gap-2 px-4 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition cursor-pointer shadow-xs"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Retry</span>
        </button>
      </div>
    );
  }

  const schedule = timetable.schedule || {};

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header Info Banner */}
      <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="w-12 h-12 rounded-2xl bg-emerald-600 text-white flex items-center justify-center font-bold text-lg shadow-md shadow-emerald-500/20">
            <Clock className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-lg font-bold text-slate-900">
                {timetable.student_name}’s Timetable
              </h1>
              <span className="text-[10px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded-full">
                {timetable.academic_year || "2026-2027"}
              </span>
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Class {timetable.class_name} • Section {timetable.section_name} • 6-Day Bell Schedule
            </p>
          </div>
        </div>

        {/* View Switcher & Homeroom Badge */}
        <div className="flex flex-wrap items-center gap-3">
          {timetable.homeroom_teacher && (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-slate-50 rounded-xl border border-slate-200 text-xs text-slate-600">
              <GraduationCap className="w-3.5 h-3.5 text-slate-400" />
              <span>
                Homeroom:{" "}
                <strong className="text-slate-800">{timetable.homeroom_teacher.teacher_name}</strong>
              </span>
            </div>
          )}

          <div className="bg-slate-100 p-1 rounded-xl flex items-center gap-1 border border-slate-200 text-xs">
            <button
              type="button"
              onClick={() => setViewFormat("GRID")}
              className={`px-3 py-1 rounded-lg font-bold transition cursor-pointer ${
                viewFormat === "GRID"
                  ? "bg-white text-slate-900 shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Weekly Grid
            </button>
            <button
              type="button"
              onClick={() => setViewFormat("DAY")}
              className={`px-3 py-1 rounded-lg font-bold transition cursor-pointer ${
                viewFormat === "DAY"
                  ? "bg-white text-slate-900 shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Daily View
            </button>
          </div>
        </div>
      </div>

      {/* Grid View */}
      {viewFormat === "GRID" ? (
        <div className="bg-white rounded-3xl border border-slate-200 shadow-xs overflow-hidden">
          <div className="p-4 border-b border-slate-200 flex items-center justify-between bg-slate-50/50">
            <div className="flex items-center gap-2 text-xs font-bold text-slate-700">
              <Layers className="w-4 h-4 text-emerald-600" />
              <span>6-Day Conflict-Free Weekly Schedule</span>
            </div>
            <span className="text-[11px] text-slate-400">8 Periods / Day • 45m Each</span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse min-w-[900px]">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-bold text-slate-500 uppercase tracking-wider">
                  <th className="py-3 px-4 w-28 sticky left-0 bg-slate-50 z-10 border-r border-slate-200">
                    Day / Period
                  </th>
                  {PERIODS.map((p) => (
                    <th key={p} className="py-3 px-3 text-center border-r border-slate-100 last:border-none">
                      <div>Period {p}</div>
                      <div className="text-[10px] font-medium text-slate-400 lowercase font-mono">
                        {PERIOD_TIMES[p]}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {DAYS.map((day) => {
                  const daySlots = schedule[day] || {};
                  return (
                    <tr key={day} className="hover:bg-slate-50/40 transition">
                      <td className="py-3.5 px-4 font-bold text-slate-800 sticky left-0 bg-white z-10 border-r border-slate-200 uppercase text-[11px] tracking-wide">
                        {day.slice(0, 3)}
                      </td>
                      {PERIODS.map((p) => {
                        const slot = daySlots[String(p)];
                        if (!slot) {
                          return (
                            <td
                              key={p}
                              className="py-3.5 px-2 text-center text-slate-300 border-r border-slate-100 last:border-none bg-slate-50/20"
                            >
                              <span className="text-[11px]">—</span>
                            </td>
                          );
                        }

                        return (
                          <td
                            key={p}
                            className="py-2.5 px-2 border-r border-slate-100 last:border-none align-top"
                          >
                            <div className="p-2 rounded-xl bg-slate-50 hover:bg-emerald-50/60 border border-slate-200/80 hover:border-emerald-300 transition space-y-1">
                              <div className="flex items-center justify-between gap-1">
                                <span className="font-bold text-slate-900 truncate text-[11px]">
                                  {slot.subject_name}
                                </span>
                                {slot.subject_code && (
                                  <span className="text-[9px] font-mono font-bold bg-white px-1 py-0.5 rounded-sm border border-slate-200 text-slate-500 shrink-0">
                                    {slot.subject_code}
                                  </span>
                                )}
                              </div>
                              {slot.teacher_name && (
                                <div className="text-[10px] text-slate-500 truncate flex items-center gap-1">
                                  <User className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                                  <span className="truncate">{slot.teacher_name}</span>
                                </div>
                              )}
                              {slot.room_number && (
                                <div className="text-[9px] text-slate-400 flex items-center gap-1">
                                  <MapPin className="w-2.5 h-2.5 text-slate-300 shrink-0" />
                                  <span>{slot.room_number}</span>
                                </div>
                              )}
                            </div>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* Daily View */
        <div className="space-y-4">
          {/* Day Selector Buttons */}
          <div className="flex flex-wrap items-center gap-2">
            {DAYS.map((day) => (
              <button
                key={day}
                type="button"
                onClick={() => setSelectedDay(day)}
                className={`px-4 py-2 rounded-2xl text-xs font-bold transition cursor-pointer ${
                  selectedDay === day
                    ? "bg-slate-900 text-white shadow-xs"
                    : "bg-white text-slate-600 hover:bg-slate-100 border border-slate-200"
                }`}
              >
                {day}
              </button>
            ))}
          </div>

          {/* Period cards for selected day */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {PERIODS.map((p) => {
              const daySlots = schedule[selectedDay] || {};
              const slot = daySlots[String(p)];

              return (
                <div
                  key={p}
                  className={`p-4 rounded-3xl border transition ${
                    slot
                      ? "bg-white border-slate-200 shadow-xs space-y-2.5"
                      : "bg-slate-50/60 border-dashed border-slate-200 text-slate-400 space-y-2"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs pb-2 border-b border-slate-100">
                    <span className="font-bold text-slate-700">Period {p}</span>
                    <span className="text-[10px] font-mono text-slate-400">
                      {slot?.start_time && slot?.end_time
                        ? `${slot.start_time} - ${slot.end_time}`
                        : PERIOD_TIMES[p]}
                    </span>
                  </div>

                  {slot ? (
                    <div>
                      <div className="flex items-center justify-between gap-1">
                        <h4 className="text-sm font-bold text-slate-900">{slot.subject_name}</h4>
                        {slot.subject_code && (
                          <span className="text-[10px] font-mono font-bold bg-slate-100 px-1.5 py-0.5 rounded-md text-slate-600">
                            {slot.subject_code}
                          </span>
                        )}
                      </div>
                      <div className="mt-2 space-y-1 text-xs text-slate-500">
                        {slot.teacher_name && (
                          <div className="flex items-center gap-1.5">
                            <User className="w-3 h-3 text-slate-400" />
                            <span>{slot.teacher_name}</span>
                          </div>
                        )}
                        {slot.room_number && (
                          <div className="flex items-center gap-1.5">
                            <MapPin className="w-3 h-3 text-slate-400" />
                            <span>Room: {slot.room_number}</span>
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="py-4 text-center">
                      <span className="text-xs font-medium text-slate-400">No scheduled class</span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Subject Faculty Roster */}
      {timetable.subjects && timetable.subjects.length > 0 && (
        <div className="bg-white rounded-3xl border border-slate-200 p-6 shadow-xs space-y-4">
          <div className="flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-emerald-600" />
            <h3 className="text-sm font-bold text-slate-900">
              Section Subject & Faculty Roster ({timetable.subjects.length})
            </h3>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {timetable.subjects.map((sub) => (
              <div
                key={sub.subject_id}
                className="p-3.5 bg-slate-50 rounded-2xl border border-slate-200/80 space-y-1 text-xs"
              >
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-800">{sub.subject_name}</span>
                  {sub.subject_code && (
                    <span className="text-[10px] font-mono font-bold bg-white px-1.5 py-0.5 rounded-md border border-slate-200 text-slate-600">
                      {sub.subject_code}
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-slate-500 flex items-center gap-1">
                  <GraduationCap className="w-3.5 h-3.5 text-slate-400" />
                  <span>{sub.teacher_name || "Faculty pending"}</span>
                </div>
                {sub.teacher_email && (
                  <p className="text-[10px] text-slate-400 truncate">{sub.teacher_email}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
