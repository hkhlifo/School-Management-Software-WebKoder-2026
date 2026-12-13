import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "WebKoder School ERP Software — Super-Admin Control Plane",
  description: "WebKoder SaaS HQ portal for multi-tenant school onboarding, billing, and governance (webkoder.in).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="bg-slate-50 text-slate-900 antialiased">{children}</body>
    </html>
  );
}

