"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  Users,
  UserCheck,
  Calendar,
  BarChart3,
  Clock,
  LogOut,
  GraduationCap,
  BookOpen,
  Menu,
  X,
  KeyRound,
  ShieldAlert,
  Loader2,
  CheckCircle2,
  Lock,
  Award,
  Sparkles,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface TeacherContext {
  user_id: string;
  teacher_id: string;
  full_name: string;
  email: string;
  employee_code: string;
  designation: string;
  department: string;
  specialization: string | null;
  must_change_password: boolean;
  academic_session: string;
  school_profile?: SchoolProfile | null;
  is_class_teacher: boolean;
  class_teacher_section: {
    section_id: string;
    section_name: string;
    class_id: string;
    class_name: string;
    student_count: number;
  } | null;
  subject_assignments: Array<{
    assignment_id: string;
    section_id: string;
    section_name: string;
    class_id: string;
    class_name: string;
    subject_id: string;
    subject_name: string;
    subject_code: string;
  }>;
  weekly_workload: number;
}

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
}

const TEACHER_NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/teacher", icon: LayoutDashboard },
  { label: "My Roster", href: "/teacher/students", icon: Users },
  { label: "Attendance", href: "/teacher/attendance", icon: UserCheck },
  { label: "Assessments & Marks", href: "/teacher/marks", icon: BarChart3 },
  { label: "Assignments & Syllabus", href: "/teacher/assignments", icon: BookOpen },
  { label: "My Schedule", href: "/teacher/timetable", icon: Calendar },
];

export default function TeacherLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();

  const [context, setContext] = useState<TeacherContext | null>(null);
  const [isLoadingAuth, setIsLoadingAuth] = useState(true);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  // Password Modal State
  const [showPasswordModal, setShowPasswordModal] = useState(false);
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);

  useEffect(() => {
    fetchContext();
  }, []);

  async function fetchContext() {
    setIsLoadingAuth(true);
    try {
      const res = await fetch("/api/v1/teacher/context");
      if (!res.ok) {
        if (res.status === 401 || res.status === 403) {
          router.replace("/login");
          return;
        }
        throw new Error("Failed to load teacher context.");
      }
      const json = await res.json();
      const ctx: TeacherContext = json.data || json;
      setContext(ctx);
      setIsAuthenticated(true);

      if (ctx.must_change_password) {
        setMustChangePassword(true);
        setShowPasswordModal(true);
      }
    } catch {
      router.replace("/login");
    } finally {
      setIsLoadingAuth(false);
    }
  }

  const handleLogout = async () => {
    setIsLoggingOut(true);
    setLogoutError(null);
    try {
      const response = await fetch("/api/v1/auth/logout", {
        method: "POST",
      });
      if (!response.ok) throw new Error("Sign-out failed.");
    } catch {
      setLogoutError("Could not sign out. Please try again.");
      setIsLoggingOut(false);
      return;
    }
    localStorage.clear();
    router.replace("/login");
  };

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordError(null);
    setPasswordSuccess(null);

    if (newPassword !== confirmPassword) {
      setPasswordError("New passwords do not match.");
      return;
    }
    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters long.");
      return;
    }

    setIsChangingPassword(true);
    try {
      const res = await fetch("/api/v1/teacher/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
          user_id: context?.user_id,
        }),
      });

      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to update password.");
      }

      setPasswordSuccess("Password updated successfully.");
      setMustChangePassword(false);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");

      // Update in-memory context
      if (context) {
        setContext({ ...context, must_change_password: false });
      }

      setTimeout(() => {
        setShowPasswordModal(false);
        setPasswordSuccess(null);
      }, 1200);
    } catch (err: unknown) {
      setPasswordError(err instanceof Error ? err.message : "Error changing password.");
    } finally {
      setIsChangingPassword(false);
    }
  };

  if (isLoadingAuth || !isAuthenticated || !context) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-500">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin" />
          <p className="text-xs font-medium tracking-wide">Resolving Teacher Scope & Permissions...</p>
        </div>
      </div>
    );
  }

  // Count unique sections assigned as subject teacher
  const uniqueSubjectSections = new Set(context.subject_assignments.map((sa) => sa.section_id)).size;

  return (
    <div className="min-h-screen bg-slate-50/70 flex flex-col md:flex-row text-slate-800">
      {/* Mobile Top Header */}
      <div className="md:hidden flex items-center justify-between p-4 bg-white border-b border-slate-200 shadow-xs">
        <div className="flex items-center gap-2.5">
          <div className="p-2 bg-indigo-50 border border-indigo-100 rounded-lg text-indigo-600">
            <GraduationCap className="w-5 h-5" />
          </div>
          <div>
            <span className="font-semibold text-slate-900 text-sm tracking-tight block">Teacher Portal</span>
            <span className="text-[10px] text-slate-500 font-medium">Session: {context.academic_session}</span>
          </div>
        </div>
        <button
          onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
          className="p-2 text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-lg transition-colors"
          aria-label="Toggle Navigation"
        >
          {isMobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </button>
      </div>

      {/* Authoritative Desktop Sidebar */}
      <aside
        className={`fixed md:sticky top-0 left-0 z-40 h-screen w-72 bg-white border-r border-slate-200 flex flex-col transition-transform duration-200 ease-in-out md:translate-x-0 ${
          isMobileMenuOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Brand & Faculty Scope Header */}
        <div className="p-5 border-b border-slate-100">
          <div className="flex items-center gap-3">
            {context.school_profile?.logo_url ? (
              <img
                src={context.school_profile.logo_url}
                alt={context.school_profile.name}
                className="w-10 h-10 rounded-xl object-contain border border-slate-200 bg-white p-1 shrink-0"
              />
            ) : (
              <div className="p-2.5 bg-indigo-600 text-white rounded-xl shadow-xs shrink-0">
                <GraduationCap className="w-5 h-5" />
              </div>
            )}
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="font-bold text-slate-900 text-sm tracking-tight truncate">
                  {context.school_profile?.name || "Faculty Portal"}
                </span>
                <span className="text-[10px] uppercase font-bold tracking-wider px-1.5 py-0.5 rounded-sm bg-indigo-50 text-indigo-700 border border-indigo-100 shrink-0">
                  Teacher
                </span>
              </div>
              <p className="text-xs text-slate-500 font-medium truncate">
                {context.school_profile?.school_code
                  ? `${context.school_profile.school_code} • Academic Workspace`
                  : "Academic Workspace"}
              </p>
            </div>
          </div>

          {/* Teacher Profile Identity & Department Badge */}
          <div className="mt-4 p-3 bg-slate-50/80 rounded-xl border border-slate-200/80">
            <div className="flex items-center justify-between gap-2">
              <p className="font-semibold text-slate-900 text-xs truncate">{context.full_name}</p>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded-sm bg-slate-200/60 text-slate-700">
                {context.employee_code}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 mt-2">
              <span className="text-[10px] font-medium px-2 py-0.5 bg-indigo-50 text-indigo-700 rounded-md border border-indigo-100/70">
                {context.department}
              </span>
              {context.specialization && (
                <span className="text-[10px] font-medium px-2 py-0.5 bg-emerald-50 text-emerald-700 rounded-md border border-emerald-100/70">
                  {context.specialization}
                </span>
              )}
            </div>
          </div>

          {/* Dynamic Role Scope Badges */}
          <div className="mt-3 space-y-1.5">
            {context.is_class_teacher && context.class_teacher_section ? (
              <div className="flex items-center gap-2 p-2 bg-purple-50/80 border border-purple-200/80 rounded-lg text-purple-900 text-xs">
                <Award className="w-4 h-4 text-purple-600 shrink-0" />
                <div className="truncate">
                  <span className="font-bold block text-[11px] leading-tight">Class Teacher</span>
                  <span className="text-[10px] text-purple-700">
                    {context.class_teacher_section.class_name} - {context.class_teacher_section.section_name} ({context.class_teacher_section.student_count} Students)
                  </span>
                </div>
              </div>
            ) : (
              <div className="p-2 bg-slate-50 border border-slate-200/60 rounded-lg text-slate-600 text-[11px]">
                <span className="font-medium text-slate-500">Homeroom: </span>
                <span>No class allocated</span>
              </div>
            )}

            <div className="flex items-center gap-2 p-2 bg-blue-50/80 border border-blue-200/80 rounded-lg text-blue-900 text-xs">
              <BookOpen className="w-4 h-4 text-blue-600 shrink-0" />
              <div className="truncate">
                <span className="font-bold block text-[11px] leading-tight">Subject Faculty</span>
                <span className="text-[10px] text-blue-700">
                  {uniqueSubjectSections} {uniqueSubjectSections === 1 ? "Section" : "Sections"} Assigned
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {TEACHER_NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setIsMobileMenuOpen(false)}
                className={`flex items-center gap-3 px-3.5 py-2.5 rounded-xl font-medium text-xs tracking-tight transition-all duration-150 ${
                  isActive
                    ? "bg-indigo-600 text-white shadow-xs shadow-indigo-200"
                    : "text-slate-600 hover:text-slate-900 hover:bg-slate-100"
                }`}
              >
                <Icon className={`w-4 h-4 ${isActive ? "text-white" : "text-slate-400"}`} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Footer Actions */}
        <div className="p-3 border-t border-slate-100 space-y-1">
          <button
            onClick={() => {
              setIsMobileMenuOpen(false);
              setShowPasswordModal(true);
            }}
            className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-lg transition-colors text-left"
          >
            <KeyRound className="w-4 h-4 text-slate-400" />
            <span>Change Password</span>
          </button>
          <button
            onClick={handleLogout}
            disabled={isLoggingOut}
            className="w-full flex items-center gap-2.5 px-3 py-2 text-xs font-medium text-rose-600 hover:text-rose-700 hover:bg-rose-50 rounded-lg transition-colors text-left"
          >
            <LogOut className="w-4 h-4 text-rose-500" />
            <span>{isLoggingOut ? "Signing out..." : "Sign Out"}</span>
          </button>
          {logoutError && <p role="alert" className="px-3 text-xs text-rose-700">{logoutError}</p>}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Authoritative Desktop Header */}
        <header className="hidden md:flex items-center justify-between px-8 py-4 bg-white border-b border-slate-200 shadow-2xs">
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              <span className="text-xs font-semibold text-slate-800 tracking-tight">Active Session:</span>
            </div>
            <span className="text-xs font-mono font-bold px-2 py-0.5 rounded-md bg-indigo-50 text-indigo-700 border border-indigo-100">
              {context.academic_session}
            </span>
          </div>

          <div className="flex items-center gap-3">
            {context.is_class_teacher && context.class_teacher_section && (
              <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-purple-50 border border-purple-200 text-purple-700 text-xs font-medium">
                <Award className="w-3.5 h-3.5 text-purple-600" />
                <span>
                  Homeroom: {context.class_teacher_section.class_name} - {context.class_teacher_section.section_name}
                </span>
              </div>
            )}
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-medium">
              <BookOpen className="w-3.5 h-3.5 text-blue-600" />
              <span>{context.weekly_workload} Scheduled Periods / Wk</span>
            </div>
            <div className="h-4 w-px bg-slate-200 mx-1" />
            <div className="text-right">
              <span className="block text-xs font-semibold text-slate-900 leading-tight">{context.full_name}</span>
              <span className="text-[10px] text-slate-500 font-medium">{context.designation}</span>
            </div>
          </div>
        </header>

        {/* Page Content View */}
        <main className="flex-1 p-4 md:p-8 overflow-y-auto">
          {children}
        </main>
      </div>

      {/* Mandatory / Self-Service Password Change Modal */}
      {showPasswordModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-100 animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className={`p-2.5 rounded-xl ${mustChangePassword ? "bg-amber-50 text-amber-600" : "bg-indigo-50 text-indigo-600"}`}>
                  {mustChangePassword ? <ShieldAlert className="w-6 h-6" /> : <Lock className="w-6 h-6" />}
                </div>
                <div>
                  <h3 className="font-bold text-slate-900 text-base">
                    {mustChangePassword ? "Security Notice: Reset Temporary Password" : "Change Password"}
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    {mustChangePassword
                      ? "First login detected. Set a permanent password to secure your account."
                      : "Enter current and new password below."}
                  </p>
                </div>
              </div>
              {!mustChangePassword && (
                <button
                  onClick={() => setShowPasswordModal(false)}
                  className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100 transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              )}
            </div>

            {passwordError && (
              <div className="mt-4 p-3 bg-rose-50 border border-rose-200 rounded-xl text-rose-700 text-xs font-medium flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 shrink-0" />
                <span>{passwordError}</span>
              </div>
            )}

            {passwordSuccess && (
              <div className="mt-4 p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-emerald-700 text-xs font-medium flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>{passwordSuccess}</span>
              </div>
            )}

            <form onSubmit={handlePasswordSubmit} className="mt-5 space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Current / Temporary Password
                </label>
                <input
                  type="password"
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder="Enter current password"
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium text-slate-800 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-600 transition-all"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  New Password (min. 8 characters)
                </label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Enter at least 8 characters"
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium text-slate-800 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-600 transition-all"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Confirm New Password
                </label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter new password"
                  className="w-full px-3.5 py-2.5 bg-slate-50 border border-slate-200 rounded-xl text-xs font-medium text-slate-800 focus:outline-hidden focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-600 transition-all"
                />
              </div>

              <div className="pt-2 flex items-center justify-end gap-2.5">
                {!mustChangePassword && (
                  <button
                    type="button"
                    onClick={() => setShowPasswordModal(false)}
                    className="px-4 py-2 border border-slate-200 text-slate-700 text-xs font-semibold rounded-xl hover:bg-slate-50 transition-colors"
                  >
                    Cancel
                  </button>
                )}
                <button
                  type="submit"
                  disabled={isChangingPassword}
                  className="px-5 py-2.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold rounded-xl shadow-xs transition-colors flex items-center gap-2 disabled:opacity-50"
                >
                  {isChangingPassword ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Updating...</span>
                    </>
                  ) : (
                    <span>Save New Password</span>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
