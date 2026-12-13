"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  Code2,
  Filter,
  RefreshCw,
  X,
} from "lucide-react";
import {
  formatDateTime,
  superAdminFetch,
  type AuditLogItem,
  type TenantSummary,
} from "@/lib/superAdminApi";

const ROLE_OPTIONS = [
  { value: "", label: "All Actor Roles" },
  { value: "super_admin", label: "super_admin" },
  { value: "admin", label: "admin" },
  { value: "principal", label: "principal" },
  { value: "teacher", label: "teacher" },
  { value: "student", label: "student" },
  { value: "parent", label: "parent" },
];

export default function PlatformAudit() {
  const [logs, setLogs] = useState<AuditLogItem[]>([]);
  const [tenants, setTenants] = useState<TenantSummary[]>([]);
  const [tenantFilter, setTenantFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [inspectedLog, setInspectedLog] = useState<AuditLogItem | null>(null);

  const loadTenants = useCallback(async () => {
    try {
      const rows = await superAdminFetch<TenantSummary[]>("/tenants");
      setTenants(rows);
    } catch {
      // Non-fatal for audit filter
    }
  }, []);

  const loadLogs = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: "150" });
      if (tenantFilter) qs.set("tenant_id", tenantFilter);
      if (actionFilter.trim()) qs.set("action", actionFilter.trim());
      if (roleFilter) qs.set("role", roleFilter);

      const rows = await superAdminFetch<AuditLogItem[]>(`/audit-logs?${qs.toString()}`);
      setLogs(rows);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load audit logs.");
    } finally {
      setIsLoading(false);
    }
  }, [tenantFilter, actionFilter, roleFilter]);

  useEffect(() => {
    loadTenants();
  }, [loadTenants]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900 tracking-tight">
            Global Cross-Tenant Audit Trail
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Inspect immutable security, onboarding, billing, and school operational events across every tenant.
          </p>
        </div>

        <button
          type="button"
          onClick={loadLogs}
          disabled={isLoading}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer self-start sm:self-auto"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
          <span>Refresh Stream</span>
        </button>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start gap-2.5">
          <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {/* Filter Bar */}
      <div className="rounded-2xl bg-white border border-slate-200 p-4 grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
        <div>
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1">
            School (`tenant_id`)
          </label>
          <select
            value={tenantFilter}
            onChange={(e) => setTenantFilter(e.target.value)}
            className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
          >
            <option value="">All Schools & Platform</option>
            {tenants.map((t) => (
              <option key={t.id} value={t.id}>
                {t.school_code} — {t.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1">
            Action
          </label>
          <input
            type="text"
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            placeholder="e.g., TENANT_ONBOARDED"
            className="w-full px-3 py-2 text-xs font-mono rounded-xl border border-slate-200 outline-none focus:border-indigo-500"
          />
        </div>

        <div>
          <label className="block text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1">
            Actor Role
          </label>
          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 bg-white outline-none focus:border-indigo-500"
          >
            {ROLE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadLogs}
            className="flex-1 py-2 px-3 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer"
          >
            <Filter className="w-3.5 h-3.5" />
            <span>Apply Filters</span>
          </button>
          {(tenantFilter || actionFilter || roleFilter) && (
            <button
              type="button"
              onClick={() => {
                setTenantFilter("");
                setActionFilter("");
                setRoleFilter("");
              }}
              className="py-2 px-3 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 cursor-pointer"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Audit Table */}
      <div className="rounded-2xl bg-white border border-slate-200 shadow-2xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <th className="py-3 px-4">Timestamp</th>
                <th className="py-3 px-4">School / Scope</th>
                <th className="py-3 px-4">Actor & Role</th>
                <th className="py-3 px-4">Action</th>
                <th className="py-3 px-4">Target</th>
                <th className="py-3 px-4 text-right">Payload</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs">
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-12 text-center text-slate-400">
                    {isLoading ? "Querying audit trail..." : "No audit logs match the selected filters."}
                  </td>
                </tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.id} className="hover:bg-slate-50/70">
                    <td className="py-3 px-4 text-slate-600 whitespace-nowrap">
                      {formatDateTime(row.created_at)}
                    </td>
                    <td className="py-3 px-4 font-mono">
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[11px]">
                        {row.school_id || "GLOBAL"}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      <div className="flex items-center gap-1.5">
                        {row.actor_role && (
                          <span className="px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-bold uppercase">
                            {row.actor_role}
                          </span>
                        )}
                        <span className="text-slate-700 truncate max-w-[180px]">
                          {row.actor_email || row.actor_user_id || "System"}
                        </span>
                      </div>
                    </td>
                    <td className="py-3 px-4 font-mono font-semibold text-slate-900">
                      <span className="inline-flex items-center gap-1.5">
                        <Activity className="w-3.5 h-3.5 text-indigo-500" />
                        <span>{row.action}</span>
                      </span>
                    </td>
                    <td className="py-3 px-4 text-slate-600 font-mono text-[11px]">
                      {row.target_type}
                      {row.target_id ? `:${row.target_id.slice(0, 14)}` : ""}
                    </td>
                    <td className="py-3 px-4 text-right">
                      <button
                        type="button"
                        onClick={() => setInspectedLog(row)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-semibold cursor-pointer"
                      >
                        <Code2 className="w-3.5 h-3.5 text-indigo-600" />
                        <span>Inspect JSON</span>
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* JSON Payload Inspection Modal */}
      {inspectedLog && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/65 p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
            <div className="px-5 py-3.5 bg-slate-900 text-white flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Code2 className="w-4 h-4 text-indigo-300" />
                <span className="text-sm font-bold font-mono">{inspectedLog.action}</span>
              </div>
              <button
                type="button"
                onClick={() => setInspectedLog(null)}
                className="p-1 text-slate-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2 text-slate-600 bg-slate-50 rounded-xl p-3 border border-slate-200">
                <div>
                  <span className="font-semibold text-slate-800">Log ID:</span> {inspectedLog.id}
                </div>
                <div>
                  <span className="font-semibold text-slate-800">Timestamp:</span>{" "}
                  {formatDateTime(inspectedLog.created_at)}
                </div>
                <div>
                  <span className="font-semibold text-slate-800">School Scope:</span>{" "}
                  {inspectedLog.school_id || "GLOBAL"}
                </div>
                <div>
                  <span className="font-semibold text-slate-800">Actor Role:</span>{" "}
                  {inspectedLog.actor_role || "—"}
                </div>
              </div>

              <pre className="rounded-xl bg-slate-950 text-emerald-300 p-4 overflow-x-auto max-h-[360px] text-xs font-mono">
                {JSON.stringify(inspectedLog.details, null, 2)}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
