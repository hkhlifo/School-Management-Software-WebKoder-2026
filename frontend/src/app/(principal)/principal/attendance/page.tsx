"use client";

import React, { useState, useEffect } from "react";
import {
  Clock,
  AlertTriangle,
  Users,
  CheckCircle2,
  Calendar,
  Loader2,
  ArrowUpRight,
  ShieldAlert,
  ChevronRight,
  Filter,
} from "lucide-react";

interface SectionAttendance {
  section_id: string;
  section_name: string;
  class_name: string;
  attendance_percentage: number;
  student_count: number;
}

interface ChronicAbsentee {
  student_id: string;
  admission_number: string;
  student_name: string;
  class_name: string;
  section_name: string;
  attendance_percentage: number;
  total_days_tracked: number;
}

export default function AttendancePage() {
  const [loading, setLoading] = useState(true);
  const [overallPct, setOverallPct] = useState<number>(0);
  const [sections, setSections] = useState<SectionAttendance[]>([]);
  const [watchlist, setWatchlist] = useState<ChronicAbsentee[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchAttendanceData();
  }, []);

  const fetchAttendanceData = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/principal/attendance/overview");
      if (res.ok) {
        const data = await res.json();
        setOverallPct(data.school_wide_attendance_percentage || 0);
        setSections(data.sections_breakdown || []);
        setWatchlist(data.chronic_absentees_watchlist || []);
      } else {
        setError("Failed to load attendance metrics.");
      }
    } catch {
      setError("Network error loading attendance analytics.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight flex items-center gap-2">
            Student Attendance Analytics
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            School-wide presence telemetry, section-by-section breakdown, and chronic absentee watchlist (&lt;75%).
          </p>
        </div>

        <div className="flex items-center gap-3">
          <div className="bg-white border border-slate-200/80 rounded-xl px-3.5 py-1.5 flex items-center gap-2 shadow-xs">
            <span className="text-xs text-slate-500 font-medium">Institutional Average:</span>
            <span className="text-xs font-bold text-emerald-600 bg-emerald-50 px-2 py-0.5 rounded-md">
              {overallPct}%
            </span>
          </div>
        </div>
      </div>

      {error && (
        <div className="p-3.5 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-800">
          {error}
        </div>
      )}

      {loading ? (
        <div className="bg-white border border-slate-200/80 rounded-2xl p-16 flex flex-col items-center justify-center shadow-xs">
          <Loader2 className="w-7 h-7 text-indigo-600 animate-spin mb-3" />
          <p className="text-xs text-slate-500 font-medium">Computing attendance aggregates...</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Chronic Absentee Watchlist (<75%) */}
          <div className="lg:col-span-5 bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-8 h-8 rounded-xl bg-rose-50 border border-rose-100 flex items-center justify-center text-rose-600">
                  <AlertTriangle className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-xs font-bold text-slate-900">Chronic Absentee Watchlist</h3>
                  <p className="text-[10px] text-slate-400">Attendance &lt; 75% threshold</p>
                </div>
              </div>
              <span className="text-xs font-bold px-2.5 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                {watchlist.length} Flagged
              </span>
            </div>

            {watchlist.length === 0 ? (
              <div className="py-12 text-center text-slate-400 text-xs">
                <CheckCircle2 className="w-8 h-8 text-emerald-500 mx-auto mb-2" />
                <p>No students below the 75% attendance threshold.</p>
              </div>
            ) : (
              <div className="divide-y divide-slate-100 max-h-[540px] overflow-y-auto">
                {watchlist.map((st) => (
                  <div key={st.student_id} className="py-3 flex items-center justify-between gap-3">
                    <div>
                      <div className="text-xs font-bold text-slate-900">{st.student_name}</div>
                      <div className="text-[10px] text-slate-400 font-mono mt-0.5">
                        {st.admission_number} • {st.class_name} - {st.section_name}
                      </div>
                    </div>
                    <div className="text-right">
                      <span className="text-xs font-bold text-rose-600 bg-rose-50 border border-rose-100 px-2 py-0.5 rounded-md">
                        {st.attendance_percentage}%
                      </span>
                      <div className="text-[10px] text-slate-400 mt-0.5">{st.total_days_tracked} Days Tracked</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Section Attendance Breakdown */}
          <div className="lg:col-span-7 bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-xs font-bold text-slate-900">Section Attendance Breakdown</h3>
                <p className="text-[10px] text-slate-400">Comparative active student attendance per section</p>
              </div>
              <span className="text-xs text-slate-400 font-medium">
                {sections.length} Sections Active
              </span>
            </div>

            <div className="space-y-2.5 max-h-[540px] overflow-y-auto pr-1">
              {sections.map((sec) => (
                <div
                  key={sec.section_id}
                  className="p-3.5 rounded-xl border border-slate-200/70 bg-slate-50/40 flex items-center justify-between hover:bg-slate-50 transition-colors"
                >
                  <div className="flex items-center gap-3">
                    <div className="w-8 h-8 rounded-lg bg-indigo-50 border border-indigo-100 flex items-center justify-center text-indigo-600 font-bold text-xs">
                      {sec.class_name.replace("Class ", "")}
                    </div>
                    <div>
                      <div className="text-xs font-bold text-slate-900">
                        {sec.class_name} — {sec.section_name}
                      </div>
                      <div className="text-[11px] text-slate-400 mt-0.5 flex items-center gap-1.5">
                        <Users className="w-3 h-3 text-slate-400" />
                        <span>{sec.student_count} Students Enrolled</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <span
                        className={`text-xs font-bold px-2.5 py-1 rounded-lg ${
                          sec.attendance_percentage >= 80
                            ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                            : sec.attendance_percentage >= 75
                            ? "bg-amber-50 text-amber-700 border border-amber-200"
                            : "bg-rose-50 text-rose-700 border border-rose-200"
                        }`}
                      >
                        {sec.attendance_percentage}%
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
