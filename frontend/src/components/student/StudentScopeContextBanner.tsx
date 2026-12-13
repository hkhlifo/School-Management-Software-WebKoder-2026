"use client";

import React, { useState } from "react";
import {
  IdCard,
  User,
  GraduationCap,
  Calendar,
  Sparkles,
  KeyRound,
  LogOut,
  AlertCircle,
} from "lucide-react";
import StudentDigitalIdModal from "./StudentDigitalIdModal";
import StudentFirstLoginPasswordModal from "./StudentFirstLoginPasswordModal";
import type { SchoolProfile } from "@/lib/schoolBranding";

export interface StudentContextData {
  user_id: string;
  student_id: string;
  admission_number: string;
  full_name: string;
  email: string;
  must_change_password: boolean;
  roll_number: number | null;
  account_status: string;
  school_profile?: SchoolProfile | null;
  active_session: {
    session_id: string;
    session_name: string;
    is_current: boolean;
  };
  historical_enrollments: Array<{
    session_id: string;
    session_name: string;
    class_id: string;
    class_name: string;
    section_id: string;
    section_name: string;
    enrollment_status: string;
  }>;
  placement: {
    class_id: string;
    class_name: string;
    section_id: string;
    section_name: string;
    inherited_subjects_count: number;
    class_teacher: {
      teacher_id: string | null;
      full_name: string | null;
      email: string | null;
    };
  };
}

interface StudentScopeContextBannerProps {
  context: StudentContextData | null;
  onRefresh: () => void;
}

export default function StudentScopeContextBanner({
  context,
  onRefresh,
}: StudentScopeContextBannerProps) {
  const [isDigitalIdOpen, setIsDigitalIdOpen] = useState(false);
  const [isPasswordModalOpen, setIsPasswordModalOpen] = useState(false);
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const handleLogout = async () => {
    setIsLoggingOut(true);
    try {
      await fetch("/api/v1/student/auth/logout", { method: "POST" });
    } catch (err) {
      console.error("Logout error", err);
    } finally {
      window.location.href = "/login";
    }
  };

  if (!context) {
    return (
      <header className="bg-white border-b border-slate-200 px-6 py-4 shadow-2xs">
        <div className="flex items-center justify-between">
          <div className="animate-pulse flex items-center gap-3">
            <div className="w-10 h-10 bg-slate-200 rounded-full" />
            <div className="space-y-1.5">
              <div className="w-32 h-4 bg-slate-200 rounded" />
              <div className="w-48 h-3 bg-slate-100 rounded" />
            </div>
          </div>
        </div>
      </header>
    );
  }

  const {
    full_name,
    admission_number,
    roll_number,
    active_session,
    placement,
  } = context;

  const classTeacherName = placement?.class_teacher?.full_name ?? "Pending Allocation";

  return (
    <>
      <header className="bg-white border-b border-slate-200/90 shadow-2xs sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3.5">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
            {/* Left: Student Identity */}
            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-600 flex items-center justify-center text-white font-bold shadow-md shadow-blue-500/20 shrink-0">
                <User className="w-6 h-6" />
              </div>
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h1 className="text-base font-bold text-slate-900 tracking-tight">
                    {full_name || "Student"}
                  </h1>
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-mono font-bold bg-blue-50 text-blue-700 border border-blue-200">
                    {admission_number}
                  </span>
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200">
                    <Calendar className="w-3 h-3 mr-1 text-indigo-500" />
                    {active_session?.session_name || "2026-2027"}
                  </span>
                </div>
                <div className="flex items-center gap-3 text-xs text-slate-500 mt-1 flex-wrap">
                  <span className="font-medium text-slate-700 flex items-center gap-1">
                    <GraduationCap className="w-3.5 h-3.5 text-blue-600" />
                    {placement?.class_name ? `${placement.class_name} - ${placement.section_name}` : "Placement Pending"}
                  </span>
                  <span className="text-slate-300">&bull;</span>
                  <span>
                    Roll No: <strong className="text-slate-700 font-semibold">{roll_number != null ? `#${roll_number}` : "Unassigned"}</strong>
                  </span>
                  <span className="text-slate-300">&bull;</span>
                  <span className={placement?.class_teacher?.full_name ? "text-slate-600" : "text-amber-600 font-medium"}>
                    Class Teacher: <strong>{classTeacherName}</strong>
                  </span>
                </div>
              </div>
            </div>

            {/* Right: Actions */}
            <div className="flex items-center gap-2 self-end lg:self-center">
              <button
                onClick={() => setIsDigitalIdOpen(true)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-xl transition shadow-2xs"
              >
                <IdCard className="w-4 h-4 text-blue-600" />
                <span>Digital ID Card</span>
              </button>

              <button
                onClick={() => setIsPasswordModalOpen(true)}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-slate-700 bg-slate-50 hover:bg-slate-100 border border-slate-200 rounded-xl transition"
                title="Change Account Password"
              >
                <KeyRound className="w-3.5 h-3.5 text-slate-500" />
                <span className="hidden sm:inline">Change Password</span>
              </button>

              <button
                onClick={handleLogout}
                disabled={isLoggingOut}
                className="p-2 text-slate-400 hover:text-rose-600 rounded-xl hover:bg-rose-50 border border-transparent hover:border-rose-100 transition"
                title="Log Out"
                aria-label="Log Out"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Digital ID Modal */}
      <StudentDigitalIdModal
        isOpen={isDigitalIdOpen}
        onClose={() => setIsDigitalIdOpen(false)}
      />

      {/* Self-service change password modal */}
      <StudentFirstLoginPasswordModal
        isOpen={isPasswordModalOpen}
        isForced={false}
        onClose={() => setIsPasswordModalOpen(false)}
        onSuccess={() => {
          setIsPasswordModalOpen(false);
          onRefresh();
        }}
      />
    </>
  );
}
