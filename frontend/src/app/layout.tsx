import React from "react";
import "./globals.css";
import TenantSuspensionGate from "@/components/TenantSuspensionGate";

export const metadata = {
  title: "WebKoder School ERP Software",
  description: "WebKoder School ERP Software — Multi-Tenant School Management Platform (webkoder.in)",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-50 text-slate-800 antialiased selection:bg-indigo-100 selection:text-indigo-800">
        <TenantSuspensionGate>{children}</TenantSuspensionGate>
      </body>
    </html>
  );
}
