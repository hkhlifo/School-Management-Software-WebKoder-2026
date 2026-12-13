"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  BookOpen,
  Calendar,
  Clock,
  Layers,
  MapPin,
  RefreshCw,
} from "lucide-react";

interface TeacherTimetableSlot {
  slot_id: string;
  day_of_week: number;
  day_name: string;
  period_number: number;
  section_id: string;
  class_id: string;
  class_name: string;
  section_name: string;
  subject_id: string;
  subject_name: string;
  subject_code: string;
  room: string;
  start_time: string;
  end_time: string;
}

interface TeacherTimetablePayload {
  academic_session: string;
  weekly_periods_count: number;
  total_weekly_hours: number;
  busiest_day: string;
  free_periods_count: number;
  slots: TeacherTimetableSlot[];
  total_slots: number;
}

const DAYS = [
  { num: 1, label: "Monday" },
  { num: 2, label: "Tuesday" },
  { num: 3, label: "Wednesday" },
  { num: 4, label: "Thursday" },
  { num: 5, label: "Friday" },
  { num: 6, label: "Saturday" },
];

export default function TeacherTimetablePage() {
  const [data, setData] = useState<TeacherTimetablePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedDay, setSelectedDay] = useState<number | "ALL">("ALL");

  const fetchTimetable = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/teacher/timetable", {
        credentials: "include",
      });
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json?.detail || "Failed to load teacher schedule.");
      }
      setData(json.data || json);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load schedule.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchTimetable();
  }, [fetchTimetable]);

  const slotsByDay = useMemo(() => {
    const map: Record<number, TeacherTimetableSlot[]> = {
      1: [],
      2: [],
      3: [],
      4: [],
      5: [],
      6: [],
    };
    for (const slot of data?.slots || []) {
      if (!map[slot.day_of_week]) map[slot.day_of_week] = [];
      map[slot.day_of_week].push(slot);
    }
    for (const dayNum of Object.keys(map)) {
      map[Number(dayNum)].sort((a, b) => a.period_number - b.period_number);
    }
    return map;
  }, [data]);

  const visibleDays =
    selectedDay === "ALL"
      ? DAYS
      : DAYS.filter((d) => d.num === selectedDay);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <Calendar className="w-6 h-6 text-indigo-600" />
            My Teaching Schedule
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Weekly period timetable across your assigned classes and sections
            {data?.academic_session ? ` (${data.academic_session})` : ""}.
          </p>
        </div>

        <button
          type="button"
          onClick={fetchTimetable}
          disabled={loading}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 shadow-2xs cursor-pointer self-start sm:self-auto"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh Schedule
        </button>
      </div>

      {/* KPI Summary Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Weekly Periods
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">
            {data?.weekly_periods_count ?? 0}
          </div>
          <div className="text-xs text-slate-500 mt-0.5">Scheduled classes / week</div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Weekly Teaching Hours
          </div>
          <div className="text-2xl font-bold text-indigo-600 mt-1">
            {data?.total_weekly_hours ?? 0} hrs
          </div>
          <div className="text-xs text-slate-500 mt-0.5">Estimated lecture load</div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Busiest Day
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">
            {data?.busiest_day || "None"}
          </div>
          <div className="text-xs text-slate-500 mt-0.5">Highest period count</div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Free Periods
          </div>
          <div className="text-2xl font-bold text-emerald-600 mt-1">
            {data?.free_periods_count ?? 48}
          </div>
          <div className="text-xs text-slate-500 mt-0.5">Prep &amp; grading slots</div>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2.5">
          <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Day Filter Tabs */}
      <div className="flex items-center gap-2 flex-wrap">
        <button
          type="button"
          onClick={() => setSelectedDay("ALL")}
          className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
            selectedDay === "ALL"
              ? "bg-indigo-600 text-white shadow-xs"
              : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
          }`}
        >
          Full Week
        </button>
        {DAYS.map((day) => {
          const count = slotsByDay[day.num]?.length || 0;
          return (
            <button
              key={day.num}
              type="button"
              onClick={() => setSelectedDay(day.num)}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-colors cursor-pointer flex items-center gap-1.5 ${
                selectedDay === day.num
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              <span>{day.label}</span>
              <span
                className={`px-1.5 py-0.5 rounded-full text-[10px] ${
                  selectedDay === day.num
                    ? "bg-indigo-500 text-white"
                    : "bg-slate-100 text-slate-500"
                }`}
              >
                {count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Schedule Content */}
      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 text-center text-xs text-slate-500 flex flex-col items-center gap-2">
          <RefreshCw className="w-5 h-5 animate-spin text-indigo-500" />
          <span>Loading your weekly timetable...</span>
        </div>
      ) : (data?.slots?.length || 0) === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-12 text-center space-y-2">
          <Calendar className="w-10 h-10 text-slate-300 mx-auto" />
          <h3 className="text-sm font-bold text-slate-800">No Periods Scheduled Yet</h3>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Your Principal has not assigned any timetable periods to your profile for this academic
            session yet. Once scheduled, your daily and weekly classes will appear here automatically.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {visibleDays.map((day) => {
            const daySlots = slotsByDay[day.num] || [];
            return (
              <div
                key={day.num}
                className="bg-white rounded-2xl border border-slate-200 shadow-2xs overflow-hidden flex flex-col"
              >
                <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                  <span className="text-sm font-bold text-slate-900">{day.label}</span>
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                    {daySlots.length} {daySlots.length === 1 ? "Period" : "Periods"}
                  </span>
                </div>

                {daySlots.length === 0 ? (
                  <div className="p-6 text-center text-xs text-slate-400">
                    No classes scheduled on {day.label}.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-100">
                    {daySlots.map((slot) => (
                      <div key={slot.slot_id} className="p-4 hover:bg-slate-50/70 transition-colors">
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="inline-flex items-center justify-center w-7 h-7 rounded-lg bg-indigo-50 text-indigo-700 font-bold text-xs border border-indigo-100 shrink-0">
                              P{slot.period_number}
                            </span>
                            <div>
                              <div className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
                                <BookOpen className="w-3.5 h-3.5 text-indigo-500" />
                                <span>{slot.subject_name}</span>
                              </div>
                              <div className="text-[11px] text-slate-500 flex items-center gap-1 mt-0.5">
                                <Layers className="w-3 h-3 text-slate-400" />
                                <span>
                                  {slot.class_name} — Section {slot.section_name}
                                </span>
                              </div>
                            </div>
                          </div>

                          <div className="text-right shrink-0">
                            <div className="text-[11px] font-semibold text-slate-700 flex items-center justify-end gap-1">
                              <Clock className="w-3 h-3 text-slate-400" />
                              <span>
                                {slot.start_time}
                                {slot.end_time ? ` – ${slot.end_time}` : ""}
                              </span>
                            </div>
                            <div className="text-[11px] text-slate-400 flex items-center justify-end gap-1 mt-0.5">
                              <MapPin className="w-3 h-3" />
                              <span>{slot.room}</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
