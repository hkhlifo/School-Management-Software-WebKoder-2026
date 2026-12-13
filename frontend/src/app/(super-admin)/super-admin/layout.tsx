"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Loader2, LogOut, Plus, ShieldCheck } from "lucide-react";
import { superAdminFetch, type SuperAdminUser } from "@/lib/superAdminApi";

export default function SuperAdminLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const isLoginRoute = usePathname() === "/super-admin/login";
  const [owner, setOwner] = useState<SuperAdminUser | null>(null);
  const [isLoggingOut, setIsLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  useEffect(() => {
    if (isLoginRoute) {
      setOwner(null);
      setIsLoggingOut(false);
      setLogoutError(null);
      return;
    }

    const controller = new AbortController();
    superAdminFetch<SuperAdminUser>("/auth/me", { signal: controller.signal })
      .then(setOwner)
      .catch(() => {
        if (controller.signal.aborted) return;
        localStorage.removeItem("sa_access_token");
        localStorage.removeItem("user_role");
        router.replace("/super-admin/login");
      });

    return () => controller.abort();
  }, [isLoginRoute, router]);

  const handleLogout = async () => {
    setIsLoggingOut(true);
    setLogoutError(null);
    try {
      await superAdminFetch("/auth/logout", {
        method: "POST",
        signal: AbortSignal.timeout(20000),
      });
      for (const key of ["sa_access_token", "user_role", "user_name", "user_email"]) {
        localStorage.removeItem(key);
      }
      setOwner(null);
      router.replace("/super-admin/login");
    } catch {
      setLogoutError("Sign-out could not be confirmed. Please try again.");
    } finally {
      setIsLoggingOut(false);
    }
  };

  if (isLoginRoute) return <>{children}</>;

  if (!owner) {
    return (
      <div className="flex min-h-screen items-center justify-center gap-3 bg-slate-50 text-sm text-slate-700">
        <Loader2 aria-hidden="true" className="size-5 animate-spin text-indigo-700" />
        Verifying Super Admin session…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#f4f6f8] text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <Link href="/super-admin" className="flex min-w-0 items-center gap-3">
            <span className="rounded-xl border border-indigo-400/30 bg-indigo-500/15 p-2 text-indigo-700">
              <ShieldCheck className="size-6" />
            </span>
            <div className="min-w-0">
              <h1 className="text-base font-bold leading-tight">WebKoder School ERP Software</h1>
              <p className="truncate text-xs text-slate-600">{owner.email} • webkoder.in</p>
            </div>
          </Link>
          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/super-admin?action=onboard"
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-indigo-500"
            >
              <Plus className="size-4" /> Onboard New School
            </Link>
            <button
              type="button"
              onClick={() => void handleLogout()}
              disabled={isLoggingOut}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-60"
            >
              <LogOut className="size-4" /> {isLoggingOut ? "Signing out…" : "Sign Out"}
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6">
        {logoutError && <p role="alert" className="mb-4 text-sm text-rose-700">{logoutError}</p>}
        {children}
      </main>
    </div>
  );
}
