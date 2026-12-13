"use client";

import { useEffect, useRef, useState } from "react";

type VerificationState = "loading" | "ready" | "invalid" | "confirmed" | "error";

function sendToken(path: "preview" | "confirm", token: string, signal?: AbortSignal) {
  return fetch(`/api/v1/email-verification/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
    credentials: "omit",
    cache: "no-store",
    referrerPolicy: "no-referrer",
    signal,
  });
}

export default function VerifyEmailPage() {
  const token = useRef("");
  const [state, setState] = useState<VerificationState>("loading");
  const [submitting, setSubmitting] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const url = new URL(window.location.href);
    token.current ||= new URLSearchParams(url.hash.slice(1)).get("token")
      || url.searchParams.get("token") || "";
    if (url.hash || url.search) window.history.replaceState(null, "", url.pathname);
    if (!token.current || token.current.length > 512) {
      setState("invalid");
      return;
    }
    const controller = new AbortController();
    sendToken("preview", token.current, controller.signal)
      .then(async (response) => {
        if (!response.ok) {
          setState("error");
          return;
        }
        const { valid } = await response.json();
        setState(valid ? "ready" : "invalid");
      })
      .catch(() => {
        if (!controller.signal.aborted) setState("error");
      });
    return () => controller.abort();
  }, []);

  async function confirm() {
    setSubmitting(true);
    setNotice("");
    try {
      const response = await sendToken("confirm", token.current);
      if (response.ok) {
        token.current = "";
        setState("confirmed");
      } else if (response.status === 400) {
        token.current = "";
        setState("invalid");
      } else {
        setNotice("Verification is temporarily unavailable. Try again shortly.");
      }
    } catch {
      setNotice("Unable to reach the server. Try again shortly.");
    } finally {
      setSubmitting(false);
    }
  }

  const message = {
    loading: "Checking your verification link…",
    ready: "Confirm that this email address belongs to you to receive school notifications.",
    invalid: "This link is invalid or has expired. Contact your school for a new link.",
    confirmed: "Your email has been verified.",
    error: "Verification is temporarily unavailable. Open the original email link again shortly.",
  }[state];

  return (
    <main className="grid min-h-screen place-items-center bg-slate-50 px-4 py-12">
      <section className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-semibold text-slate-900">Verify your email</h1>
        <p className="mt-3 text-sm leading-6 text-slate-600" role="status">{message}</p>
        {state === "ready" && (
          <button type="button" onClick={confirm} disabled={submitting}
            className="mt-6 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
            {submitting ? "Confirming…" : "Confirm email"}
          </button>
        )}
        {notice && <p className="mt-3 text-sm text-red-700" role="alert">{notice}</p>}
      </section>
    </main>
  );
}
