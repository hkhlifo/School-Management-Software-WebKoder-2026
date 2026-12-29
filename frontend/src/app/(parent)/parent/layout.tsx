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
  Mail,
  MessageSquare,
  ShieldCheck,
  Users,
} from "lucide-react";
import ParentTopContextBar, { ParentContextData } from "@/components/parent/ParentTopContextBar";
import ParentFirstLoginPasswordModal from "@/components/parent/ParentFirstLoginPasswordModal";

const NAV_ITEMS = [
  { label: "Overview", href: "/parent", icon: LayoutDashboard },
  { label: "Timetable", href: "/parent/timetable", icon: Clock },
  { label: "Attendance", href: "/parent/attendance", icon: CalendarCheck },
  { label: "Homework", href: "/parent/assignments", icon: BookOpen },
  { label: "Syllabus", href: "/parent/syllabus", icon: ListChecks },
  { label: "Results", href: "/parent/results", icon: Award },
  { label: "Fee Invoices", href: "/parent/fees", icon: CreditCard },
  { label: "Communications", href: "/parent/communications", icon: MessageSquare },
  { label: "Email Preferences", href: "/parent/preferences", icon: Mail },
];

export default function ParentLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [context, setContext] = useState<ParentContextData | null>(null);
  const [loading, setLoading] = useState(true);
  const [emailStatus, setEmailStatus] = useState<string>();

  const fetchContext = useCallback(async (studentId?: string) => {
    try {
      const storedSid =
        typeof window !== "undefined"
          ? localStorage.getItem("educore_parent_active_ward_id")
          : null;
      const targetSid = studentId || storedSid;
      const url = targetSid
        ? `/api/v1/parent/context?student_id=${encodeURIComponent(targetSid)}`
        : "/api/v1/parent/context";

      let res = await fetch(url);
      if (res.status === 403 && targetSid) {
        // The saved child can belong to another parent, or the school has removed access to that child.
        localStorage.removeItem("educore_parent_active_ward_id");
        res = await fetch("/api/v1/parent/context");
      }
      if (res.ok) {
        const data = await res.json();
        const ctx: ParentContextData = data.data || data;
        setContext(ctx);

        if (ctx.active_ward_id && typeof window !== "undefined") {
          localStorage.setItem("educore_parent_active_ward_id", ctx.active_ward_id);
        }
      } else if (res.status === 401 || res.status === 403) {
        window.location.href = "/login";
      }
    } catch (err) {
      console.error("Failed to load parent context", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchContext();
  }, [fetchContext]);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/parent/profile/email-verification", {
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (response.ok) setEmailStatus((await response.json()).status);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  const handleSelectWard = (studentId: string) => {
    if (typeof window !== "undefined") {
      localStorage.setItem("educore_parent_active_ward_id", studentId);
    }
    fetchContext(studentId);
  };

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
            <div className="w-9 h-9 bg-emerald-600 rounded-xl flex items-center justify-center text-white shadow-md shadow-emerald-500/20 shrink-0">
              <School className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <h2 className="text-sm font-bold tracking-tight text-white leading-tight truncate">
              {context?.school_profile?.name || "Parent Portal"}
            </h2>
            <p className="text-[11px] text-slate-400 font-medium truncate">
              {context?.school_profile?.school_code
                ? `${context.school_profile.school_code} • Guardian Hub`
                : "Parent & Guardian Hub"}
            </p>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="p-4 space-y-1.5 flex-1">
          <div className="px-3 py-2 text-[10px] font-semibold text-slate-400 uppercase tracking-wider">
            Guardian Scope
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
                    ? "bg-emerald-600 text-white shadow-xs shadow-emerald-500/30"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? "text-white" : "text-slate-400"}`} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Bottom Active Ward Snapshot */}
        {context?.active_ward && (
          <div className="p-4 border-t border-slate-800 text-xs">
            <div className="bg-slate-800/80 rounded-xl p-3 border border-slate-700/60">
              <div className="flex items-center gap-2 mb-1.5">
                <span className="w-2 h-2 rounded-full bg-emerald-400"></span>
                <span className="text-[11px] font-bold text-slate-200 truncate">
                  {context.active_ward.full_name}
                </span>
              </div>
              <p className="text-[10px] text-slate-400">
                {context.active_ward.class_name} • Sec {context.active_ward.section_name}
              </p>
              <div className="mt-2 pt-2 border-t border-slate-700/50 flex items-center justify-between text-[10px]">
                <span className="text-slate-400">Roll #{context.active_ward.roll_number || "—"}</span>
                <span className="text-emerald-400 font-mono">
                  {context.active_ward.admission_number}
                </span>
              </div>
            </div>
          </div>
        )}
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 pb-16 lg:pb-0">
        {/* Top Context Bar */}
        <ParentTopContextBar
          context={context}
          onSelectWard={handleSelectWard}
        />

        {/* Child Pages Content */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 overflow-y-auto">
          {(emailStatus === "UNVERIFIED" || emailStatus === "INVALID_OR_MISSING") && (
            <aside className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
              {emailStatus === "UNVERIFIED"
                ? "Your school notification email needs verification. Open the verification email from your school or contact the school office for help."
                : "Your school notification email is missing or invalid. Contact the school office to update it."}
            </aside>
          )}
          {loading ? (
            <div className="flex items-center justify-center py-24 text-slate-400 gap-2">
              <Loader2 className="w-5 h-5 animate-spin" />
              <span className="text-sm font-medium">Resolving multi-ward context...</span>
            </div>
          ) : (
            // Pages read the chosen child when they open, so open the page again after a switch.
            <React.Fragment key={context?.active_ward_id}>{children}</React.Fragment>
          )}
        </main>
      </div>

      {/* Mobile Bottom Navigation */}
      <div className="lg:hidden fixed bottom-0 inset-x-0 bg-slate-900 border-t border-slate-800 flex items-center justify-around py-2 z-40">
        {NAV_ITEMS.slice(0, 5).map((item) => {
          const Icon = item.icon;
          const isActive = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center gap-1 p-2 rounded-lg text-[10px] font-medium transition ${
                isActive ? "text-emerald-400" : "text-slate-400 hover:text-white"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </div>

      {/* Unclosable First Login Password Modal */}
      <ParentFirstLoginPasswordModal
        isOpen={Boolean(context?.guardian?.must_change_password)}
        isForced={true}
        onSuccess={() => fetchContext()}
      />
    </div>
  );
}
