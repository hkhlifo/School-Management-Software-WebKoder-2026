"use client";

import React, { useState, useEffect } from "react";
import {
  X,
  Printer,
  QrCode,
  ShieldCheck,
  AlertTriangle,
  User,
  GraduationCap,
  Calendar,
  Phone,
  School,
  Loader2,
} from "lucide-react";
import type { SchoolProfile } from "@/lib/schoolBranding";

interface DigitalIdData {
  admission_number: string;
  full_name: string;
  date_of_birth: string | null;
  class_name: string;
  section_name: string;
  roll_number: number | null;
  session_name: string;
  school_profile?: SchoolProfile | null;
  primary_guardian: {
    full_name: string | null;
    phone: string | null;
    pickup_authorized: boolean;
  };
  verification_token: string;
}

interface StudentDigitalIdModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export default function StudentDigitalIdModal({
  isOpen,
  onClose,
}: StudentDigitalIdModalProps) {
  const [data, setData] = useState<DigitalIdData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen) {
      setLoading(true);
      setError(null);
      fetch("/api/v1/student/profile/digital-id")
        .then(async (res) => {
          if (!res.ok) throw new Error("Failed to load digital ID card");
          return res.json();
        })
        .then((json) => setData(json))
        .catch((err) => setError(err.message || "Failed to load ID card."))
        .finally(() => setLoading(false));
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handlePrint = () => {
    window.print();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/80 backdrop-blur-sm p-4 animate-in fade-in duration-200"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg bg-white rounded-3xl shadow-2xl border border-slate-200 overflow-hidden print:m-0 print:border-none print:shadow-none"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Action Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-100 bg-slate-50 print:hidden">
          <div className="flex items-center gap-2">
            <School className="w-5 h-5 text-blue-600" />
            <span className="text-sm font-bold text-slate-800">Student Digital Identity</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handlePrint}
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-700 bg-white hover:bg-slate-100 border border-slate-200 rounded-xl shadow-2xs transition"
            >
              <Printer className="w-3.5 h-3.5 text-blue-600" />
              Print Card
            </button>
            <button
              onClick={onClose}
              className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-200 transition"
              aria-label="Close"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Card Body */}
        <div className="p-6">
          {loading ? (
            <div className="py-12 flex flex-col items-center justify-center gap-3">
              <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
              <p className="text-xs font-medium text-slate-500">Generating cryptographic ID...</p>
            </div>
          ) : error || !data ? (
            <div className="py-8 text-center text-rose-600 text-sm">
              {error || "Unable to retrieve student ID card."}
            </div>
          ) : (
            <div className="bg-gradient-to-br from-slate-900 via-blue-950 to-indigo-950 text-white rounded-2xl p-6 shadow-xl relative overflow-hidden border border-slate-700">
              {/* Watermark / Background Accent */}
              <div className="absolute -right-8 -bottom-8 w-40 h-40 bg-blue-500/10 rounded-full blur-2xl pointer-events-none" />
              <div className="absolute right-4 top-4 opacity-15">
                <School className="w-24 h-24" />
              </div>

              {/* Institution Header */}
              <div className="flex items-start justify-between border-b border-white/10 pb-4">
                <div>
                  <h3 className="text-lg font-black tracking-tight text-white flex items-center gap-2">
                    {data.school_profile?.name || "Student Identity Card"}
                  </h3>
                  <p className="text-[10px] tracking-widest uppercase text-blue-300 font-semibold mt-0.5">
                    {data.school_profile?.school_code ? `${data.school_profile.school_code} • ` : ""}
                    Official Student Identity Card &bull; {data.session_name}
                  </p>
                </div>
                <div className="bg-blue-600/30 border border-blue-400/30 px-2.5 py-1 rounded-lg text-[10px] font-mono text-blue-200">
                  VERIFIED
                </div>
              </div>

              {/* Identity Content */}
              <div className="mt-5 grid grid-cols-3 gap-4 items-center">
                {/* Photo Placeholder */}
                <div className="flex flex-col items-center col-span-1">
                  <div className="w-24 h-28 bg-slate-800/80 border-2 border-white/20 rounded-xl flex items-center justify-center text-blue-300/80 shadow-inner">
                    <User className="w-12 h-12" />
                  </div>
                  <span className="text-[10px] font-mono font-bold text-amber-300 mt-2 bg-amber-400/10 px-2 py-0.5 rounded border border-amber-400/20">
                    {data.admission_number}
                  </span>
                </div>

                {/* Details */}
                <div className="col-span-2 space-y-2 text-xs">
                  <div>
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Student Name</span>
                    <span className="font-bold text-base text-white tracking-tight leading-snug">
                      {data.full_name}
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-1">
                    <div>
                      <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Class & Sec</span>
                      <span className="font-semibold text-slate-200">
                        {data.class_name} - {data.section_name}
                      </span>
                    </div>
                    <div>
                      <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Roll Number</span>
                      <span className="font-semibold text-slate-200">
                        {data.roll_number != null ? `#${data.roll_number}` : "Unassigned"}
                      </span>
                    </div>
                  </div>

                  {data.date_of_birth && (
                    <div className="pt-1">
                      <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Date of Birth</span>
                      <span className="font-semibold text-slate-300">{data.date_of_birth}</span>
                    </div>
                  )}
                </div>
              </div>

              {/* Guardian & Pickup Authorization Footer */}
              <div className="mt-5 pt-4 border-t border-white/10 grid grid-cols-2 gap-3 items-center">
                <div className="text-[11px] space-y-0.5">
                  <span className="text-[10px] uppercase tracking-wider text-slate-400 block">Primary Guardian</span>
                  <span className="font-semibold text-slate-200 block truncate">
                    {data.primary_guardian.full_name || "Not Configured"}
                  </span>
                  {data.primary_guardian.phone && (
                    <span className="text-[10px] text-slate-400 font-mono block">
                      {data.primary_guardian.phone}
                    </span>
                  )}
                </div>

                <div className="flex flex-col items-end justify-center">
                  <span className="text-[10px] uppercase tracking-wider text-slate-400 block mb-1">
                    Pickup Security
                  </span>
                  {data.primary_guardian.pickup_authorized ? (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                      <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                      Pickup Authorized
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-bold bg-amber-500/20 text-amber-300 border border-amber-500/30">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />
                      Restricted
                    </span>
                  )}
                </div>
              </div>

              {/* Micro Token Hash Verification Bar */}
              <div className="mt-4 pt-3 border-t border-white/5 flex items-center justify-between text-[9px] text-slate-400 font-mono">
                <span className="flex items-center gap-1 text-blue-300">
                  <QrCode className="w-3 h-3" /> Digital Cryptographic ID
                </span>
                <span className="truncate max-w-[200px] text-slate-500">
                  Token: {data.verification_token.slice(0, 16)}...
                </span>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
