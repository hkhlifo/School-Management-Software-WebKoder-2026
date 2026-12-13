"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Award,
  CheckCircle2,
  Printer,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { SchoolProfile, formatSchoolAddress } from "@/lib/schoolBranding";

type CertificateType = "TC" | "BONAFIDE" | "FEE_ESTIMATE";

interface FeeItemRow {
  head_name: string;
  head_code: string;
  amount: number;
  is_mandatory: boolean;
}

interface CertificatePayload {
  certificate_type: CertificateType;
  preview_only: boolean;
  certificate_number: string;
  issued_at: string | null;
  verification_hash: string | null;
  school_profile: SchoolProfile;
  student: {
    id: string;
    full_name: string | null;
    admission_number: string;
    date_of_birth: string | null;
    gender: string | null;
    caste_category: string | null;
    sats_id: string | null;
    guardian_name: string | null;
    class_name: string;
    section_name: string;
    stream_name: string | null;
    roll_number: string | null;
    academic_year_name: string;
    academic_year_code: string;
    lifecycle_status: string;
    admission_date: string | null;
  };
  attendance_standing: {
    total_working_days: number;
    days_present: number;
    attendance_percentage: number | null;
  };
  fee_clearance: {
    total_billed: number;
    total_paid: number;
    outstanding_balance: number;
    status: string;
    ledger_count: number;
    fee_items: FeeItemRow[];
  };
  tc_fee_clearance_ok?: boolean;
  override_applied?: boolean;
  override_reason?: string | null;
  conduct_and_character?: string | null;
  date_of_leaving?: string | null;
  reason_for_leaving?: string | null;
  purpose_or_reason?: string | null;
}

interface Props {
  studentId: string;
  studentName: string;
  admissionNumber: string;
  onClose: () => void;
}

const CERT_LABELS: Record<CertificateType, string> = {
  BONAFIDE: "Bonafide & Study Certificate",
  TC: "Transfer Certificate (T.C.)",
  FEE_ESTIMATE: "Fee Estimation Certificate",
};

export default function StudentCertificateModal({
  studentId,
  studentName,
  admissionNumber,
  onClose,
}: Props) {
  const [certType, setCertType] = useState<CertificateType>("BONAFIDE");
  const [data, setData] = useState<CertificatePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [issuing, setIssuing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [purposeOrReason, setPurposeOrReason] = useState("");
  const [conductAndCharacter, setConductAndCharacter] = useState("GOOD");
  const [reasonForLeaving, setReasonForLeaving] = useState("Parent Transfer / Relocation");
  const [dateOfLeaving, setDateOfLeaving] = useState(
    new Date().toISOString().slice(0, 10)
  );
  const [forceOverride, setForceOverride] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");

  const loadPreview = useCallback(
    async (typeToLoad: CertificateType) => {
      setLoading(true);
      setError(null);
      try {
        const res = await fetch(
          `/api/v1/admin/students/${encodeURIComponent(
            studentId
          )}/certificate-preview?type=${typeToLoad}`,
          { credentials: "include" }
        );
        const json = await res.json();
        if (!res.ok) {
          throw new Error(json?.detail || `HTTP ${res.status}`);
        }
        setData(json.data);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to load preview");
      } finally {
        setLoading(false);
      }
    },
    [studentId]
  );

  useEffect(() => {
    setForceOverride(false);
    setOverrideReason("");
    loadPreview(certType);
  }, [certType, loadPreview]);

  const handleIssue = async () => {
    setIssuing(true);
    setError(null);
    try {
      const res = await fetch(
        `/api/v1/admin/students/${encodeURIComponent(studentId)}/issue-certificate`,
        {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            certificate_type: certType,
            purpose_or_reason: purposeOrReason.trim() || undefined,
            conduct_and_character: conductAndCharacter,
            date_of_leaving: certType === "TC" ? dateOfLeaving || undefined : undefined,
            reason_for_leaving:
              certType === "TC" ? reasonForLeaving.trim() || undefined : undefined,
            force_override: certType === "TC" ? forceOverride : false,
            override_reason:
              certType === "TC" && forceOverride
                ? overrideReason.trim() || undefined
                : undefined,
          }),
        }
      );
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json?.detail || `HTTP ${res.status}`);
      }
      setData(json.data);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to issue certificate");
    } finally {
      setIssuing(false);
    }
  };

  const outstanding = data?.fee_clearance.outstanding_balance ?? 0;
  const tcBlocked = certType === "TC" && outstanding > 0 && !forceOverride;
  const overrideInvalid =
    certType === "TC" && outstanding > 0 && forceOverride && !overrideReason.trim();
  const sp = data?.school_profile;
  const st = data?.student;

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto print:bg-white print:p-0 print:static">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-4xl max-h-[92vh] flex flex-col overflow-hidden print:border-0 print:shadow-none print:max-h-none">
        {/* Top Modal Header (Hidden on print) */}
        <div className="px-6 py-4 bg-slate-50 border-b border-slate-200 flex items-center justify-between gap-3 print:hidden">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="p-2 rounded-xl bg-indigo-100 text-indigo-700">
              <Award className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-slate-900 truncate">
                Statutory Certificate Generator — {studentName}
              </h3>
              <p className="text-xs text-slate-500">
                Admission No: <span className="font-mono font-semibold">{admissionNumber}</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 rounded-lg"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Certificate Type Selector & Controls (Hidden on print) */}
        <div className="px-6 py-3.5 bg-white border-b border-slate-200 space-y-3 print:hidden">
          <div className="flex flex-wrap items-center gap-2">
            {(["BONAFIDE", "TC", "FEE_ESTIMATE"] as CertificateType[]).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setCertType(t)}
                className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold border transition-colors ${
                  certType === t
                    ? "bg-indigo-600 text-white border-indigo-600 shadow-xs"
                    : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
                }`}
              >
                {CERT_LABELS[t]}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            {certType === "TC" ? (
              <>
                <div>
                  <label className="block font-semibold text-slate-600 mb-1">
                    Date of Leaving
                  </label>
                  <input
                    type="date"
                    value={dateOfLeaving}
                    onChange={(e) => setDateOfLeaving(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-800"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600 mb-1">
                    Conduct &amp; Character
                  </label>
                  <select
                    value={conductAndCharacter}
                    onChange={(e) => setConductAndCharacter(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-800"
                  >
                    <option value="GOOD">GOOD</option>
                    <option value="EXCELLENT">EXCELLENT</option>
                    <option value="SATISFACTORY">SATISFACTORY</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-600 mb-1">
                    Reason for Leaving
                  </label>
                  <input
                    type="text"
                    value={reasonForLeaving}
                    onChange={(e) => setReasonForLeaving(e.target.value)}
                    placeholder="Reason for leaving school"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-800"
                  />
                </div>
              </>
            ) : (
              <div className="md:col-span-3">
                <label className="block font-semibold text-slate-600 mb-1">
                  Purpose / Reference Note (Optional)
                </label>
                <input
                  type="text"
                  value={purposeOrReason}
                  onChange={(e) => setPurposeOrReason(e.target.value)}
                  placeholder="e.g. Passport Application / Education Loan / Scholarship Filing"
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-800"
                />
              </div>
            )}
          </div>

          {/* TC Fee Clearance Guard Banner */}
          {certType === "TC" && data && outstanding > 0 && data.preview_only && (
            <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-300 text-xs space-y-2">
              <div className="flex items-start gap-2 text-amber-900">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold">
                    Transfer Certificate Fee-Clearance Guard Active — Pending Dues: ₹
                    {outstanding.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                  </p>
                  <p className="text-amber-800">
                    Official TC issuance is blocked until ledger balance reaches ₹0.00, unless an
                    authorized Admin records a mandatory override reason.
                  </p>
                </div>
              </div>
              <label className="flex items-center gap-2 font-semibold text-amber-950 cursor-pointer">
                <input
                  type="checkbox"
                  checked={forceOverride}
                  onChange={(e) => setForceOverride(e.target.checked)}
                  className="rounded border-amber-400"
                />
                <span>Force Override Fee Clearance (Logged to Audit Trail)</span>
              </label>
              {forceOverride && (
                <input
                  type="text"
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="Mandatory override reason (e.g. Principal fee waiver approved Ref #...)"
                  className="w-full px-3 py-1.5 rounded-lg border border-amber-300 bg-white text-slate-900"
                />
              )}
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-medium">
              {error}
            </div>
          )}
        </div>

        {/* Certificate Document Canvas */}
        <div className="flex-1 overflow-y-auto p-6 bg-slate-100/70 print:bg-white print:p-0 print:overflow-visible">
          {loading ? (
            <div className="py-16 flex flex-col items-center justify-center text-slate-500 gap-2 text-xs">
              <RefreshCw className="w-5 h-5 animate-spin text-indigo-600" />
              <span>Loading verified institutional &amp; student records...</span>
            </div>
          ) : data && sp && st ? (
            <div className="bg-white border-2 border-slate-800 rounded-xl p-7 shadow-sm max-w-3xl mx-auto space-y-5 print:border-2 print:rounded-none print:shadow-none">
              {/* Institutional Letterhead */}
              <div className="border-b-2 border-slate-800 pb-4 flex items-center justify-between gap-4">
                <div className="flex items-center gap-3.5 min-w-0">
                  {sp.logo_url && (
                    <img
                      src={sp.logo_url}
                      alt={sp.name}
                      className="w-14 h-14 object-contain rounded-lg border border-slate-200 p-1 shrink-0"
                    />
                  )}
                  <div className="min-w-0">
                    <h2 className="text-lg font-black uppercase tracking-wide text-slate-950">
                      {sp.name}
                    </h2>
                    <p className="text-xs text-slate-600">
                      {formatSchoolAddress(sp) || "Registered Educational Institution"}
                    </p>
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] font-semibold text-slate-700">
                      <span>School Code: {sp.school_code}</span>
                      <span>
                        Board: {sp.affiliation_board || "CBSE"}
                        {sp.affiliation_number ? ` (${sp.affiliation_number})` : ""}
                      </span>
                      {sp.udise_code && <span>UDISE+ Code: {sp.udise_code}</span>}
                    </div>
                  </div>
                </div>
                <div className="text-right shrink-0 text-[11px] text-slate-600">
                  <div className="font-mono font-bold text-slate-900">
                    {data.certificate_number}
                  </div>
                  <div>
                    Date:{" "}
                    {data.issued_at
                      ? new Date(data.issued_at).toLocaleDateString("en-IN")
                      : new Date().toLocaleDateString("en-IN")}
                  </div>
                  <div
                    className={`mt-1 inline-flex items-center gap-1 px-2 py-0.5 rounded font-bold uppercase text-[10px] ${
                      data.preview_only
                        ? "bg-slate-100 text-slate-600"
                        : "bg-emerald-100 text-emerald-800"
                    }`}
                  >
                    {data.preview_only ? "DRAFT PREVIEW" : "OFFICIAL ISSUED"}
                  </div>
                </div>
              </div>

              {/* Title */}
              <div className="text-center">
                <h3 className="inline-block px-5 py-1.5 border border-slate-800 rounded-md text-sm font-black uppercase tracking-widest text-slate-900 bg-slate-50">
                  {CERT_LABELS[data.certificate_type]}
                </h3>
              </div>

              {/* Statutory Narrative */}
              {data.certificate_type === "BONAFIDE" && (
                <p className="text-xs leading-relaxed text-slate-800 bg-slate-50/70 p-4 rounded-lg border border-slate-200">
                  This is to certify that{" "}
                  <span className="font-bold uppercase">{st.full_name || "Student"}</span>,
                  Son/Daughter/Ward of{" "}
                  <span className="font-bold">{st.guardian_name || "Guardian"}</span>, bearing
                  Admission No. <span className="font-mono font-bold">{st.admission_number}</span>,
                  is a bonafide regular student of{" "}
                  <span className="font-bold">
                    {st.class_name} - {st.section_name}
                  </span>{" "}
                  during Academic Session <span className="font-bold">{st.academic_year_name}</span>
                  . As per school admission records, their Date of Birth is{" "}
                  <span className="font-mono font-bold">{st.date_of_birth || "On Record"}</span>.
                  {(data.purpose_or_reason || purposeOrReason) && (
                    <span>
                      {" "}
                      Issued for:{" "}
                      <span className="font-semibold">
                        {data.purpose_or_reason || purposeOrReason}
                      </span>
                      .
                    </span>
                  )}
                </p>
              )}

              {/* Student Particulars Grid */}
              <div className="grid grid-cols-2 md:grid-cols-3 gap-3 text-xs border border-slate-200 rounded-lg p-4">
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Student Name
                  </span>
                  <span className="font-bold text-slate-900">{st.full_name || "N/A"}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Admission No.
                  </span>
                  <span className="font-mono font-bold text-slate-900">{st.admission_number}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Father / Guardian
                  </span>
                  <span className="font-semibold text-slate-900">
                    {st.guardian_name || "On Record"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Date of Birth
                  </span>
                  <span className="font-mono font-semibold text-slate-900">
                    {st.date_of_birth || "N/A"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Class &amp; Section
                  </span>
                  <span className="font-semibold text-slate-900">
                    {st.class_name} - {st.section_name}
                    {st.stream_name ? ` (${st.stream_name})` : ""}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Academic Session
                  </span>
                  <span className="font-semibold text-slate-900">{st.academic_year_name}</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Attendance Standing
                  </span>
                  <span className="font-semibold text-slate-900">
                    {data.attendance_standing.total_working_days > 0
                      ? `${data.attendance_standing.days_present} / ${data.attendance_standing.total_working_days} days (${data.attendance_standing.attendance_percentage}%)`
                      : "No attendance logs recorded"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[10px] uppercase font-bold">
                    Fee Clearance Status
                  </span>
                  <span
                    className={`font-bold ${
                      data.fee_clearance.outstanding_balance === 0
                        ? "text-emerald-700"
                        : "text-amber-700"
                    }`}
                  >
                    {data.fee_clearance.status} (Due: ₹
                    {data.fee_clearance.outstanding_balance.toLocaleString("en-IN", {
                      minimumFractionDigits: 2,
                    })}
                    )
                  </span>
                </div>
                {st.sats_id && (
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      SATS / PEN ID
                    </span>
                    <span className="font-mono font-semibold text-slate-900">{st.sats_id}</span>
                  </div>
                )}
              </div>

              {/* TC Specific Fields */}
              {data.certificate_type === "TC" && (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs border border-slate-200 rounded-lg p-3.5 bg-slate-50/50">
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      Date of Leaving
                    </span>
                    <span className="font-semibold text-slate-900">
                      {data.date_of_leaving || dateOfLeaving}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      Conduct &amp; Character
                    </span>
                    <span className="font-semibold text-slate-900">
                      {data.conduct_and_character || conductAndCharacter}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px] uppercase font-bold">
                      Reason for Leaving
                    </span>
                    <span className="font-semibold text-slate-900">
                      {data.reason_for_leaving || reasonForLeaving || "On Request"}
                    </span>
                  </div>
                  {data.override_applied && data.override_reason && (
                    <div className="md:col-span-3 text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded p-2">
                      <strong>Admin Fee Override Recorded:</strong> {data.override_reason}
                    </div>
                  )}
                </div>
              )}

              {/* Fee Estimation Table */}
              {data.certificate_type === "FEE_ESTIMATE" && (
                <div className="border border-slate-200 rounded-lg overflow-hidden text-xs">
                  <table className="w-full text-left">
                    <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                      <tr>
                        <th className="px-3.5 py-2">Fee Component</th>
                        <th className="px-3.5 py-2">Code</th>
                        <th className="px-3.5 py-2 text-right">Amount (₹)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.fee_clearance.fee_items.length > 0 ? (
                        data.fee_clearance.fee_items.map((item, idx) => (
                          <tr key={`${item.head_code}-${idx}`}>
                            <td className="px-3.5 py-2 font-medium text-slate-800">
                              {item.head_name}
                            </td>
                            <td className="px-3.5 py-2 font-mono text-slate-500">
                              {item.head_code}
                            </td>
                            <td className="px-3.5 py-2 text-right font-mono font-semibold text-slate-900">
                              ₹{item.amount.toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td className="px-3.5 py-2.5 text-slate-600" colSpan={2}>
                            Consolidated Academic Fee Assessment
                          </td>
                          <td className="px-3.5 py-2.5 text-right font-mono font-semibold text-slate-900">
                            ₹
                            {data.fee_clearance.total_billed.toLocaleString("en-IN", {
                              minimumFractionDigits: 2,
                            })}
                          </td>
                        </tr>
                      )}
                    </tbody>
                    <tfoot className="bg-slate-50 border-t border-slate-200 font-bold">
                      <tr>
                        <td className="px-3.5 py-2 text-slate-700" colSpan={2}>
                          Total Billed / Paid / Outstanding Balance
                        </td>
                        <td className="px-3.5 py-2 text-right font-mono text-slate-900">
                          ₹{data.fee_clearance.total_billed.toLocaleString("en-IN")} / ₹
                          {data.fee_clearance.total_paid.toLocaleString("en-IN")} / ₹
                          {data.fee_clearance.outstanding_balance.toLocaleString("en-IN")}
                        </td>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}

              {/* Cryptographic Verification & Signatories */}
              <div className="pt-4 border-t border-slate-200 flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div className="space-y-1">
                  {data.verification_hash ? (
                    <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-[10px] font-mono text-emerald-900 break-all">
                      <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                      <span>SHA-256: {data.verification_hash}</span>
                    </div>
                  ) : (
                    <p className="text-[11px] text-slate-400 italic">
                      SHA-256 tamper-evident seal &amp; sequence number generated upon official
                      issuance.
                    </p>
                  )}
                </div>
                <div className="flex items-end gap-8 shrink-0 pt-4 text-center text-[11px] text-slate-700">
                  <div>
                    <div className="w-32 border-t border-slate-400 pt-1 font-semibold">
                      Prepared By
                    </div>
                  </div>
                  <div>
                    <div className="w-36 border-t border-slate-800 pt-1 font-bold text-slate-900">
                      Principal / Authorised Signatory
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>

        {/* Footer Actions (Hidden on print) */}
        <div className="px-6 py-3.5 bg-slate-50 border-t border-slate-200 flex items-center justify-between gap-3 print:hidden">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700 hover:bg-slate-100"
          >
            Close
          </button>
          <div className="flex items-center gap-2.5">
            {data && !data.preview_only && (
              <div className="flex items-center gap-1 text-xs font-semibold text-emerald-700">
                <CheckCircle2 className="w-4 h-4" />
                <span>Issued &amp; Audited</span>
              </div>
            )}
            <button
              type="button"
              onClick={() => window.print()}
              disabled={!data || data.preview_only}
              className="px-4 py-2 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-40 flex items-center gap-1.5"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Print Official Copy</span>
            </button>
            <button
              type="button"
              onClick={handleIssue}
              disabled={loading || issuing || !data || tcBlocked || overrideInvalid}
              className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-xs disabled:opacity-50 flex items-center gap-1.5"
            >
              {issuing ? (
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Award className="w-3.5 h-3.5" />
              )}
              <span>
                {data && !data.preview_only
                  ? "Re-Issue New Sequence"
                  : `Issue Official ${certType}`}
              </span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
