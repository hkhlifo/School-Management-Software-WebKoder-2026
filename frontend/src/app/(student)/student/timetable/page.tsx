"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  Clock,
  Calendar,
  BookOpen,
  User,
  Filter,
  MapPin,
  Sparkles,
  ShieldCheck,
  ChevronRight,
  GraduationCap,
} from "lucide-react";

interface SlotDetail {
  slot_id: string;
  period_number: number;
  start_time: string;
  end_time: string;
  subject_id: string;
  subject_name: string;
  subject_code: string | null;
  teacher_id: string;
  teacher_name: string;
  room_number: string | null;
}

interface FacultyRosterItem {
  subject_id: string;
  subject_name: string;
  subject_code: string | null;
  teacher_id: string | null;
  teacher_name: string | null;
  weekly_periods_count: number;
}

interface TimetableResponse {
  section_id: string;
  section_name: string;
  class_id: string;
  class_name: string;
  session_id: string;
  session_name: string;
  homeroom_teacher: {
    teacher_id: string;
    teacher_name: string;
    email: string;
  } | null;
  grid: Record<string, Record<number, SlotDetail | null>>;
  subject_faculty_roster: FacultyRosterItem[];
}

const DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY"] as const;

export default function StudentTimetablePage() {
  const [data, setData] = useState<TimetableResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedSubject, setSelectedSubject] = useState<string>("ALL");
  const [mobileActiveDay, setMobileActiveDay] = useState<string>("MONDAY");

  useEffect(() => {
    async function loadTimetable() {
      try {
        const res = await fetch("/api/v1/student/timetable");
        if (res.ok) {
          const json = await res.json();
          setData(json);
        }
      } catch (err) {
        console.error("Failed to fetch student timetable", err);
      } finally {
        setLoading(false);
      }
    }
    loadTimetable();

    // Default mobile active day to today if Mon-Sat
    const dayOfWeekIndex = new Date().getDay(); // 0 is Sun, 1 is Mon...
    if (dayOfWeekIndex >= 1 && dayOfWeekIndex <= 6) {
      setMobileActiveDay(DAYS[dayOfWeekIndex - 1]);
    }
  }, []);

  // Distinct subjects for filter dropdown
  const subjectOptions = useMemo(() => {
    if (!data) return [];
    return data.subject_faculty_roster || [];
  }, [data]);

  if (loading) {
    return (
      <div className="py-20 flex flex-col items-center justify-center space-y-3 text-slate-400">
        <div className="w-8 h-8 border-3 border-blue-600 border-t-transparent rounded-full animate-spin" />
        <p className="text-xs font-semibold tracking-wider uppercase text-slate-500">
          Loading Master Class Timetable & Faculty Mapping...
        </p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="p-8 bg-white rounded-2xl border border-red-200 text-center text-red-600">
        <h3 className="font-bold text-base">Unable to load timetable</h3>
        <p className="text-xs text-slate-500 mt-1">Please ensure your enrollment record is active.</p>
      </div>
    );
  }

  const { grid, homeroom_teacher, subject_faculty_roster } = data;

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* 1. Header & Context Ribbon */}
      <div className="bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-extrabold tracking-wider uppercase px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200">
              {data.session_name}
            </span>
            <span className="text-xs text-slate-400">&bull;</span>
            <span className="text-xs font-bold text-slate-600">
              {data.class_name} &bull; {data.section_name}
            </span>
          </div>

          <h2 className="text-2xl font-extrabold text-slate-900 tracking-tight mt-1">
            Weekly Master Timetable
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Conflict-free 6-day curriculum schedule & period allocations
          </p>
        </div>

        {/* Homeroom Teacher Badge & Subject Filter */}
        <div className="flex flex-wrap items-center gap-3">
          {homeroom_teacher && (
            <div className="flex items-center gap-2.5 px-3.5 py-2 bg-indigo-50/70 border border-indigo-200/80 rounded-xl text-indigo-950">
              <div className="w-8 h-8 rounded-lg bg-indigo-600 text-white flex items-center justify-center font-bold text-xs">
                HT
              </div>
              <div>
                <span className="text-[10px] uppercase font-bold tracking-wider text-indigo-700 block">
                  Homeroom Teacher
                </span>
                <span className="text-xs font-bold text-indigo-900 block">
                  {homeroom_teacher.teacher_name}
                </span>
              </div>
            </div>
          )}

          {/* Subject Filter Dropdown */}
          <div className="flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-xl px-3 py-1.5">
            <Filter className="w-4 h-4 text-slate-400" />
            <select
              value={selectedSubject}
              onChange={(e) => setSelectedSubject(e.target.value)}
              className="bg-transparent text-xs font-bold text-slate-700 focus:outline-hidden cursor-pointer"
            >
              <option value="ALL">All Subjects ({subjectOptions.length})</option>
              {subjectOptions.map((sb) => (
                <option key={sb.subject_id} value={sb.subject_id}>
                  {sb.subject_name} ({sb.subject_code || "Core"})
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* 2. Desktop Matrix Grid (Visible on md and up) */}
      <div className="hidden md:block bg-white rounded-2xl border border-slate-200/90 shadow-2xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse min-w-[900px]">
            <thead>
              <tr className="bg-slate-50/90 border-b border-slate-200 text-[11px] font-extrabold uppercase tracking-wider text-slate-500">
                <th className="py-3 px-4 w-28 text-center border-r border-slate-200">Period</th>
                {DAYS.map((day) => (
                  <th key={day} className="py-3 px-4 border-r border-slate-200 last:border-r-0">
                    {day}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {[1, 2, 3, 4, 5, 6, 7, 8].map((periodNum) => {
                return (
                  <tr key={periodNum} className="hover:bg-slate-50/50 transition-colors">
                    {/* Period Time Column */}
                    <td className="py-3 px-3 text-center bg-slate-50/50 border-r border-slate-200">
                      <span className="font-extrabold text-slate-900 block">Period {periodNum}</span>
                      <span className="text-[10px] text-slate-400 block font-medium mt-0.5">
                        {grid.MONDAY?.[periodNum]?.start_time || "08:30"} -{" "}
                        {grid.MONDAY?.[periodNum]?.end_time || "09:15"}
                      </span>
                    </td>

                    {/* Day Slot Cells */}
                    {DAYS.map((day) => {
                      const slot = grid[day]?.[periodNum] || null;
                      const isFilteredMatch =
                        selectedSubject === "ALL" ||
                        (slot && slot.subject_id === selectedSubject);

                      if (!slot) {
                        return (
                          <td
                            key={day}
                            className="py-2.5 px-3 border-r border-slate-100 last:border-r-0 text-slate-300 bg-slate-50/20"
                          >
                            <div className="p-2.5 rounded-xl border border-dashed border-slate-200 text-center text-[11px] text-slate-400">
                              Self-Study / Free
                            </div>
                          </td>
                        );
                      }

                      return (
                        <td
                          key={day}
                          className={`py-2.5 px-3 border-r border-slate-100 last:border-r-0 transition-opacity ${
                            isFilteredMatch ? "opacity-100" : "opacity-30"
                          }`}
                        >
                          <div className="p-2.5 rounded-xl border border-blue-100/80 bg-blue-50/40 hover:bg-blue-50 transition-all shadow-2xs">
                            <div className="flex items-center justify-between">
                              <span className="font-bold text-slate-900 text-xs truncate max-w-[120px]">
                                {slot.subject_name}
                              </span>
                              {slot.subject_code && (
                                <span className="text-[9px] font-extrabold px-1.5 py-0.5 rounded-md bg-blue-100 text-blue-800">
                                  {slot.subject_code}
                                </span>
                              )}
                            </div>

                            <div className="flex items-center gap-1 text-[11px] text-slate-600 mt-1 truncate">
                              <User className="w-3 h-3 text-slate-400 shrink-0" />
                              <span className="truncate">{slot.teacher_name || "Faculty"}</span>
                            </div>

                            {slot.room_number && (
                              <div className="flex items-center gap-1 text-[10px] text-slate-400 mt-0.5">
                                <MapPin className="w-2.5 h-2.5 text-slate-400 shrink-0" />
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

      {/* 3. Mobile Day-Switcher Tabs & Card List (Visible on mobile only) */}
      <div className="block md:hidden space-y-4">
        {/* Day Selector Pills */}
        <div className="flex items-center gap-1 overflow-x-auto pb-1">
          {DAYS.map((day) => (
            <button
              key={day}
              onClick={() => setMobileActiveDay(day)}
              className={`px-3 py-2 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                mobileActiveDay === day
                  ? "bg-blue-600 text-white shadow-2xs"
                  : "bg-white text-slate-600 border border-slate-200"
              }`}
            >
              {day.slice(0, 3)}
            </button>
          ))}
        </div>

        {/* Period Cards for Active Day */}
        <div className="space-y-3">
          {[1, 2, 3, 4, 5, 6, 7, 8].map((pNum) => {
            const slot = grid[mobileActiveDay]?.[pNum] || null;
            const isFilteredMatch =
              selectedSubject === "ALL" || (slot && slot.subject_id === selectedSubject);

            if (!isFilteredMatch) return null;

            return (
              <div
                key={pNum}
                className="bg-white rounded-xl p-4 border border-slate-200/90 shadow-2xs flex items-start justify-between gap-3"
              >
                <div className="flex items-start gap-3">
                  <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-700 font-extrabold text-xs flex items-center justify-center border border-blue-200/60 shrink-0">
                    P{pNum}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-900 text-sm">
                        {slot ? slot.subject_name : "Self-Study / Library"}
                      </span>
                      {slot?.subject_code && (
                        <span className="text-[10px] font-extrabold px-1.5 py-0.5 rounded-md bg-blue-100 text-blue-800">
                          {slot.subject_code}
                        </span>
                      )}
                    </div>

                    <div className="text-xs text-slate-500 mt-0.5">
                      {slot?.start_time || "08:30"} - {slot?.end_time || "09:15"}
                      {slot?.room_number && ` • Room ${slot.room_number}`}
                    </div>

                    {slot?.teacher_name && (
                      <div className="flex items-center gap-1.5 text-xs text-slate-600 mt-1 font-medium">
                        <User className="w-3.5 h-3.5 text-slate-400" />
                        <span>{slot.teacher_name}</span>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* 4. Section Subject & Faculty Roster */}
      <div className="bg-white rounded-2xl p-6 border border-slate-200/90 shadow-2xs">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl">
            <GraduationCap className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-base font-bold text-slate-900">
              Section Subject & Faculty Roster
            </h3>
            <p className="text-xs text-slate-500">
              Inherited curriculum subjects & designated instructors for this section
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {subject_faculty_roster.map((item) => (
            <div
              key={item.subject_id}
              className="p-4 rounded-xl border border-slate-100 bg-slate-50/60 hover:bg-slate-50 transition-colors flex items-start justify-between"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-bold text-slate-900 text-sm">{item.subject_name}</span>
                  {item.subject_code && (
                    <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-slate-200 text-slate-700">
                      {item.subject_code}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-1.5 text-xs text-slate-600 mt-1 font-medium">
                  <User className="w-3.5 h-3.5 text-slate-400" />
                  <span>{item.teacher_name || "Unassigned"}</span>
                </div>
              </div>

              <div className="text-right">
                <span className="text-xs font-bold text-blue-700 bg-blue-50 px-2.5 py-1 rounded-lg border border-blue-100 block">
                  {item.weekly_periods_count} Periods/Wk
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
