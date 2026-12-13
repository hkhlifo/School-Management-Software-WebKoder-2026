"use client";

import React, { useState, useEffect } from "react";
import {
  BarChart3,
  Award,
  Layers,
  Users,
  Loader2,
  TrendingUp,
  ChevronRight,
  GraduationCap,
  ArrowUpDown,
  BookOpen,
} from "lucide-react";

interface ClassPerformance {
  class_id: string;
  class_name: string;
  average_percentage_score: number;
  pass_percentage: number;
  total_students_assessed: number;
  top_subject?: { name: string; average_score: number } | null;
  lowest_subject?: { name: string; average_score: number } | null;
  attendance_average_pct: number;
}

interface SectionComparison {
  section_id: string;
  section_name: string;
  class_teacher_name: string;
  student_count: number;
  overall_average_score: number;
  highest_score_pct?: number;
  lowest_score_pct?: number;
  highest_score?: number;
  lowest_score?: number;
  attendance_average_pct?: number;
  pass_percentage: number;
  grade_distribution: Record<string, number>;
}

interface SubjectBreakdownItem {
  subject_id: string;
  subject_name: string;
  section_a: {
    section_id: string;
    section_name: string;
    average_score: number;
    teacher_name: string;
  };
  section_b: {
    section_id: string;
    section_name: string;
    average_score: number;
    teacher_name: string;
  };
  delta: number;
  leading_section: string;
}

export default function PerformancePage() {
  const [classes, setClasses] = useState<ClassPerformance[]>([]);
  const [selectedClassId, setSelectedClassId] = useState<string>("");
  const [loading, setLoading] = useState(true);

  // Section comparison
  const [sections, setSections] = useState<SectionComparison[]>([]);
  const [subjectBreakdown, setSubjectBreakdown] = useState<SubjectBreakdownItem[]>([]);
  const [comparisonLoading, setComparisonLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchClassAverages();
  }, []);

  const fetchClassAverages = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/v1/principal/analytics/classes");
      if (res.ok) {
        const data = await res.json();
        const list: ClassPerformance[] = data.classes || [];
        setClasses(list);
        if (list.length > 0 && !selectedClassId) {
          setSelectedClassId(list[0].class_id);
        }
      } else {
        setError("Failed to load academic averages.");
      }
    } catch {
      setError("Network error loading performance data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!selectedClassId) return;
    fetchSectionComparison(selectedClassId);
  }, [selectedClassId]);

  const fetchSectionComparison = async (classId: string) => {
    setComparisonLoading(true);
    try {
      const res = await fetch(`/api/v1/principal/analytics/classes/${classId}/compare-sections`);
      if (res.ok) {
        const data = await res.json();
        setSections(data.sections || []);
        setSubjectBreakdown(data.subject_breakdown || []);
      }
    } catch {
      setError("Failed to load section comparison.");
    } finally {
      setComparisonLoading(false);
    }
  };

  const selectedClass = classes.find((c) => c.class_id === selectedClassId);

  return (
    <div className="space-y-6 max-w-7xl mx-auto pb-12">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900 tracking-tight flex items-center gap-2">
            Academic Performance Analytics
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Institutional score distributions, class averages, and Section-vs-Section head-to-head comparison.
          </p>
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
          <p className="text-xs text-slate-500 font-medium">Computing academic evaluation aggregates...</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Left: Class Selection List */}
          <div className="lg:col-span-4 bg-white border border-slate-200/80 rounded-2xl p-4 shadow-xs space-y-3">
            <div className="flex items-center justify-between px-1">
              <span className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-600" />
                Class Averages
              </span>
              <span className="text-[11px] font-semibold text-slate-400">{classes.length} Classes</span>
            </div>

            <div className="space-y-1.5 max-h-[620px] overflow-y-auto pr-1">
              {classes.map((c) => {
                const isSelected = c.class_id === selectedClassId;
                return (
                  <button
                    key={c.class_id}
                    onClick={() => setSelectedClassId(c.class_id)}
                    className={`w-full text-left p-3 rounded-xl border transition-all flex items-center justify-between ${
                      isSelected
                        ? "bg-indigo-50/70 border-indigo-200 shadow-2xs"
                        : "bg-white hover:bg-slate-50 border-slate-200/70"
                    }`}
                  >
                    <div>
                      <div className={`text-xs font-bold ${isSelected ? "text-indigo-900" : "text-slate-800"}`}>
                        {c.class_name}
                      </div>
                      <div className="text-[10px] text-slate-400 mt-0.5">
                        Pass Rate: {c.pass_percentage}%
                      </div>
                    </div>
                    <div className="text-right">
                      <span className={`text-xs font-bold px-2 py-0.5 rounded-md ${
                        isSelected ? "bg-indigo-100 text-indigo-700" : "bg-slate-100 text-slate-700"
                      }`}>
                        {c.average_percentage_score}%
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right: Section-vs-Section Head-to-Head Comparison */}
          <div className="lg:col-span-8 space-y-4">
            {selectedClass && (
              <div className="bg-white border border-slate-200/80 rounded-2xl p-5 shadow-xs space-y-6">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-4">
                  <div>
                    <h2 className="text-base font-bold text-slate-900">
                      {selectedClass.class_name} — Section Comparator
                    </h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Side-by-side performance metrics across sections in {selectedClass.class_name}.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-indigo-700 bg-indigo-50 border border-indigo-100 px-3 py-1 rounded-xl">
                      Class Average: {selectedClass.average_percentage_score}%
                    </span>
                  </div>
                </div>

                {comparisonLoading ? (
                  <div className="py-16 flex flex-col items-center justify-center">
                    <Loader2 className="w-6 h-6 text-indigo-600 animate-spin mb-2" />
                    <p className="text-xs text-slate-400 font-medium">Comparing sections...</p>
                  </div>
                ) : sections.length === 0 ? (
                  <div className="py-12 text-center text-slate-400 text-xs">
                    No section performance records available for this class.
                  </div>
                ) : (
                  <>
                    {/* Overall Section Cards */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {sections.map((sec) => (
                        <div
                          key={sec.section_id}
                          className="p-4 rounded-xl border border-slate-200/80 bg-slate-50/30 space-y-3"
                        >
                          <div className="flex items-center justify-between">
                            <div>
                              <span className="text-xs font-bold text-slate-900">
                                {selectedClass.class_name} — {sec.section_name}
                              </span>
                              <div className="text-[10px] text-slate-400 mt-0.5">
                                Class Teacher: {sec.class_teacher_name}
                              </div>
                            </div>
                            <span className="text-xs font-bold text-indigo-600 bg-indigo-50 border border-indigo-100 px-2.5 py-1 rounded-lg">
                              {sec.overall_average_score}% Avg
                            </span>
                          </div>

                          <div className="grid grid-cols-3 gap-2 pt-2 border-t border-slate-100 text-center">
                            <div className="bg-white p-2 rounded-lg border border-slate-200/60">
                              <span className="text-[10px] text-slate-400 block">Enrolled</span>
                              <span className="text-xs font-bold text-slate-800">{sec.student_count}</span>
                            </div>
                            <div className="bg-white p-2 rounded-lg border border-slate-200/60">
                              <span className="text-[10px] text-slate-400 block">Highest</span>
                              <span className="text-xs font-bold text-emerald-600">
                                {sec.highest_score ?? sec.highest_score_pct}%
                              </span>
                            </div>
                            <div className="bg-white p-2 rounded-lg border border-slate-200/60">
                              <span className="text-[10px] text-slate-400 block">Pass Rate</span>
                              <span className="text-xs font-bold text-slate-800">{sec.pass_percentage}%</span>
                            </div>
                          </div>

                          <div className="pt-2">
                            <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider block mb-1">
                              Grade Distribution
                            </span>
                            <div className="flex items-center gap-1.5 flex-wrap">
                              {Object.entries(sec.grade_distribution || {}).map(([grade, count]) => (
                                <span
                                  key={grade}
                                  className="text-[10px] px-2 py-0.5 rounded-md bg-white border border-slate-200 font-medium text-slate-700"
                                >
                                  {grade}: {count}
                                </span>
                              ))}
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>

                    {/* Subject-by-Subject Variance Table */}
                    {subjectBreakdown.length > 0 && (
                      <div className="pt-4 border-t border-slate-100 space-y-3">
                        <div className="flex items-center justify-between">
                          <div>
                            <h3 className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
                              <BookOpen className="w-3.5 h-3.5 text-indigo-600" />
                              Subject-by-Subject Variance Analysis
                            </h3>
                            <p className="text-[10px] text-slate-400 mt-0.5">
                              Side-by-side performance comparing sections per subject alongside assigned faculty.
                            </p>
                          </div>
                        </div>

                        <div className="overflow-x-auto rounded-xl border border-slate-200">
                          <table className="w-full text-left text-xs border-collapse">
                            <thead>
                              <tr className="bg-slate-50 border-b border-slate-200 text-slate-500 font-semibold text-[11px]">
                                <th className="p-3">Subject</th>
                                <th className="p-3">
                                  {subjectBreakdown[0]?.section_a?.section_name || "Section A"} Avg & Faculty
                                </th>
                                <th className="p-3">
                                  {subjectBreakdown[0]?.section_b?.section_name || "Section B"} Avg & Faculty
                                </th>
                                <th className="p-3 text-right">Delta</th>
                                <th className="p-3 text-right">Leading Section</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 bg-white">
                              {subjectBreakdown.map((row) => {
                                const isPositive = row.delta > 0;
                                const isNegative = row.delta < 0;

                                return (
                                  <tr key={row.subject_id} className="hover:bg-slate-50/50 transition-colors">
                                    <td className="p-3 font-semibold text-slate-900">
                                      {row.subject_name}
                                    </td>
                                    <td className="p-3">
                                      <div className="font-bold text-slate-800">{row.section_a.average_score}%</div>
                                      <div className="text-[10px] text-slate-400">{row.section_a.teacher_name}</div>
                                    </td>
                                    <td className="p-3">
                                      <div className="font-bold text-slate-800">{row.section_b.average_score}%</div>
                                      <div className="text-[10px] text-slate-400">{row.section_b.teacher_name}</div>
                                    </td>
                                    <td className="p-3 text-right">
                                      <span
                                        className={`inline-block text-xs font-bold px-2 py-0.5 rounded-md ${
                                          isPositive
                                            ? "bg-emerald-50 text-emerald-700"
                                            : isNegative
                                            ? "bg-rose-50 text-rose-700"
                                            : "bg-slate-100 text-slate-600"
                                        }`}
                                      >
                                        {isPositive ? `+${row.delta}%` : `${row.delta}%`}
                                      </span>
                                    </td>
                                    <td className="p-3 text-right">
                                      <span
                                        className={`inline-block text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                                          row.leading_section === "Equal"
                                            ? "bg-slate-100 text-slate-600"
                                            : "bg-indigo-50 text-indigo-700 border border-indigo-100"
                                        }`}
                                      >
                                        {row.leading_section}
                                      </span>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
