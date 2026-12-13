"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  GraduationCap,
  BookOpen,
  DollarSign,
  UserCheck,
  LogOut,
  School,
  Menu,
  X,
  ShieldCheck,
  ChevronRight,
  KeyRound,
  Lock,
  ShieldAlert,
  CheckCircle2,
  Loader2,
  MessagesSquare,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  schoolAdminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", href: "/", icon: LayoutDashboard },
  { label: "Academics", href: "/academics", icon: BookOpen },
  { label: "Teachers & Handover", href: "/teachers", icon: UserCheck },
  { label: "Students", href: "/students", icon: GraduationCap },
  { label: "Email Verification", href: "/email-verification", icon: ShieldCheck },
  { label: "Communications", href: "/communications", icon: MessagesSquare, schoolAdminOnly: true },
  { label: "Fees Config", href: "/fees", icon: DollarSign },
];

function getLoginRedirectPath(): string {
  if (typeof window === "undefined") return "/login";
  const school = new URLSearchParams(window.location.search).get("school")?.trim();
  return school ? `/login?school=${encodeURIComponent(school)}` : "/login";
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(false);
  const [isSchoolAdmin, setIsSchoolAdmin] = useState(false);
  const [isLoadingAuth, setIsLoadingAuth] = useState<boolean>(true);
  const [academicContext, setAcademicContext] = useState<{
    name?: string;
    code?: string;
    term?: string;
  } | null>(null);
  const [schoolProfile, setSchoolProfile] = useState<SchoolProfile | null>(null);
  const [adminName, setAdminName] = useState<string>("Administrator");
  const [mustChangePassword, setMustChangePassword] = useState<boolean>(false);
  const [showPasswordModal, setShowPasswordModal] = useState<boolean>(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);

  useEffect(() => {
    const role = typeof window !== "undefined" ? localStorage.getItem("user_role") : null;
    if (!role || (role !== "admin" && role !== "super_admin")) {
      router.replace(getLoginRedirectPath());
      return;
    }

    if (typeof window !== "undefined") {
      const storedFlag = localStorage.getItem("must_change_password") === "true";
      if (storedFlag) {
        setMustChangePassword(true);
        setShowPasswordModal(true);
      }
      const storedName = localStorage.getItem("user_name");
      if (storedName) setAdminName(storedName);
    }

    fetch("/api/v1/admin/auth/me")
      .then(async (res) => {
        if (!res.ok) {
          if (typeof window !== "undefined") {
            localStorage.removeItem("user_role");
            localStorage.removeItem("user_name");
            localStorage.removeItem("must_change_password");
          }
          setIsAuthenticated(false);
          router.replace(getLoginRedirectPath());
          return;
        }
        const me = await res.json().catch(() => null);
        const serverRole = me?.user?.role;
        if (!serverRole || (serverRole !== "admin" && serverRole !== "super_admin")) {
          if (typeof window !== "undefined") {
            localStorage.removeItem("user_role");
            localStorage.removeItem("user_name");
            localStorage.removeItem("must_change_password");
          }
          setIsAuthenticated(false);
          router.replace(getLoginRedirectPath());
          return;
        }
        if (me?.user) {
          if (me.user.name) setAdminName(me.user.name);
          const mustChange = Boolean(me.user.must_change_password);
          setMustChangePassword(mustChange);
          if (typeof window !== "undefined") {
            localStorage.setItem("must_change_password", String(mustChange));
            localStorage.setItem("user_role", serverRole);
          }
          if (mustChange) {
            setShowPasswordModal(true);
          }
        }
        setIsSchoolAdmin(serverRole === "admin");
        setIsAuthenticated(true);
      })
      .catch(() => {
        if (typeof window !== "undefined") {
          localStorage.removeItem("user_role");
          localStorage.removeItem("user_name");
          localStorage.removeItem("must_change_password");
        }
        setIsAuthenticated(false);
        router.replace(getLoginRedirectPath());
      })
      .finally(() => {
        setIsLoadingAuth(false);
      });
  }, [router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    fetch("/api/v1/academic-context/current")
      .then((res) => (res.ok ? res.json() : null))
      .then((res) => {
        if (res?.data?.academic_year) {
          setAcademicContext({
            name: res.data.academic_year.name,
            code: res.data.academic_year.code,
            term: res.data.active_term?.name,
          });
        } else {
          setAcademicContext(null);
        }
      })
      .catch(() => {});

    fetch("/api/v1/admin/dashboard/stats")
      .then((res) => (res.ok ? res.json() : null))
      .then((res) => {
        if (res?.school_profile) {
          setSchoolProfile(res.school_profile);
        }
      })
      .catch(() => {});
  }, [pathname, isAuthenticated]);

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordError(null);
    setPasswordSuccess(null);

    if (newPassword !== confirmPassword) {
      setPasswordError("New passwords do not match.");
      return;
    }
    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters.");
      return;
    }

    setIsChangingPassword(true);
    try {
      const res = await fetch("/api/v1/admin/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(data?.detail || "Failed to update password.");
      }

      setPasswordSuccess("Permanent admin password updated successfully.");
      setMustChangePassword(false);
      if (typeof window !== "undefined") {
        localStorage.setItem("must_change_password", "false");
      }
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setTimeout(() => {
        setShowPasswordModal(false);
        setPasswordSuccess(null);
      }, 1000);
    } catch (err: unknown) {
      setPasswordError(err instanceof Error ? err.message : "Error updating admin password.");
    } finally {
      setIsChangingPassword(false);
    }
  };

  const handleLogout = async () => {
    setIsLoggingOut(true);
    try {
      await fetch("/api/v1/admin/auth/logout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
    } catch {
      // Proceed on logout
    } finally {
      if (typeof window !== "undefined") {
        localStorage.removeItem("user_role");
        localStorage.removeItem("user_name");
        localStorage.removeItem("must_change_password");
      }
      router.push("/login");
    }
  };

  if (isLoadingAuth || !isAuthenticated) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-500">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin" />
          <p className="text-xs font-medium tracking-wide">Verifying authentication...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50/70 flex flex-col md:flex-row text-slate-800">
      {/* Mobile Header */}
      <div className="md:hidden flex items-center justify-between p-4 bg-white border-b border-slate-200 shadow-xs">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="p-2 bg-indigo-50 border border-indigo-100 rounded-lg text-indigo-600 shrink-0">
            <School className="w-5 h-5" />
          </div>
          <span className="font-semibold text-slate-900 text-sm tracking-tight truncate">
            {schoolProfile?.name || "Admin Portal"}
          </span>
        </div>
        <button
          onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
          className="p-2 text-slate-600 hover:text-slate-900 hover:bg-slate-100 rounded-lg transition-colors"
          aria-label="Toggle Navigation"
        >
          {isMobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </button>
      </div>

      {/* Light Sidebar Navigation */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-white border-r border-slate-200/80 flex flex-col transition-transform duration-200 ease-in-out md:static md:translate-x-0 ${
          isMobileMenuOpen ? "translate-x-0 shadow-xl" : "-translate-x-full"
        }`}
      >
        {/* Brand */}
        <div className="p-5 border-b border-slate-100 flex items-center gap-3">
          {schoolProfile?.logo_url ? (
            <img
              src={schoolProfile.logo_url}
              alt={schoolProfile.name}
              className="w-10 h-10 rounded-xl object-contain border border-slate-200 bg-white p-1 shrink-0"
            />
          ) : (
            <div className="p-2.5 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600 shadow-xs shrink-0">
              <School className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <h1 className="font-bold text-sm text-slate-900 tracking-tight truncate">
              {schoolProfile?.name || "WebKoder School ERP Software"}
            </h1>
            <p className="text-xs text-slate-400 font-medium truncate">
              {schoolProfile?.school_code
                ? `${schoolProfile.school_code}${schoolProfile.affiliation_number ? ` • Aff: ${schoolProfile.affiliation_number}` : ""}`
                : "Tenant Admin"}
            </p>
          </div>
        </div>

        {/* Links */}
        <nav className="flex-1 p-4 space-y-1 overflow-y-auto">
          {NAV_ITEMS.filter((item) => !item.schoolAdminOnly || isSchoolAdmin).map((item) => {
            const Icon = item.icon;
            const isActive =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);

            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setIsMobileMenuOpen(false)}
                className={`flex items-center justify-between px-3.5 py-2.5 rounded-lg text-sm font-medium transition-all ${
                  isActive
                    ? "bg-indigo-50 text-indigo-700 shadow-xs font-semibold"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                <div className="flex items-center gap-3">
                  <Icon
                    className={`w-4 h-4 transition-colors ${
                      isActive ? "text-indigo-600" : "text-slate-400"
                    }`}
                  />
                  <span>{item.label}</span>
                </div>
                {isActive && <ChevronRight className="w-4 h-4 text-indigo-400" />}
              </Link>
            );
          })}
        </nav>

        {/* User Session Footer */}
        <div className="p-4 border-t border-slate-100 space-y-1">
          <button
            onClick={() => setShowPasswordModal(true)}
            className="w-full flex items-center gap-3 px-3.5 py-2 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors cursor-pointer"
          >
            <KeyRound className="w-4 h-4 text-slate-400" />
            <span>Change Password</span>
          </button>
          <button
            onClick={handleLogout}
            disabled={isLoggingOut}
            className="w-full flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium text-slate-600 hover:bg-rose-50 hover:text-rose-600 transition-colors disabled:opacity-50 cursor-pointer"
          >
            <LogOut className="w-4 h-4 shrink-0 text-slate-400 hover:text-rose-500" />
            <span>{isLoggingOut ? "Signing out..." : "Sign Out"}</span>
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Navbar */}
        <header className="hidden md:flex items-center justify-between h-16 px-8 bg-white border-b border-slate-200/80">
          <div className="flex items-center gap-3">
            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-50 text-emerald-700 border border-emerald-100">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 mr-1.5 animate-pulse" />
              Tenant Active
            </span>
            {academicContext ? (
              <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100 shadow-2xs">
                <span className="w-1.5 h-1.5 rounded-full bg-indigo-500 mr-1.5" />
                Session: {academicContext.name} {academicContext.term ? `• ${academicContext.term}` : ""}
              </span>
            ) : (
              <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-100">
                No Active Session
              </span>
            )}
            <span className="text-xs text-slate-400 font-medium">Postgres RLS Enforced</span>
          </div>

          <div className="flex items-center gap-3.5">
            {mustChangePassword && (
              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200 animate-pulse">
                Password Change Required
              </span>
            )}
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-indigo-600" />
              <span className="text-sm font-semibold text-slate-700">{adminName}</span>
            </div>
            <div className="h-8 w-8 rounded-full bg-slate-100 text-indigo-600 flex items-center justify-center font-bold text-xs border border-slate-200">
              AD
            </div>
          </div>
        </header>

        {/* Viewport Content */}
        <main className="flex-1 p-6 md:p-8 overflow-y-auto">{children}</main>
      </div>

      {/* First-Login Mandatory Admin Password Change Modal */}
      {showPasswordModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4">
          <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-slate-200 p-6 relative">
            {!mustChangePassword && (
              <button
                onClick={() => setShowPasswordModal(false)}
                className="absolute top-4 right-4 text-slate-400 hover:text-slate-600 p-1 cursor-pointer"
                aria-label="Close"
              >
                <X className="w-5 h-5" />
              </button>
            )}

            <div className="flex items-center gap-3 mb-4">
              <div className="p-2.5 bg-indigo-50 border border-indigo-100 rounded-xl text-indigo-600">
                <Lock className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-semibold text-slate-900">
                  {mustChangePassword ? "Set Your Permanent Admin Password" : "Change Admin Password"}
                </h3>
                <p className="text-xs text-slate-500">
                  {mustChangePassword
                    ? "First-login security lock: Replace your one-time temporary password to continue."
                    : "Enter your current password and choose a strong new password."}
                </p>
              </div>
            </div>

            {passwordError && (
              <div className="mb-4 p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 shrink-0 text-rose-600" />
                <span>{passwordError}</span>
              </div>
            )}

            {passwordSuccess && (
              <div className="mb-4 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-700 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
                <span>{passwordSuccess}</span>
              </div>
            )}

            <form onSubmit={handlePasswordSubmit} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Current / Temporary Password
                </label>
                <input
                  type="password"
                  required
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  New Permanent Password
                </label>
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Confirm New Password
                </label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter new password"
                  className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500"
                />
              </div>

              <div className="pt-2 flex justify-end gap-2">
                {!mustChangePassword && (
                  <button
                    type="button"
                    onClick={() => setShowPasswordModal(false)}
                    className="px-4 py-2 border border-slate-200 text-slate-700 rounded-lg text-sm hover:bg-slate-50 font-medium cursor-pointer"
                  >
                    Cancel
                  </button>
                )}
                <button
                  type="submit"
                  disabled={isChangingPassword}
                  className="px-5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-semibold flex items-center gap-2 disabled:opacity-50 shadow-xs cursor-pointer"
                >
                  {isChangingPassword && <Loader2 className="w-4 h-4 animate-spin" />}
                  <span>{isChangingPassword ? "Saving..." : "Set Permanent Password"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
