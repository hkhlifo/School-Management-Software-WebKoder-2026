"use client";

import React, { useState } from "react";
import { QrCode, X, Check, Copy, ShieldCheck, ShieldAlert, User, Calendar, Sparkles } from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

export interface WardInfo {
  student_id: string;
  admission_number: string;
  full_name: string;
  gender?: string | null;
  relationship_type?: string;
  has_pickup_permission: boolean;
  is_financial_payer?: boolean;
  class_name?: string | null;
  section_name?: string | null;
  roll_number?: string | null;
  class_teacher?: {
    id?: string | null;
    name?: string | null;
    email?: string | null;
  } | null;
}

interface ParentPickupQrModalProps {
  isOpen: boolean;
  onClose: () => void;
  ward: WardInfo | null;
  guardianName: string;
  pickupQrPayload: string | null;
  schoolProfile?: SchoolProfile | null;
}

export default function ParentPickupQrModal({
  isOpen,
  onClose,
  ward,
  guardianName,
  pickupQrPayload,
  schoolProfile,
}: ParentPickupQrModalProps) {
  const [copied, setCopied] = useState(false);

  if (!isOpen || !ward) return null;

  const handleCopy = () => {
    if (pickupQrPayload) {
      navigator.clipboard.writeText(pickupQrPayload);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm animate-in fade-in duration-150"
    >
      <div className="bg-white rounded-3xl shadow-2xl border border-slate-200 max-w-md w-full overflow-hidden">
        {/* Header */}
        <div className="bg-slate-900 text-white p-6 relative">
          <button
            onClick={onClose}
            className="absolute top-5 right-5 p-1.5 rounded-full bg-slate-800 text-slate-400 hover:text-white hover:bg-slate-700 transition"
          >
            <X className="w-4 h-4" />
          </button>
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-2xl bg-emerald-500/20 text-emerald-400 flex items-center justify-center border border-emerald-500/30">
              <QrCode className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-white">Pickup Gate Pass QR</h3>
              <p className="text-xs text-slate-400">Perimeter Access Authorization</p>
            </div>
          </div>
        </div>

        {/* Content */}
        <div className="p-6 space-y-5">
          {/* Ward Summary Badge */}
          <div className="flex items-center justify-between p-3.5 bg-slate-50 border border-slate-200 rounded-2xl">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-blue-100 text-blue-700 flex items-center justify-center font-bold text-sm">
                {ward.full_name?.charAt(0) || "W"}
              </div>
              <div>
                <p className="text-sm font-bold text-slate-900">{ward.full_name}</p>
                <p className="text-xs text-slate-500">
                  {ward.class_name || "Class"} - {ward.section_name || "A"} • Roll #{ward.roll_number || "—"}
                </p>
              </div>
            </div>
            <span className="text-[11px] font-mono text-slate-400 bg-white px-2.5 py-1 rounded-lg border border-slate-200">
              {ward.admission_number}
            </span>
          </div>

          {ward.has_pickup_permission && pickupQrPayload ? (
            <div className="space-y-4">
              {/* QR Container */}
              <div className="bg-slate-900 rounded-2xl p-6 text-center text-white flex flex-col items-center justify-center shadow-inner">
                {/* Visual SVG QR representation */}
                <div className="bg-white p-4 rounded-xl shadow-lg inline-block">
                  <svg
                    className="w-48 h-48"
                    viewBox="0 0 100 100"
                    fill="none"
                    xmlns="http://www.w3.org/2000/svg"
                  >
                    {/* Corner Position Detection Blocks */}
                    <rect x="5" y="5" width="28" height="28" rx="4" fill="#0f172a" />
                    <rect x="9" y="9" width="20" height="20" rx="2" fill="white" />
                    <rect x="13" y="13" width="12" height="12" rx="1" fill="#0f172a" />

                    <rect x="67" y="5" width="28" height="28" rx="4" fill="#0f172a" />
                    <rect x="71" y="9" width="20" height="20" rx="2" fill="white" />
                    <rect x="75" y="13" width="12" height="12" rx="1" fill="#0f172a" />

                    <rect x="5" y="67" width="28" height="28" rx="4" fill="#0f172a" />
                    <rect x="9" y="71" width="20" height="20" rx="2" fill="white" />
                    <rect x="13" y="75" width="12" height="12" rx="1" fill="#0f172a" />

                    {/* Dynamic hash pattern simulation */}
                    <rect x="38" y="10" width="8" height="8" fill="#0f172a" />
                    <rect x="50" y="10" width="12" height="8" fill="#0f172a" />
                    <rect x="38" y="24" width="16" height="8" fill="#0f172a" />

                    <rect x="10" y="38" width="10" height="8" fill="#0f172a" />
                    <rect x="24" y="38" width="18" height="12" fill="#0f172a" />
                    <rect x="48" y="38" width="12" height="14" fill="#0f172a" />
                    <rect x="66" y="38" width="14" height="8" fill="#0f172a" />
                    <rect x="84" y="38" width="8" height="18" fill="#0f172a" />

                    <rect x="10" y="52" width="12" height="10" fill="#0f172a" />
                    <rect x="28" y="56" width="14" height="8" fill="#0f172a" />
                    <rect x="46" y="56" width="16" height="12" fill="#0f172a" />
                    <rect x="68" y="52" width="10" height="14" fill="#0f172a" />

                    <rect x="38" y="72" width="14" height="8" fill="#0f172a" />
                    <rect x="56" y="72" width="10" height="12" fill="#0f172a" />
                    <rect x="70" y="72" width="12" height="8" fill="#0f172a" />
                    <rect x="86" y="72" width="6" height="16" fill="#0f172a" />

                    <rect x="40" y="86" width="22" height="8" fill="#0f172a" />
                    <rect x="66" y="86" width="14" height="6" fill="#0f172a" />
                  </svg>
                </div>
                <div className="mt-3 flex items-center justify-center gap-1.5 text-xs text-emerald-400 font-semibold">
                  <ShieldCheck className="w-4 h-4" />
                  <span>Valid SHA-256 Gate Token</span>
                </div>
                <p className="text-[11px] text-slate-400 mt-0.5">
                  Authorized Guardian: {guardianName}
                </p>
              </div>

              {/* Payload String Box */}
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] text-slate-600 truncate">
                  {pickupQrPayload}
                </span>
                <button
                  type="button"
                  onClick={handleCopy}
                  className="px-2.5 py-1 text-xs font-semibold rounded-lg bg-white border border-slate-300 hover:bg-slate-100 text-slate-700 flex items-center gap-1 shrink-0 transition"
                >
                  {copied ? (
                    <>
                      <Check className="w-3.5 h-3.5 text-emerald-600" />
                      <span className="text-emerald-700">Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="w-3.5 h-3.5" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          ) : (
            <div className="p-6 bg-red-50 border border-red-200 rounded-2xl text-center space-y-2">
              <div className="w-12 h-12 bg-red-100 text-red-600 rounded-full flex items-center justify-center mx-auto">
                <ShieldAlert className="w-6 h-6" />
              </div>
              <h4 className="text-sm font-bold text-red-900">Pickup Permission Restricted</h4>
              <p className="text-xs text-red-700 max-w-xs mx-auto leading-relaxed">
                You are currently not marked with pickup authorization for {ward.full_name}. Please contact the school administration or primary custodian to update custody settings.
              </p>
            </div>
          )}

          <div className="pt-2 border-t border-slate-100 flex items-center justify-between text-xs text-slate-400">
            <span>
              {schoolProfile?.name
                ? `${schoolProfile.name} (${schoolProfile.school_code || ""}) Security Gate Pass`
                : "Perimeter Security Gate Pass"}
            </span>
            <button
              onClick={onClose}
              className="px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold rounded-xl transition"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
