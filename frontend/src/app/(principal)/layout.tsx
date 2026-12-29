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
  FileText,
  Menu,
  MessagesSquare,
  X,
  ChevronRight,
  KeyRound,
  ShieldAlert,
  Loader2,
  CheckCircle2,
  Lock,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
}

const PRINCIPAL_NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/principal", icon: LayoutDashboard },
  { label: "Directory", href: "/principal/directory", icon: Users },
  { label: "Allocations", href: "/principal/allocations", icon: UserCheck },
  { label: "Subjects", href: "/principal/subjects", icon: BookOpen },
  { label: "Timetable", href: "/principal/timetable", icon: Calendar },
  { label: "Leaves", href: "/principal/leaves", icon: FileText },
  { label: "Performance", href: "/principal/performance", icon: BarChart3 },
  { label: "Attendance", href: "/principal/attendance", icon: Clock },
  { label: "Communication", href: "/principal/communications", icon: MessagesSquare },
];

export default function PrincipalLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(false);
  const [isLoadingAuth, setIsLoadingAuth] = useState<boolean>(true);
  const [userName, setUserName] = useState("Principal");
  const [schoolProfile, setSchoolProfile] = useState<SchoolProfile | null>(null);
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [showPasswordModal, setShowPasswordModal] = useState(false);

  // Password change state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);

  useEffect(() => {
    const role = typeof window !== "undefined" ? localStorage.getItem("user_role") : null;
    if (!role || (role !== "principal" && role !== "admin" && role !== "super_admin")) {
      router.replace("/login");
      return;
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
          router.replace("/login");
          return;
        }
        const me = await res.json().catch(() => null);
        const serverRole = me?.user?.role;
        if (!serverRole || (serverRole !== "principal" && serverRole !== "admin" && serverRole !== "super_admin")) {
          if (typeof window !== "undefined") {
            localStorage.removeItem("user_role");
            localStorage.removeItem("user_name");
            localStorage.removeItem("must_change_password");
          }
          setIsAuthenticated(false);
          router.replace("/login");
          return;
        }
        if (me?.user?.name) {
          setUserName(me.user.name);
          if (typeof window !== "undefined") {
            localStorage.setItem("user_name", me.user.name);
          }
        }
        const mustChange = Boolean(me?.user?.must_change_password);
        setMustChangePassword(mustChange);
        if (typeof window !== "undefined") {
          localStorage.setItem("must_change_password", String(mustChange));
          localStorage.setItem("user_role", serverRole);
        }
        if (mustChange) {
          setShowPasswordModal(true);
        }
        setIsAuthenticated(true);
      })
      .catch(() => {
        if (typeof window !== "undefined") {
          localStorage.removeItem("user_role");
          localStorage.removeItem("user_name");
          localStorage.removeItem("must_change_password");
        }
        setIsAuthenticated(false);
        router.replace("/login");
      })
      .finally(() => {
        setIsLoadingAuth(false);
      });

    if (typeof window !== "undefined") {
      const storedName = localStorage.getItem("user_name");
      if (storedName) setUserName(storedName);

      const flag = localStorage.getItem("must_change_password") === "true";
      setMustChangePassword(flag);
      if (flag) {
        setShowPasswordModal(true);
      }
    }
  }, [router]);

  useEffect(() => {
    if (!isAuthenticated) return;
    fetch("/api/v1/principal/dashboard/stats")
      .then((res) => (res.ok ? res.json() : null))
      .then((res) => {
        if (res?.school_profile) {
          setSchoolProfile(res.school_profile);
        }
      })
      .catch(() => {});
  }, [isAuthenticated]);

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
      const res = await fetch("/api/v1/principal/auth/change-password", {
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

      setPasswordSuccess("Password updated successfully.");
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
      }, 1200);
    } catch (err: unknown) {
      setPasswordError(err instanceof Error ? err.message : "Error changing password.");
    } finally {
      setIsChangingPassword(false);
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
            <GraduationCap className="w-5 h-5" />
          </div>
          <span className="font-semibold text-slate-900 text-sm tracking-tight truncate">
            {schoolProfile?.name || "Principal Portal"}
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

      {/* Sidebar Navigation */}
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
              <GraduationCap className="w-5 h-5" />
            </div>
          )}
          <div className="min-w-0">
            <h1 className="font-bold text-sm text-slate-900 tracking-tight truncate">
              {schoolProfile?.name || "Principal Command"}
            </h1>
            <p className="text-xs text-slate-400 font-medium truncate">
              {schoolProfile?.school_code
                ? `${schoolProfile.school_code} • Principal Portal`
                : "Academic Command"}
            </p>
          </div>
        </div>

        {/* Links */}
        <nav className="flex-1 p-4 space-y-1 overflow-y-auto">
          {PRINCIPAL_NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive =
              item.href === "/principal"
                ? pathname === "/principal"
                : pathname.startsWith(item.href);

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

        {/* Security / Password Action & User Session */}
        <div className="p-4 border-t border-slate-100 space-y-1">
          <button
            onClick={() => setShowPasswordModal(true)}
            className="w-full flex items-center gap-3 px-3.5 py-2 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors"
          >
            <KeyRound className="w-4 h-4 text-slate-400" />
            <span>Change Password</span>
          </button>
          <button
            onClick={handleLogout}
            disabled={isLoggingOut}
            className="w-full flex items-center gap-3 px-3.5 py-2 rounded-lg text-xs font-medium text-slate-600 hover:bg-rose-50 hover:text-rose-600 transition-colors disabled:opacity-50"
          >
            <LogOut className="w-4 h-4 text-slate-400 hover:text-rose-500" />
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
              Principal Session Active
            </span>
            <span className="inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-100 shadow-2xs">
              <span className="w-1.5 h-1.5 rounded-full bg-indigo-500 mr-1.5" />
              Academic Year: 2026-2027
            </span>
            {mustChangePassword && (
              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-50 text-amber-700 border border-amber-200 animate-pulse">
                Password Change Required
              </span>
            )}
          </div>

          <div className="flex items-center gap-4">
            <button
              onClick={() => setShowPasswordModal(true)}
              className="flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-indigo-600 bg-slate-50 hover:bg-indigo-50/50 border border-slate-200 px-3 py-1.5 rounded-lg transition-colors"
            >
              <KeyRound className="w-3.5 h-3.5" />
              <span>Password</span>
            </button>
            <div className="flex items-center gap-2">
              <div className="h-8 w-8 rounded-full bg-indigo-100 text-indigo-700 flex items-center justify-center font-bold text-xs border border-indigo-200">
                PR
              </div>
              <div className="text-left">
                <div className="text-xs font-semibold text-slate-800 leading-tight">{userName}</div>
                <div className="text-[10px] text-slate-400 font-medium">Head of Institution</div>
              </div>
            </div>
          </div>
        </header>

        {/* Viewport Content */}
        <main className="flex-1 p-6 md:p-8 overflow-y-auto">{children}</main>
      </div>

      {/* Security Password Change Modal */}
      {showPasswordModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
          <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-slate-200 p-6 relative">
            {!mustChangePassword && (
              <button
                onClick={() => setShowPasswordModal(false)}
                className="absolute top-4 right-4 text-slate-400 hover:text-slate-600 p-1"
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
                  {mustChangePassword ? "Update Temporary Password" : "Change Password"}
                </h3>
                <p className="text-xs text-slate-500">
                  {mustChangePassword
                    ? "First-login lock: Update your temporary credentials to continue."
                    : "Enter your current password and choose a secure new password."}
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
                  New Password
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
                    className="px-4 py-2 border border-slate-200 text-slate-700 rounded-lg text-sm hover:bg-slate-50 font-medium"
                  >
                    Cancel
                  </button>
                )}
                <button
                  type="submit"
                  disabled={isChangingPassword}
                  className="px-5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-semibold flex items-center gap-2 disabled:opacity-50 shadow-xs"
                >
                  {isChangingPassword && <Loader2 className="w-4 h-4 animate-spin" />}
                  <span>{isChangingPassword ? "Saving..." : "Update Password"}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
