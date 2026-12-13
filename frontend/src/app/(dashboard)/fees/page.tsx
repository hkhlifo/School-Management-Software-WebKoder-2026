"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  DollarSign,
  Tags,
  Layers,
  CalendarClock,
  Wallet,
  Percent,
  FileSpreadsheet,
  ArrowRight,
  ShieldCheck,
  CheckCircle2,
  Clock,
  Sparkles,
} from "lucide-react";

interface QuickStat {
  totalHeads: number;
  totalCategories: number;
  refundableHeads: number;
}

export default function FeesOverviewPage() {
  const [stats, setStats] = useState<QuickStat>({ totalHeads: 0, totalCategories: 0, refundableHeads: 0 });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadData() {
      try {
        const [catsRes, headsRes] = await Promise.all([
          fetch("/api/v1/fee-categories"),
          fetch("/api/v1/fee-heads"),
        ]);
        const catsData = catsRes.ok ? await catsRes.json() : { items: [] };
        const headsData = headsRes.ok ? await headsRes.json() : { items: [] };

        const heads = headsData.items || [];
        setStats({
          totalCategories: (catsData.items || []).length,
          totalHeads: heads.length,
          refundableHeads: heads.filter((h: any) => h.is_refundable).length,
        });
      } catch (err) {
        console.error("Failed to load fees overview stats", err);
      } finally {
        setLoading(false);
      }
    }
    loadData();
  }, []);

  const MODULES = [
    {
      id: "01",
      title: "Fee Heads & Catalog",
      description: "Master definitions, recurring/one-time rules, caution deposits, and Chart of Accounts codes.",
      href: "/fees/heads",
      icon: Tags,
      status: "ACTIVE",
      statusColor: "bg-emerald-50 text-emerald-700 border-emerald-200",
      cta: "Configure Catalog",
    },
    {
      id: "02",
      title: "Fee Structures & Cohorts",
      description: "Class and grade cohort allocation with versioned fee rules and academic year mapping.",
      href: "/fees/structures",
      icon: Layers,
      status: "ACTIVE",
      statusColor: "bg-emerald-50 text-emerald-700 border-emerald-200",
      cta: "Manage Structures",
    },
    {
      id: "03",
      title: "Installment & Schedule Engine",
      description: "Real-time fee ledgers, partial payment collection, and monthly automated SMS reminder cron.",
      href: "/fees/schedules",
      icon: CalendarClock,
      status: "ACTIVE",
      statusColor: "bg-emerald-50 text-emerald-700 border-emerald-200",
      cta: "Open Ledger Engine",
    },
    {
      id: "04",
      title: "Counter Cash POS & Cashier Wallets",
      description: "Physical cash collection, note denominations, cashier drawers, and dual-signoff handover.",
      href: "/fees/pos",
      icon: Wallet,
      status: "ACTIVE",
      statusColor: "bg-emerald-50 text-emerald-700 border-emerald-200",
      cta: "Open POS Register",
    },
    {
      id: "05",
      title: "Concessions & Scholarships",
      description: "Sibling, merit, EWS waivers with multi-tier approval workflow and automated deductions.",
      href: "/fees/heads",
      icon: Percent,
      status: "QUEUED",
      statusColor: "bg-slate-100 text-slate-600 border-slate-200",
      cta: "Upcoming",
    },
    {
      id: "06",
      title: "Fee Invoices & Tally Prime Sync",
      description: "Official student fee invoices, thermal ESC/POS receipts, and standard Tally XML double-entry sync.",
      href: "/fees/heads",
      icon: FileSpreadsheet,
      status: "QUEUED",
      statusColor: "bg-slate-100 text-slate-600 border-slate-200",
      cta: "Upcoming",
    },
  ];

  return (
    <div className="space-y-8 max-w-7xl mx-auto">
      {/* Top Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 text-white rounded-2xl p-8 shadow-sm border border-slate-800">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-500/20 text-indigo-300 border border-indigo-400/30">
              <Sparkles className="w-3.5 h-3.5" />
              Enterprise School Fee System
            </div>
            <h1 className="text-2xl md:text-3xl font-bold tracking-tight">
              Fee Management & Revenue Operations
            </h1>
            <p className="text-sm text-slate-300 max-w-2xl leading-relaxed">
              Multi-tenant fee architecture powering dynamic installment schedules, UPI counter POS,
              cashier wallets, automated defaulter tracking, and double-entry accounting.
            </p>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/fees/heads"
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-sm font-semibold bg-indigo-600 text-white hover:bg-indigo-500 transition-colors shadow-xs"
            >
              <Tags className="w-4 h-4" />
              <span>Open Fee Catalog</span>
              <ArrowRight className="w-4 h-4" />
            </Link>
          </div>
        </div>

        {/* Quick KPI Strip */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mt-8 pt-6 border-t border-slate-800/80">
          <div className="bg-white/5 rounded-xl p-4 border border-white/10">
            <span className="text-xs text-slate-400 font-medium">Configured Categories</span>
            <div className="text-2xl font-bold mt-1 text-white">
              {loading ? "..." : stats.totalCategories}
            </div>
          </div>
          <div className="bg-white/5 rounded-xl p-4 border border-white/10">
            <span className="text-xs text-slate-400 font-medium">Active Fee Heads</span>
            <div className="text-2xl font-bold mt-1 text-indigo-400">
              {loading ? "..." : stats.totalHeads}
            </div>
          </div>
          <div className="bg-white/5 rounded-xl p-4 border border-white/10">
            <span className="text-xs text-slate-400 font-medium">Caution / Deposits</span>
            <div className="text-2xl font-bold mt-1 text-amber-400">
              {loading ? "..." : stats.refundableHeads}
            </div>
          </div>
        </div>
      </div>

      {/* Module Grid */}
      <div>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-slate-900 tracking-tight">System Modules</h2>
          <span className="text-xs text-slate-500 font-medium">Iterative Execution Gate</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5">
          {MODULES.map((mod) => {
            const Icon = mod.icon;
            const isClickable = mod.status === "ACTIVE";

            const content = (
              <div
                className={`h-full p-5 bg-white rounded-xl border transition-all flex flex-col justify-between ${
                  isClickable
                    ? "border-indigo-200 shadow-sm hover:shadow-md hover:border-indigo-300 cursor-pointer"
                    : "border-slate-200/80 opacity-85 hover:border-slate-300"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <div
                      className={`p-2.5 rounded-lg border ${
                        isClickable
                          ? "bg-indigo-50 border-indigo-100 text-indigo-600"
                          : "bg-slate-50 border-slate-100 text-slate-500"
                      }`}
                    >
                      <Icon className="w-5 h-5" />
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-md text-[11px] font-semibold border ${mod.statusColor}`}
                    >
                      {mod.status}
                    </span>
                  </div>

                  <h3 className="text-sm font-bold text-slate-900 tracking-tight mb-1">
                    {mod.title}
                  </h3>
                  <p className="text-xs text-slate-500 leading-relaxed mb-4">
                    {mod.description}
                  </p>
                </div>

                <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-xs font-semibold">
                  <span className={isClickable ? "text-indigo-600" : "text-slate-400"}>
                    {mod.cta}
                  </span>
                  {isClickable ? (
                    <ArrowRight className="w-4 h-4 text-indigo-600" />
                  ) : (
                    <Clock className="w-3.5 h-3.5 text-slate-400" />
                  )}
                </div>
              </div>
            );

            return isClickable ? (
              <Link key={mod.id} href={mod.href}>
                {content}
              </Link>
            ) : (
              <div key={mod.id}>{content}</div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
