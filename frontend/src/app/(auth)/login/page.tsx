"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Script from "next/script";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeftRight,
  Building2,
  CheckCircle2,
  GraduationCap,
  Loader2,
  Lock,
  Mail,
  School,
  Search,
  ShieldCheck,
} from "lucide-react";
import type { PublicSchoolBranding } from "@/lib/schoolBranding";
import { parseApiResponse } from "@/lib/api";

const LAST_SCHOOL_CODE_KEY = "last_school_code";
const BRANDING_CACHE_PREFIX = "school_branding_cache:";
const BRANDING_CACHE_TTL_MS = 10 * 60 * 1000; // 10 minutes
const LOOKUP_DEBOUNCE_MS = 500;
const TURNSTILE_SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || "";

type TurnstileWidgetId = string;
type TurnstileApi = {
  render: (
    container: HTMLElement,
    options: {
      sitekey: string;
      action?: string;
      callback: (token: string) => void;
      "expired-callback"?: () => void;
      "error-callback"?: () => void;
    }
  ) => TurnstileWidgetId;
  reset: (widgetId: TurnstileWidgetId) => void;
  remove?: (widgetId: TurnstileWidgetId) => void;
};

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

interface BrandingCacheEntry {
  cachedAt: number;
  expiresAt: number;
  branding: PublicSchoolBranding;
}

interface InFlightLookup {
  key: string;
  controller: AbortController;
  promise: Promise<PublicSchoolBranding | null>;
}

function toPublicBrandingOnly(raw: unknown): PublicSchoolBranding | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const name = typeof obj.name === "string" ? obj.name.trim() : "";
  const schoolCode = typeof obj.school_code === "string" ? obj.school_code.trim() : "";
  if (!name || !schoolCode) return null;

  return {
    name,
    school_code: schoolCode,
    logo_url: typeof obj.logo_url === "string" ? obj.logo_url : null,
    primary_color_hex:
      typeof obj.primary_color_hex === "string" ? obj.primary_color_hex : null,
  };
}

function readBrandingCache(codeOrSlug: string): PublicSchoolBranding | null {
  if (typeof window === "undefined") return null;
  const normKey = codeOrSlug.trim().toLowerCase();
  if (!normKey) return null;

  try {
    const raw = window.sessionStorage.getItem(`${BRANDING_CACHE_PREFIX}${normKey}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as BrandingCacheEntry;
    if (!parsed || typeof parsed.expiresAt !== "number" || parsed.expiresAt <= Date.now()) {
      window.sessionStorage.removeItem(`${BRANDING_CACHE_PREFIX}${normKey}`);
      return null;
    }
    return toPublicBrandingOnly(parsed.branding);
  } catch {
    return null;
  }
}

function writeBrandingCache(requestedSlug: string, branding: PublicSchoolBranding): void {
  if (typeof window === "undefined") return;
  const safeBranding = toPublicBrandingOnly(branding);
  if (!safeBranding) return;

  const entry: BrandingCacheEntry = {
    cachedAt: Date.now(),
    expiresAt: Date.now() + BRANDING_CACHE_TTL_MS,
    branding: safeBranding,
  };
  const payload = JSON.stringify(entry);

  try {
    const slugKey = requestedSlug.trim().toLowerCase();
    const canonicalKey = safeBranding.school_code.trim().toLowerCase();
    if (slugKey) {
      window.sessionStorage.setItem(`${BRANDING_CACHE_PREFIX}${slugKey}`, payload);
    }
    if (canonicalKey && canonicalKey !== slugKey) {
      window.sessionStorage.setItem(`${BRANDING_CACHE_PREFIX}${canonicalKey}`, payload);
    }
  } catch {
    // Ignore storage quota / private mode failures
  }
}

function extractRetryAfterSeconds(res: Response, data: unknown): number {
  const body = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
  const bodyVal = Number(body.retry_after);
  if (Number.isFinite(bodyVal) && bodyVal > 0) {
    return Math.ceil(bodyVal);
  }
  const headerVal = Number(res.headers.get("Retry-After"));
  if (Number.isFinite(headerVal) && headerVal > 0) {
    return Math.ceil(headerVal);
  }
  return 60;
}

function isCaptchaRequiredPayload(resStatus: number, data: unknown): boolean {
  if (!data || typeof data !== "object") {
    return false;
  }
  const obj = data as Record<string, unknown>;
  const nestedError =
    obj.error && typeof obj.error === "object"
      ? (obj.error as Record<string, unknown>)
      : null;

  return (
    obj.error === "CAPTCHA_REQUIRED" ||
    nestedError?.code === "CAPTCHA_REQUIRED" ||
    obj.detail === "CAPTCHA_REQUIRED" ||
    obj.captcha_required === true ||
    (resStatus === 403 &&
      typeof obj.detail === "string" &&
      obj.detail.toUpperCase().includes("CAPTCHA"))
  );
}

function formatSafeErrorMessage(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const obj = data as Record<string, unknown>;
  const nestedError =
    obj.error && typeof obj.error === "object"
      ? (obj.error as Record<string, unknown>)
      : null;

  const candidate =
    (typeof obj.detail === "string" && obj.detail.trim()) ||
    (typeof obj.message === "string" && obj.message.trim()) ||
    (typeof nestedError?.message === "string" && nestedError.message.trim()) ||
    "";

  if (!candidate || /^[A-Z0-9_]{3,}$/.test(candidate)) {
    return fallback;
  }
  return candidate;
}

function extractSubdomainSlug(): string | null {
  if (typeof window === "undefined") return null;
  const host = window.location.hostname.toLowerCase();
  if (host === "localhost" || /^\d+\.\d+\.\d+\.\d+$/.test(host)) return null;
  const parts = host.split(".");
  if (parts.length >= 3 && parts[0] !== "www" && parts[0] !== "app") {
    return parts[0];
  }
  return null;
}

function readExplicitUrlSchool(searchParams: { get(name: string): string | null }): string | null {
  const fromHook = searchParams.get("school")?.trim() || searchParams.get("school_code")?.trim();
  if (fromHook) return fromHook;
  if (typeof window === "undefined") return null;
  const rawSearch = new URLSearchParams(window.location.search);
  return rawSearch.get("school")?.trim() || rawSearch.get("school_code")?.trim() || null;
}

function LoginWithSchoolFromUrl() {
  const querySchool = readExplicitUrlSchool(useSearchParams())?.toUpperCase() ?? null;
  return <MultiTenantLoginContent key={querySchool} querySchool={querySchool} />;
}

function MultiTenantLoginContent({ querySchool }: { querySchool: string | null }) {
  const router = useRouter();

  const [portalType, setPortalType] = useState<"staff" | "student_parent">("staff");
  const [schoolCodeInput, setSchoolCodeInput] = useState(querySchool ?? "");
  const [resolvedSchool, setResolvedSchool] = useState<PublicSchoolBranding | null>(null);
  const [isLookingUpSchool, setIsLookingUpSchool] = useState(false);
  const [schoolLookupError, setSchoolLookupError] = useState<string | null>(null);
  const [isEditingSchool, setIsEditingSchool] = useState(true);

  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const [rateLimitSeconds, setRateLimitSeconds] = useState(0);
  const [rateLimitTarget, setRateLimitTarget] = useState<"lookup" | "login" | null>(null);

  const [captchaRequired, setCaptchaRequired] = useState(false);
  const [turnstileToken, setTurnstileToken] = useState("");

  const inflightLookupRef = useRef<InFlightLookup | null>(null);
  const lookupSeqRef = useRef(0);
  const debounceTimerRef = useRef<number | null>(null);
  const hasUserTypedRef = useRef(false);
  const rateLimitSecondsRef = useRef(0);
  const turnstileContainerRef = useRef<HTMLDivElement | null>(null);
  const turnstileWidgetIdRef = useRef<TurnstileWidgetId | null>(null);
  const turnstileTokenRef = useRef("");

  useEffect(() => {
    turnstileTokenRef.current = turnstileToken;
  }, [turnstileToken]);

  useEffect(() => {
    rateLimitSecondsRef.current = rateLimitSeconds;
  }, [rateLimitSeconds]);

  const clearPendingDebounce = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
  }, []);

  const resetTurnstileWidget = useCallback(() => {
    setTurnstileToken("");
    if (typeof window !== "undefined" && turnstileWidgetIdRef.current !== null) {
      try {
        window.turnstile?.reset(turnstileWidgetIdRef.current);
      } catch {
        // Ignore reset failures if widget has not finished mounting
      }
    }
  }, []);

  const renderTurnstileWidget = useCallback(() => {
    if (
      !captchaRequired ||
      !TURNSTILE_SITE_KEY ||
      typeof window === "undefined" ||
      !window.turnstile ||
      !turnstileContainerRef.current ||
      turnstileWidgetIdRef.current !== null
    ) {
      return;
    }

    turnstileWidgetIdRef.current = window.turnstile.render(
      turnstileContainerRef.current,
      {
        sitekey: TURNSTILE_SITE_KEY,
        action: "login",
        callback: (token: string) => setTurnstileToken(token),
        "expired-callback": () => setTurnstileToken(""),
        "error-callback": () => setTurnstileToken(""),
      }
    );
  }, [captchaRequired]);

  useEffect(() => {
    if (captchaRequired) {
      renderTurnstileWidget();
    } else if (
      typeof window !== "undefined" &&
      turnstileWidgetIdRef.current !== null
    ) {
      try {
        window.turnstile?.remove?.(turnstileWidgetIdRef.current);
      } catch {
        // Ignore cleanup failures
      }
      turnstileWidgetIdRef.current = null;
      setTurnstileToken("");
    }
  }, [captchaRequired, renderTurnstileWidget]);

  // Live 1s countdown for HTTP 429; automatically re-enables buttons at 0
  useEffect(() => {
    if (rateLimitSeconds <= 0) return;

    const intervalId = window.setInterval(() => {
      setRateLimitSeconds((prev) => {
        if (prev <= 1) {
          setRateLimitTarget(null);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => window.clearInterval(intervalId);
  }, [rateLimitSeconds]);

  const rateLimitBannerText =
    rateLimitSeconds > 0
      ? `Too many attempts. Try again in ${rateLimitSeconds}s`
      : null;

  const applyResolvedSchool = useCallback(
    (branding: PublicSchoolBranding) => {
      setResolvedSchool(branding);
      setSchoolCodeInput(branding.school_code);
      setIsEditingSchool(false);
      setSchoolLookupError(null);
      if (typeof window !== "undefined") {
        try {
          window.localStorage.setItem(LAST_SCHOOL_CODE_KEY, branding.school_code);
        } catch {
          // School resolution also works when the browser blocks storage.
        }
      }
    },
    []
  );

  const lookupSchool = useCallback(
    async (
      rawCode: string,
      options: { quietIfMissing?: boolean; signal?: AbortSignal } = {}
    ): Promise<PublicSchoolBranding | null> => {
      const cleaned = rawCode.trim();
      if (!cleaned) return null;
      if (rateLimitSecondsRef.current > 0) {
        setResolvedSchool(null);
        setIsEditingSchool(true);
        return null;
      }

      const normKey = cleaned.toLowerCase();
      const { quietIfMissing = false, signal } = options;
      const matchesRequestedSchool = (branding: PublicSchoolBranding) =>
        querySchool !== cleaned.toUpperCase() || branding.school_code.toLowerCase() === normKey;

      const existing = inflightLookupRef.current;
      if (existing && existing.key === normKey && !existing.controller.signal.aborted) {
        return existing.promise;
      }
      if (existing) {
        existing.controller.abort();
        inflightLookupRef.current = null;
      }

      const seq = ++lookupSeqRef.current;
      const cached = readBrandingCache(normKey);
      if (cached && matchesRequestedSchool(cached)) {
        setIsLookingUpSchool(false);
        applyResolvedSchool(cached);
        return cached;
      }

      const controller = new AbortController();
      if (signal) {
        if (signal.aborted) {
          controller.abort();
          return null;
        }
        signal.addEventListener("abort", () => controller.abort(), { once: true });
      }

      setIsLookingUpSchool(true);
      setSchoolLookupError(null);

      const requestPromise = (async (): Promise<PublicSchoolBranding | null> => {
        try {
          const headers: Record<string, string> = {};
          if (turnstileTokenRef.current) {
            headers["cf-turnstile-response"] = turnstileTokenRef.current;
          }

          const res = await fetch(
            `/api/v1/public/schools/${encodeURIComponent(cleaned)}`,
            {
              signal: controller.signal,
              headers,
            }
          );
          const data = await parseApiResponse(res);
          if (controller.signal.aborted || lookupSeqRef.current !== seq) return null;

          if (res.status === 429) {
            const retryAfter = extractRetryAfterSeconds(res, data);
            setRateLimitTarget("lookup");
            setRateLimitSeconds(retryAfter);
            setResolvedSchool(null);
            setIsEditingSchool(true);
            return null;
          }

          if (isCaptchaRequiredPayload(res.status, data)) {
            setCaptchaRequired(true);
            resetTurnstileWidget();
            setResolvedSchool(null);
            setIsEditingSchool(true);
            setError("Please complete the security verification below and try again.");
            return null;
          }

          if (!res.ok) {
            if (!quietIfMissing) {
              setSchoolLookupError(
                formatSafeErrorMessage(data, `No school found for code "${cleaned}".`)
              );
            }
            setResolvedSchool(null);
            setIsEditingSchool(true);
            return null;
          }

          const branding = toPublicBrandingOnly(data);
          if (!branding) {
            if (!quietIfMissing) {
              setSchoolLookupError("Invalid school branding response.");
            }
            setResolvedSchool(null);
            setIsEditingSchool(true);
            return null;
          }
          if (!matchesRequestedSchool(branding)) {
            setSchoolLookupError(`Unable to verify the school linked as "${cleaned}".`);
            setResolvedSchool(null);
            setIsEditingSchool(true);
            return null;
          }

          writeBrandingCache(normKey, branding);
          applyResolvedSchool(branding);
          if (turnstileTokenRef.current) {
            setCaptchaRequired(false);
            resetTurnstileWidget();
          }
          return branding;
        } catch (err: unknown) {
          if (controller.signal.aborted || (err instanceof DOMException && err.name === "AbortError")) {
            return null;
          }
          if (lookupSeqRef.current !== seq) return null;
          if (!quietIfMissing) {
            setSchoolLookupError("Unable to verify School Code right now.");
          }
          setResolvedSchool(null);
          setIsEditingSchool(true);
          return null;
        } finally {
          if (inflightLookupRef.current?.promise === requestPromise) {
            inflightLookupRef.current = null;
          }
          if (lookupSeqRef.current === seq) {
            setIsLookingUpSchool(false);
          }
        }
      })();

      inflightLookupRef.current = {
        key: normKey,
        controller,
        promise: requestPromise,
      };
      return requestPromise;
    },
    [applyResolvedSchool, querySchool, resetTurnstileWidget]
  );

  // Idempotent on-load resolution: prefers URL (?school= or subdomain), skips fetch if sessionStorage cache is fresh,
  // and guards React Strict Mode double-invocation via cleanup + 0ms timer + AbortController.
  useEffect(() => {
    const subdomain = extractSubdomainSlug();
    const urlSchool = querySchool || subdomain;

    let initialCode = urlSchool;
    if (!initialCode) {
      try {
        initialCode = window.localStorage.getItem(LAST_SCHOOL_CODE_KEY)?.trim() || null;
      } catch {
        // Visitors can enter a school code when remembered storage is unavailable.
      }
    }
    if (!initialCode) return;
    setSchoolCodeInput(initialCode.toUpperCase());

    const controller = new AbortController();
    const timerId = window.setTimeout(() => {
      if (controller.signal.aborted || hasUserTypedRef.current) return;
      void lookupSchool(initialCode, {
        quietIfMissing: !querySchool,
        signal: controller.signal,
      });
    }, 0);

    return () => {
      window.clearTimeout(timerId);
      controller.abort();
    };
  }, [querySchool, lookupSchool]);

  // 500ms debounce for typed school code lookups (only when user edits input directly)
  useEffect(() => {
    clearPendingDebounce();
    if (!isEditingSchool || !hasUserTypedRef.current) return;

    const cleaned = schoolCodeInput.trim();
    if (!cleaned || cleaned.length < 2 || rateLimitSecondsRef.current > 0) return;

    debounceTimerRef.current = window.setTimeout(() => {
      hasUserTypedRef.current = false;
      void lookupSchool(cleaned, { quietIfMissing: true });
    }, LOOKUP_DEBOUNCE_MS);

    return clearPendingDebounce;
  }, [
    schoolCodeInput,
    isEditingSchool,
    clearPendingDebounce,
    lookupSchool,
  ]);

  const handleManualVerify = () => {
    clearPendingDebounce();
    hasUserTypedRef.current = false;
    if (schoolCodeInput.trim()) {
      void lookupSchool(schoolCodeInput, { quietIfMissing: false });
    }
  };

  const handleSwitchSchool = () => {
    clearPendingDebounce();
    hasUserTypedRef.current = false;
    inflightLookupRef.current?.controller.abort();
    inflightLookupRef.current = null;
    setResolvedSchool(null);
    setIsEditingSchool(true);
    setSchoolLookupError(null);
    setError(null);
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(LAST_SCHOOL_CODE_KEY);
    }
  };

  const isBlockedSchool =
    resolvedSchool?.status === "SUSPENDED" || resolvedSchool?.status === "ARCHIVED";

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (rateLimitSeconds > 0) return;
    setError(null);

    if (isBlockedSchool) {
      setError(
        resolvedSchool?.status === "ARCHIVED"
          ? "Institutional account has been deboarded."
          : "Institutional access for this school is currently suspended. Please contact WebKoder Billing."
      );
      return;
    }

    const effectiveCode = (resolvedSchool?.school_code || schoolCodeInput).trim();
    if (!effectiveCode) {
      setError("Please enter your School Code first.");
      return;
    }

    if (captchaRequired && TURNSTILE_SITE_KEY && !turnstileToken) {
      setError("Please complete the security verification before signing in.");
      return;
    }

    setIsLoading(true);
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (turnstileToken) {
        headers["cf-turnstile-response"] = turnstileToken;
      }

      const response = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers,
        body: JSON.stringify({
          identifier: identifier.trim().toLowerCase(),
          password,
          school_code: effectiveCode,
          ...(turnstileToken ? { turnstile_token: turnstileToken } : {}),
        }),
      });

      const data = await parseApiResponse(response);

      if (response.status === 429) {
        const retryAfter = extractRetryAfterSeconds(response, data);
        setRateLimitTarget("login");
        setRateLimitSeconds(retryAfter);
        setError(null);
        resetTurnstileWidget();
        return;
      }

      if (isCaptchaRequiredPayload(response.status, data)) {
        setCaptchaRequired(true);
        resetTurnstileWidget();
        setError("Please complete the security verification below and try again.");
        return;
      }

      if (!response.ok) {
        resetTurnstileWidget();
        throw new Error(
          formatSafeErrorMessage(data, "Invalid login credentials. Please try again.")
        );
      }

      if (typeof window !== "undefined" && data?.user) {
        window.localStorage.removeItem("sa_access_token");
        window.localStorage.setItem("user_role", data.user.role);
        window.localStorage.setItem("user_name", data.user.name || "User");
        window.localStorage.setItem(
          "must_change_password",
          String(Boolean(data.user.must_change_password))
        );
        if (data.user.school_code) {
          window.localStorage.setItem(LAST_SCHOOL_CODE_KEY, data.user.school_code);
        } else {
          window.localStorage.setItem(LAST_SCHOOL_CODE_KEY, effectiveCode.toUpperCase());
        }
      }

      setCaptchaRequired(false);
      const redirect = data?.user?.redirect_path || "/";
      router.push(redirect);
      router.refresh();
    } catch (err: unknown) {
      if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("An unexpected error occurred. Please try again.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const accentHex = resolvedSchool?.primary_color_hex || "#4f46e5";
  const isRateLimited = rateLimitSeconds > 0;
  const visibleLookupError =
    rateLimitTarget === "lookup" && rateLimitBannerText
      ? rateLimitBannerText
      : schoolLookupError;
  const visibleLoginError =
    rateLimitTarget === "login" && rateLimitBannerText
      ? rateLimitBannerText
      : error || (rateLimitTarget === "lookup" ? rateLimitBannerText : null);

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50/80 px-4 py-12">
      {captchaRequired && TURNSTILE_SITE_KEY && (
        <Script
          src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
          strategy="afterInteractive"
          onReady={renderTurnstileWidget}
        />
      )}

      <div className="w-full max-w-md bg-white rounded-2xl shadow-sm border border-slate-200/90 p-8">
        {/* Dynamic School Brand Header */}
        <div className="flex flex-col items-center mb-6 text-center">
          {resolvedSchool?.logo_url ? (
            <img
              src={resolvedSchool.logo_url}
              alt={resolvedSchool.name}
              className="w-14 h-14 rounded-2xl object-contain border border-slate-200 bg-white p-1.5 mb-3 shadow-xs"
            />
          ) : (
            <div
              className="p-3 rounded-2xl mb-3 shadow-xs border"
              style={{
                backgroundColor: `${accentHex}15`,
                borderColor: `${accentHex}30`,
                color: accentHex,
              }}
            >
              <School className="w-8 h-8" />
            </div>
          )}
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
            {resolvedSchool ? resolvedSchool.name : "WebKoder School ERP Software"}
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            {resolvedSchool
              ? resolvedSchool.school_code
              : "Enter your School Code to connect to your WebKoder campus portal"}
          </p>
        </div>

        {/* Live Resolved School Badge OR School Code Input */}
        {!isEditingSchool && resolvedSchool ? (
          <div className="mb-6 p-3.5 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <div
                className="w-9 h-9 rounded-xl flex items-center justify-center text-white font-bold text-xs shrink-0"
                style={{ backgroundColor: accentHex }}
              >
                {resolvedSchool.school_code.slice(0, 3)}
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-bold text-slate-900 truncate">
                    {resolvedSchool.name}
                  </span>
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                </div>
                <div className="text-[11px] font-mono text-slate-500">
                  {resolvedSchool.school_code}
                  {resolvedSchool.status &&
                    resolvedSchool.status !== "ACTIVE" &&
                    ` (${resolvedSchool.status})`}
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={handleSwitchSchool}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-[11px] font-semibold text-slate-700 shrink-0 cursor-pointer"
            >
              <ArrowLeftRight className="w-3 h-3" />
              <span>Switch School</span>
            </button>
          </div>
        ) : (
          <div className="mb-5">
            <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider mb-1.5">
              School Code
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Building2 className="w-4 h-4" />
                </div>
                <input
                  type="text"
                  value={schoolCodeInput}
                  onChange={(e) => {
                    inflightLookupRef.current?.controller.abort();
                    inflightLookupRef.current = null;
                    setIsLookingUpSchool(false);
                    hasUserTypedRef.current = true;
                    setSchoolCodeInput(e.target.value.toUpperCase());
                    setSchoolLookupError(null);
                  }}
                  placeholder="Enter School Code"
                  className="w-full pl-10 pr-3 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 text-sm font-mono uppercase text-slate-900"
                />
              </div>
              <button
                type="button"
                disabled={isLookingUpSchool || !schoolCodeInput.trim() || isRateLimited}
                onClick={handleManualVerify}
                className="px-3.5 py-2.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-semibold text-slate-700 flex items-center gap-1.5 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isLookingUpSchool ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Search className="w-4 h-4" />
                )}
                <span>Verify</span>
              </button>
            </div>
            {visibleLookupError && (
              <p className="mt-1.5 text-xs text-rose-600 font-medium">{visibleLookupError}</p>
            )}
          </div>
        )}

        {/* Tab Switcher */}
        <div className="grid grid-cols-2 gap-2 p-1 bg-slate-100 rounded-xl mb-6">
          <button
            type="button"
            onClick={() => {
              setPortalType("staff");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 py-2 text-xs font-semibold rounded-lg transition-all cursor-pointer ${
              portalType === "staff"
                ? "bg-white text-indigo-600 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            Admin / Principal / Teacher
          </button>
          <button
            type="button"
            onClick={() => {
              setPortalType("student_parent");
              setError(null);
            }}
            className={`flex items-center justify-center gap-1.5 py-2 text-xs font-semibold rounded-lg transition-all cursor-pointer ${
              portalType === "student_parent"
                ? "bg-white text-indigo-600 shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <GraduationCap className="w-4 h-4" />
            Student / Parent
          </button>
        </div>

        {/* Suspended / Deboarded School Banner */}
        {isBlockedSchool && (
          <div className="mb-6 p-4 rounded-xl bg-amber-50 border border-amber-300 flex items-start space-x-3 text-amber-900">
            <AlertCircle className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
            <div className="text-xs leading-relaxed">
              <div className="font-bold uppercase tracking-wide mb-0.5">
                {resolvedSchool?.status === "ARCHIVED"
                  ? "School Deboarded"
                  : "Institutional Access Suspended"}
              </div>
              {resolvedSchool?.status === "ARCHIVED"
                ? "This school account has been deboarded and cannot accept logins."
                : "Access for this school is currently suspended. Please contact WebKoder Billing."}
            </div>
          </div>
        )}

        {/* Error / Rate-Limit Countdown Alert */}
        {visibleLoginError && (
          <div className="mb-6 p-4 rounded-xl bg-rose-50 border border-rose-200/60 flex items-start space-x-3 text-rose-800 animate-in fade-in slide-in-from-top-1 duration-200">
            <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
            <div className="text-sm leading-relaxed">{visibleLoginError}</div>
          </div>
        )}

        {/* Credentials Form */}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
              {portalType === "staff" ? "Email Address" : "Email, Phone or Admission No."}
            </label>
            <div className="relative">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                <Mail className="w-5 h-5" />
              </div>
              <input
                type="text"
                required
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                placeholder={
                  portalType === "staff" ? "name@school.edu" : "Email, phone or ADM/2026/0001"
                }
                className="w-full pl-11 pr-4 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent text-sm text-slate-900 transition-all placeholder:text-slate-400"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 uppercase tracking-wider mb-2">
              Password
            </label>
            <div className="relative">
              <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                <Lock className="w-5 h-5" />
              </div>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full pl-11 pr-4 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-transparent text-sm text-slate-900 transition-all placeholder:text-slate-400"
              />
            </div>
          </div>

          {captchaRequired && (
            <div className="pt-1">
              {TURNSTILE_SITE_KEY ? (
                <div ref={turnstileContainerRef} className="flex justify-center" />
              ) : (
                <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 text-center">
                  Security verification is required (Turnstile site key not configured).
                </p>
              )}
            </div>
          )}

          <button
            type="submit"
            disabled={
              isLoading ||
              isBlockedSchool ||
              isRateLimited ||
              (captchaRequired && Boolean(TURNSTILE_SITE_KEY) && !turnstileToken)
            }
            className="w-full mt-2 py-2.5 px-4 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-sm transition-colors duration-150 flex items-center justify-center space-x-2 shadow-xs cursor-pointer disabled:opacity-70 disabled:cursor-not-allowed"
          >
            {isLoading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Signing in...</span>
              </>
            ) : (
              <span>Sign In</span>
            )}
          </button>
        </form>

        <div className="mt-8 pt-6 border-t border-slate-100 flex items-center justify-between text-xs text-slate-400">
          <span>
            WebKoder School ERP Software •{" "}
            <a
              href="https://webkoder.in"
              target="_blank"
              rel="noopener noreferrer"
              className="text-indigo-600 hover:underline"
            >
              webkoder.in
            </a>
          </span>
          <a href="/super-admin/login" className="hover:text-indigo-600 transition-colors">
            Platform Owner →
          </a>
        </div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen flex items-center justify-center bg-slate-50 text-xs text-slate-500">
          Loading campus login...
        </div>
      }
    >
      <LoginWithSchoolFromUrl />
    </Suspense>
  );
}
