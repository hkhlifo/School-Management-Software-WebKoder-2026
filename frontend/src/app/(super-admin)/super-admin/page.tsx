"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import PlansAndBilling from "@/components/super-admin/PlansAndBilling";
import PlatformAudit from "@/components/super-admin/PlatformAudit";
import SchoolsDirectory from "@/components/super-admin/SchoolsDirectory";

function DashboardContent() {
  const view = useSearchParams().get("view");

  if (view !== "plans" && view !== "audit") return <SchoolsDirectory />;

  return (
    <div className="space-y-5">
      <Link href="/super-admin" className="inline-flex items-center gap-1.5 text-sm font-medium text-indigo-700 hover:underline">
        <ArrowLeft className="size-4" /> Back to schools
      </Link>
      {view === "plans" ? <PlansAndBilling /> : <PlatformAudit />}
    </div>
  );
}

export default function SuperAdminDashboard() {
  return (
    <Suspense fallback={<p className="py-12 text-center text-sm text-slate-600">Loading dashboard…</p>}>
      <DashboardContent />
    </Suspense>
  );
}
