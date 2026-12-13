"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, KeyRound, Loader2, Mail, ShieldCheck } from "lucide-react";
import { SuperAdminApiError, superAdminFetch, type SuperAdminLoginResponse } from "@/lib/superAdminApi";
import { LoginChallenge } from "@/components/LoginChallenge";

export default function SuperAdminLoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [challenge, setChallenge] = useState(0);
  const [token, setToken] = useState("");

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setIsLoading(true);
    let checkingSession = false;

    try {
      const signal = AbortSignal.timeout(20000);
      const data = await superAdminFetch<SuperAdminLoginResponse>("/auth/login", {
        method: "POST",
        signal,
        body: JSON.stringify({
          email: email.trim().toLowerCase(),
          password,
          turnstile_token: token || undefined,
        }),
      });

      checkingSession = true;
      await superAdminFetch("/auth/me", { cache: "no-store", signal });
      if (typeof window !== "undefined") {
        // Enforce HttpOnly cookie-only authentication; do not persist JWT in localStorage
        localStorage.removeItem("sa_access_token");
        localStorage.setItem("user_role", "super_admin");
        localStorage.setItem("user_name", data.user.name || "Platform Owner");
        localStorage.setItem("user_email", data.user.email);
      }

      router.push("/super-admin");
      router.refresh();
    } catch (err: unknown) {
      const needsChallenge = err instanceof SuperAdminApiError && err.status === 403 && err.message === "CAPTCHA_REQUIRED";
      if (needsChallenge || token) {
        setToken("");
        setChallenge((attempt) => attempt + 1);
      }
      if (needsChallenge) setError("Complete security verification, then sign in again.");
      else if (checkingSession && err instanceof SuperAdminApiError && err.status === 401) {
        setError("Sign-in was accepted, but your session could not be verified. Check that cookies are enabled for this site.");
      } else if (err instanceof Error && err.name === "TimeoutError") {
        setError("The sign-in service took too long to respond. Please try again.");
      } else setError(err instanceof Error ? err.message : "Invalid platform owner credentials.");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4 py-12 relative overflow-hidden">
      {/* Subtle geometric radial background */}
      <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,rgba(99,102,241,0.18),transparent_45%),radial-gradient(circle_at_bottom_left,rgba(16,185,129,0.10),transparent_45%)] pointer-events-none" />

      <div className="relative w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-2xl p-8 text-slate-900">
        <div className="flex flex-col items-center text-center mb-8">
          <div className="p-3.5 rounded-2xl bg-indigo-500/15 border border-indigo-400/30 text-indigo-700 mb-4">
            <ShieldCheck className="w-8 h-8" />
          </div>
          <span className="text-[11px] font-bold uppercase tracking-[0.2em] text-indigo-700 mb-1">
            WebKoder School ERP Software Control Plane
          </span>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Platform Owner Sign In</h1>
          <p className="text-xs text-slate-600 mt-1.5">
            WebKoder multi-tenant governance console (webkoder.in)
          </p>
        </div>

        {error && (
          <div className="mb-6 p-3.5 rounded-xl bg-rose-50/70 border border-rose-500/40 flex items-start gap-2.5 text-rose-700 text-xs leading-relaxed">
            <AlertCircle className="w-4 h-4 text-rose-700 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1.5">
              Platform Owner Email
            </label>
            <div className="relative">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-500">
                <Mail className="w-4 h-4" />
              </div>
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="owner@example.com"
                className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-900 placeholder-slate-500 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1.5">
              Password
            </label>
            <div className="relative">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-500">
                <KeyRound className="w-4 h-4" />
              </div>
              <input
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter platform owner password"
                className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-900 placeholder-slate-500 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 outline-none"
              />
            </div>
          </div>

          {challenge > 0 && <LoginChallenge key={challenge} onToken={setToken} />}
          <button
            type="submit"
            disabled={isLoading || (challenge > 0 && !token && Boolean(process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim()))}
            className="w-full mt-2 py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:bg-indigo-700/60 text-white text-sm font-semibold flex items-center justify-center gap-2 transition-colors shadow-lg shadow-indigo-950/50 cursor-pointer"
          >
            {isLoading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Verifying Super-Admin Scope...</span>
              </>
            ) : (
              <span>Authenticate Control Plane</span>
            )}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t border-slate-200/80 text-center">
          <a
            href="/login"
            className="text-xs text-slate-600 hover:text-indigo-700 transition-colors"
          >
            School Staff / Student / Parent Login →
          </a>
        </div>
      </div>
    </div>
  );
}
