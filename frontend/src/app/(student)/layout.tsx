"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  LayoutDashboard,
  Clock,
  CalendarCheck,
  BookOpen,
  Award,
  CreditCard,
  School,
  Loader2,
  ListChecks,
  HelpCircle,
} from "lucide-react";
import StudentScopeContextBanner, { StudentContextData } from "@/components/student/StudentScopeContextBanner";
import StudentFirstLoginPasswordModal from "@/components/student/StudentFirstLoginPasswordModal";

const NAV_ITEMS = [
  { label: "Overview", href: "/student", icon: LayoutDashboard },
  { label: "Timetable", href: "/student/timetable", icon: Clock },
  { label: "Attendance", href: "/student/attendance", icon: CalendarCheck },
  { label: "Homework", href: "/student/assignments", icon: BookOpen },
  { label: "Syllabus", href: "/student/syllabus", icon: ListChecks },
  { label: "Exams & Results", href: "/student/results", icon: Award },
  { label: "Doubts & Queries", href: "/student/queries", icon: HelpCircle },
  { label: "Fees & Receipts", href: "/student/fees", icon: CreditCard },
];

export default function StudentLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [context, setContext] = useState<StudentContextData | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchContext = useCallback(async () => {
    try {
      const res = await fetch("/api/v1/student/context");
      if (res.ok) {
        const data = await res.json();
        setContext(data);
      } else if (res.status === 401 || res.status === 403) {
        window.location.href = "/login";
      }
    } catch (err) {
      console.error("Failed to load student context", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchContext();
  }, [fetchContext]);

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col lg:flex-row text-slate-800">
      {/* Desktop Sidebar (Left) */}
      <aside className="hidden lg:flex flex-col w-64 bg-slate-900 border-r border-slate-800 text-white shrink-0">
        {/* Brand / Logo */}
        <div className="p-6 border-b border-slate-800 flex items-center gap-3">
          {context?.school_profile?.logo_url ? (
            <img
              src={context.school_profile.logo_url}
              alt={context.school_profile.name}
              className="w-9 h-9 rounded-xl object-contain bg-white p-1 shrink-0"
            />
          ) : (
            <div className="w-9 h-9 bg-blue-600 rounded-xl flex items-center justify-center text-white shadow-md shadow-blue-500/20 shrink-0">
              <School className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <h2 className="text-sm font-bold tracking-tight text-white leading-tight truncate">
              {context?.school_profile?.name || "Student Portal"}
            </h2>
            <p className="text-[11px] text-slate-400 font-medium truncate">
              {context?.school_profile?.school_code
                ? `${context.school_profile.school_code} • Student Hub`
                : "Student Learning Hub"}
            </p>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="p-4 space-y-1.5 flex-1">
          <div className="px-3 py-2 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
            Academic Navigation
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-xs font-semibold transition ${
                  isActive
                    ? "bg-blue-600 text-white shadow-xs shadow-blue-500/30"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? "text-white" : "text-slate-400"}`} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Bottom Placement Info */}
        {context?.placement && (
          <div className="p-4 border-t border-slate-800 text-xs">
            <div className="bg-slate-800/80 rounded-xl p-3 border border-slate-700/60">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 block font-semibold">
                Class Allocation
              </span>
              <span className="text-sm font-bold text-slate-200 mt-0.5 block truncate">
                {context.placement.class_name} - {context.placement.section_name}
              </span>
              <span className="text-[11px] text-blue-400 font-medium mt-1 block">
                {context.placement.inherited_subjects_count} subjects enrolled
              </span>
            </div>
          </div>
        )}
      </aside>

      {/* Main Container */}
      <div className="flex-1 flex flex-col min-w-0 pb-16 lg:pb-0">
        {/* Top Identity Banner */}
        <StudentScopeContextBanner context={context} onRefresh={fetchContext} />

        {/* Main Routed Content */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl mx-auto w-full">
          {loading ? (
            <div className="py-24 flex flex-col items-center justify-center gap-3">
              <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
              <p className="text-xs font-medium text-slate-500">Loading student workspace...</p>
            </div>
          ) : (
            children
          )}
        </main>
      </div>

      {/* Mobile Bottom Navigation Bar */}
      <nav className="lg:hidden fixed bottom-0 left-0 right-0 z-40 bg-white/95 backdrop-blur-md border-t border-slate-200 px-2 py-1.5 flex items-center justify-around shadow-lg">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center gap-0.5 py-1 px-2 rounded-lg text-[10px] font-semibold transition ${
                isActive ? "text-blue-600" : "text-slate-500 hover:text-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span className="truncate max-w-[55px]">{item.label}</span>
            </Link>
          );
        })}
      </nav>

      {/* Unclosable Blocking First-Login Password Modal */}
      {context?.must_change_password && (
        <StudentFirstLoginPasswordModal
          isOpen={true}
          isForced={true}
          onSuccess={fetchContext}
        />
      )}
    </div>
  );
}
