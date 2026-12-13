"use client";

import Script from "next/script";
import { useEffect, useRef, useState } from "react";

const sitekey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim();

type Widget = {
  render(container: HTMLElement, options: {
    sitekey: string;
    action: string;
    callback(token: string): void;
    "expired-callback"(): void;
    "error-callback"(): void;
  }): string;
  remove?(id: string): void;
};

export function LoginChallenge({ onToken }: { onToken: (token: string) => void }) {
  const container = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const widget = (window as Window & { turnstile?: Widget }).turnstile;
    if (!ready || !widget || !sitekey || !container.current) return;
    const id = widget.render(container.current, {
      sitekey,
      action: "login",
      callback: (token) => { setFailed(false); onToken(token); },
      "expired-callback": () => onToken(""),
      "error-callback": () => { setFailed(true); onToken(""); },
    });
    return () => widget.remove?.(id);
  }, [ready, onToken]);

  if (!sitekey) {
    return <p role="alert">Security verification is required. Ask your administrator to configure the Turnstile site key.</p>;
  }

  return (
    <div>
      <Script
        src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
        onReady={() => setReady(true)}
        onError={() => setFailed(true)}
      />
      <div ref={container} />
      {failed && <p role="alert">Security verification could not load. Refresh the page and try again.</p>}
    </div>
  );
}
