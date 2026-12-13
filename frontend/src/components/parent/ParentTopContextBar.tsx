"use client";

import React, { useState, useRef, useEffect } from "react";
import {
  ChevronDown,
  QrCode,
  Users,
  ShieldCheck,
  ShieldAlert,
  User,
  GraduationCap,
  Sparkles,
} from "lucide-react";
import ParentPickupQrModal, { WardInfo } from "./ParentPickupQrModal";
import type { SchoolProfile } from "@/lib/schoolBranding";

export interface ParentContextData {
  guardian: {
    id: string;
    name: string;
    email: string;
    role: string;
    must_change_password?: boolean;
  };
  school_profile?: SchoolProfile | null;
  active_ward_id: string | null;
  active_ward: WardInfo | null;
  wards: WardInfo[];
  pickup_qr_payload: string | null;
  pickup_qr_token?: string | null;
}

interface ParentTopContextBarProps {
  context: ParentContextData | null;
  onSelectWard: (studentId: string) => void;
}

export default function ParentTopContextBar({
  context,
  onSelectWard,
}: ParentTopContextBarProps) {
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [qrModalOpen, setQrModalOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  // Close dropdown on click outside
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
        setDropdownOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  if (!context) return null;

  const activeWard = context.active_ward;
  const wards = context.wards || [];
  const guardian = context.guardian;

  return (
    <header className="bg-white border-b border-slate-200 sticky top-0 z-30 px-4 py-3 sm:px-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        {/* Left: Sibling / Multi-Ward Switcher */}
        <div className="flex items-center gap-3">
          <div className="relative" ref={dropdownRef}>
            <button
              type="button"
              onClick={() => setDropdownOpen((prev) => !prev)}
              className="flex items-center gap-3 px-3.5 py-2 rounded-2xl bg-slate-50 hover:bg-slate-100 border border-slate-200 text-left transition shadow-xs cursor-pointer group"
            >
              <div className="w-9 h-9 rounded-xl bg-blue-600 text-white flex items-center justify-center font-bold text-sm shadow-xs shadow-blue-500/20">
                {activeWard?.full_name?.charAt(0) || <Users className="w-4 h-4" />}
              </div>
              <div>
                <div className="flex items-center gap-1.5">
                  <span className="text-xs font-bold text-slate-900 group-hover:text-blue-600 transition">
                    {activeWard?.full_name || "Select Ward"}
                  </span>
                  {wards.length > 1 && (
                    <span className="text-[10px] font-semibold text-blue-700 bg-blue-50 px-1.5 py-0.5 rounded-md border border-blue-200">
                      {wards.length} Wards
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-500">
                  {activeWard ? (
                    <>
                      {activeWard.class_name || "Class"} - {activeWard.section_name || "A"} • Roll #{activeWard.roll_number || "—"}
                    </>
                  ) : (
                    "No ward linked"
                  )}
                </p>
              </div>
              <ChevronDown
                className={`w-4 h-4 text-slate-400 ml-1 transition-transform ${
                  dropdownOpen ? "rotate-180" : ""
                }`}
              />
            </button>

            {/* Dropdown Menu */}
            {dropdownOpen && wards.length > 0 && (
              <div className="absolute left-0 mt-2 w-72 bg-white rounded-2xl shadow-xl border border-slate-200 py-2 z-50 animate-in fade-in zoom-in-95 duration-150">
                <div className="px-3 py-1.5 border-b border-slate-100 text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                  Linked Children ({wards.length})
                </div>
                <div className="max-h-60 overflow-y-auto py-1">
                  {wards.map((ward) => {
                    const isSelected = ward.student_id === context.active_ward_id;
                    return (
                      <button
                        key={ward.student_id}
                        type="button"
                        onClick={() => {
                          onSelectWard(ward.student_id);
                          setDropdownOpen(false);
                        }}
                        className={`w-full text-left px-3.5 py-2.5 flex items-center justify-between gap-3 transition cursor-pointer ${
                          isSelected
                            ? "bg-blue-50/80 text-blue-900 font-semibold"
                            : "hover:bg-slate-50 text-slate-700"
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          <div
                            className={`w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold ${
                              isSelected
                                ? "bg-blue-600 text-white"
                                : "bg-slate-100 text-slate-600"
                            }`}
                          >
                            {ward.full_name?.charAt(0)}
                          </div>
                          <div>
                            <p className="text-xs font-bold leading-tight">{ward.full_name}</p>
                            <p className="text-[11px] text-slate-500">
                              {ward.class_name} - {ward.section_name} (Roll #{ward.roll_number || "—"})
                            </p>
                          </div>
                        </div>
                        {isSelected && (
                          <span className="w-2 h-2 rounded-full bg-blue-600"></span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Assigned Class Teacher Pill */}
          {activeWard?.class_teacher && (
            <div className="hidden lg:flex items-center gap-2 px-3 py-1.5 bg-slate-50 rounded-xl border border-slate-200/80 text-xs text-slate-600">
              <GraduationCap className="w-3.5 h-3.5 text-slate-400" />
              <span>
                Class Teacher:{" "}
                <strong className="text-slate-800 font-medium">
                  {activeWard.class_teacher.name}
                </strong>
              </span>
            </div>
          )}
        </div>

        {/* Right: Pickup QR Gate Pass Button & Guardian info */}
        <div className="flex items-center gap-3 justify-end">
          {/* Pickup Gate Pass QR Button */}
          <button
            type="button"
            onClick={() => setQrModalOpen(true)}
            className={`flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-bold transition shadow-xs cursor-pointer ${
              activeWard?.has_pickup_permission
                ? "bg-emerald-600 hover:bg-emerald-700 text-white shadow-emerald-600/20"
                : "bg-slate-100 hover:bg-slate-200 text-slate-600 border border-slate-300"
            }`}
          >
            <QrCode className="w-4 h-4" />
            <span>Pickup Gate Pass QR</span>
            {activeWard?.has_pickup_permission ? (
              <span className="w-2 h-2 rounded-full bg-emerald-300 animate-pulse"></span>
            ) : (
              <span className="text-[10px] text-amber-600 bg-amber-50 px-1 rounded-sm border border-amber-200 font-normal">
                Restricted
              </span>
            )}
          </button>

          {/* Guardian Profile Widget */}
          <div className="flex items-center gap-2.5 pl-3 border-l border-slate-200">
            <div className="w-8 h-8 rounded-full bg-slate-800 text-white flex items-center justify-center font-bold text-xs">
              {guardian.name?.charAt(0) || <User className="w-4 h-4" />}
            </div>
            <div className="hidden sm:block text-right">
              <p className="text-xs font-bold text-slate-900 leading-tight">{guardian.name}</p>
              <p className="text-[10px] font-medium text-slate-500 capitalize">
                Guardian ({activeWard?.relationship_type || "Parent"})
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Pickup QR Modal */}
      <ParentPickupQrModal
        isOpen={qrModalOpen}
        onClose={() => setQrModalOpen(false)}
        ward={activeWard}
        guardianName={guardian.name}
        pickupQrPayload={context.pickup_qr_payload}
        schoolProfile={context.school_profile}
      />
    </header>
  );
}
