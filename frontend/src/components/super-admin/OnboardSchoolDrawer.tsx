"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, Building2, Loader2, ShieldCheck, X } from "lucide-react";
import {
  superAdminFetch,
  type SubscriptionPlan,
  type TenantOnboardRequest,
  type TenantOnboardResponse,
  formatInr,
} from "@/lib/superAdminApi";

interface OnboardSchoolDrawerProps {
  isOpen: boolean;
  plans: SubscriptionPlan[];
  onClose: () => void;
  onOnboarded: (result: TenantOnboardResponse) => void;
}

function deriveSlug(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
}

export default function OnboardSchoolDrawer({
  isOpen,
  plans,
  onClose,
  onOnboarded,
}: OnboardSchoolDrawerProps) {
  const [name, setName] = useState("");
  const [schoolCode, setSchoolCode] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [affiliationBoard, setAffiliationBoard] = useState("CBSE");
  const [affiliationNumber, setAffiliationNumber] = useState("");
  const [udiseCode, setUdiseCode] = useState("");
  const [addressLine, setAddressLine] = useState("");
  const [city, setCity] = useState("");
  const [stateName, setStateName] = useState("Karnataka");
  const [pincode, setPincode] = useState("");
  const [schoolPan, setSchoolPan] = useState("");
  const [section80c, setSection80c] = useState("");
  const [admissionSeqPrefix, setAdmissionSeqPrefix] = useState("ADM");
  const [receiptSeqPrefix, setReceiptSeqPrefix] = useState("RCP");
  const [selectedPlanId, setSelectedPlanId] = useState("");
  const [expiryDate, setExpiryDate] = useState(() => {
    const d = new Date();
    d.setFullYear(d.getFullYear() + 1);
    return d.toISOString().slice(0, 10);
  });
  const [adminName, setAdminName] = useState("");
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPhone, setAdminPhone] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (isOpen && plans.length > 0 && !selectedPlanId) {
      const preferred = plans.find((p) => p.is_active) || plans[0];
      setSelectedPlanId(preferred.id);
    }
  }, [isOpen, plans, selectedPlanId]);

  useEffect(() => {
    if (!slugTouched) {
      setSlug(deriveSlug(name));
    }
  }, [name, slugTouched]);

  if (!isOpen) return null;

  const resetForm = () => {
    setName("");
    setSchoolCode("");
    setSlug("");
    setSlugTouched(false);
    setAffiliationBoard("CBSE");
    setAffiliationNumber("");
    setUdiseCode("");
    setAddressLine("");
    setCity("");
    setStateName("Karnataka");
    setPincode("");
    setSchoolPan("");
    setSection80c("");
    setAdmissionSeqPrefix("ADM");
    setReceiptSeqPrefix("RCP");
    setAdminName("");
    setAdminEmail("");
    setAdminPhone("");
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);

    try {
      const todayMs = Date.now();
      const targetMs = expiryDate ? new Date(`${expiryDate}T00:00:00Z`).getTime() : todayMs;
      const computedDays = Math.max(1, Math.min(3650, Math.round((targetMs - todayMs) / 86400000) || 365));

      const payload: TenantOnboardRequest = {
        name: name.trim(),
        school_code: schoolCode.trim().toUpperCase(),
        slug: slug.trim() || undefined,
        plan_id: selectedPlanId || undefined,
        affiliation_board: affiliationBoard.trim() || "CBSE",
        affiliation_number: affiliationNumber.trim() || undefined,
        udise_code: udiseCode.trim() || undefined,
        address_line: addressLine.trim() || undefined,
        city: city.trim() || undefined,
        state: stateName.trim() || undefined,
        pincode: pincode.trim() || undefined,
        school_pan: schoolPan.trim().toUpperCase() || undefined,
        section_80c_registration_no: section80c.trim() || undefined,
        admission_seq_prefix: admissionSeqPrefix.trim().toUpperCase() || "ADM",
        receipt_seq_prefix: receiptSeqPrefix.trim().toUpperCase() || "RCP",
        subscription_days: computedDays,
        admin_name: adminName.trim() || undefined,
        admin_email: adminEmail.trim().toLowerCase(),
        admin_phone: adminPhone.trim() || undefined,
      };

      const res = await superAdminFetch<TenantOnboardResponse>("/tenants/onboard", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      resetForm();
      onOnboarded(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to onboard school.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/50 backdrop-blur-xs">
      <div className="w-full max-w-2xl bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col">
        {/* Drawer Header */}
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between bg-slate-50">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-indigo-600 text-white">
              <Building2 className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-slate-900">Onboard New School • WebKoder School ERP Software</h2>
              <p className="text-xs text-slate-500">
                Provisions isolated tenant on WebKoder platform (webkoder.in), initial School Admin, and subjects.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 transition-colors cursor-pointer"
            aria-label="Close onboarding drawer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-6 space-y-6">
          {error && (
            <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {/* Institutional Identity */}
          <section className="space-y-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100 pb-1.5">
              1. School Identity & Compliance
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  School Name *
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Enter school name"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  School Code *
                </label>
                <input
                  type="text"
                  required
                  value={schoolCode}
                  onChange={(e) => setSchoolCode(e.target.value.toUpperCase())}
                  placeholder="e.g. SCH-001"
                  className="w-full px-3 py-2 text-sm font-mono uppercase rounded-xl border border-slate-200 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  URL Slug
                </label>
                <input
                  type="text"
                  value={slug}
                  onChange={(e) => {
                    setSlugTouched(true);
                    setSlug(e.target.value.toLowerCase());
                  }}
                  placeholder="delhi-public-academy"
                  className="w-full px-3 py-2 text-sm font-mono rounded-xl border border-slate-200 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Affiliation Board
                </label>
                <select
                  value={affiliationBoard}
                  onChange={(e) => setAffiliationBoard(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white focus:border-indigo-500 outline-none"
                >
                  <option value="CBSE">CBSE</option>
                  <option value="ICSE">ICSE</option>
                  <option value="STATE">State Board</option>
                  <option value="IB">IB</option>
                  <option value="IGCSE">IGCSE</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  UDISE+ Code
                </label>
                <input
                  type="text"
                  value={udiseCode}
                  onChange={(e) => setUdiseCode(e.target.value)}
                  placeholder="29200100101"
                  className="w-full px-3 py-2 text-sm font-mono rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Affiliation No.
                </label>
                <input
                  type="text"
                  value={affiliationNumber}
                  onChange={(e) => setAffiliationNumber(e.target.value)}
                  placeholder="8300142"
                  className="w-full px-3 py-2 text-sm font-mono rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Admission Prefix
                  </label>
                  <input
                    type="text"
                    value={admissionSeqPrefix}
                    onChange={(e) => setAdmissionSeqPrefix(e.target.value.toUpperCase())}
                    maxLength={12}
                    className="w-full px-3 py-2 text-sm font-mono uppercase rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Receipt Prefix
                  </label>
                  <input
                    type="text"
                    value={receiptSeqPrefix}
                    onChange={(e) => setReceiptSeqPrefix(e.target.value.toUpperCase())}
                    maxLength={12}
                    className="w-full px-3 py-2 text-sm font-mono uppercase rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                  />
                </div>
              </div>
            </div>
          </section>

          {/* Address & Tax */}
          <section className="space-y-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100 pb-1.5">
              2. Campus Address & Tax / 80C Metadata
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Address Line
                </label>
                <input
                  type="text"
                  value={addressLine}
                  onChange={(e) => setAddressLine(e.target.value)}
                  placeholder="12 Institutional Campus Road"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">City</label>
                <input
                  type="text"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  placeholder="Bengaluru"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">State</label>
                  <input
                    type="text"
                    value={stateName}
                    onChange={(e) => setStateName(e.target.value)}
                    className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Pincode</label>
                  <input
                    type="text"
                    value={pincode}
                    onChange={(e) => setPincode(e.target.value)}
                    placeholder="560001"
                    className="w-full px-3 py-2 text-sm font-mono rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">School PAN</label>
                <input
                  type="text"
                  value={schoolPan}
                  onChange={(e) => setSchoolPan(e.target.value.toUpperCase())}
                  placeholder="AAATE1234F"
                  className="w-full px-3 py-2 text-sm font-mono uppercase rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Section 80C Registration No.
                </label>
                <input
                  type="text"
                  value={section80c}
                  onChange={(e) => setSection80c(e.target.value)}
                  placeholder="80C/BLR/2026/01"
                  className="w-full px-3 py-2 text-sm font-mono rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
            </div>
          </section>

          {/* Subscription Plan & Admin Handover */}
          <section className="space-y-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 border-b border-slate-100 pb-1.5">
              3. Subscription Plan & Initial Admin
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Subscription Tier *
                </label>
                <select
                  required
                  value={selectedPlanId}
                  onChange={(e) => setSelectedPlanId(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 bg-white focus:border-indigo-500 outline-none"
                >
                  {plans.length === 0 && <option value="">No active plans configured</option>}
                  {plans.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.code}) — {formatInr(p.annual_price_inr)}/yr · {p.max_students} students
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Subscription Expiry Date *
                </label>
                <input
                  type="date"
                  required
                  value={expiryDate}
                  onChange={(e) => setExpiryDate(e.target.value)}
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Initial Admin Name
                </label>
                <input
                  type="text"
                  value={adminName}
                  onChange={(e) => setAdminName(e.target.value)}
                  placeholder="Vikram Nair"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Initial Admin Email *
                </label>
                <input
                  type="email"
                  required
                  value={adminEmail}
                  onChange={(e) => setAdminEmail(e.target.value)}
                  placeholder="admin@school.edu.in"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Admin / School Phone
                </label>
                <input
                  type="text"
                  value={adminPhone}
                  onChange={(e) => setAdminPhone(e.target.value)}
                  placeholder="+91-9800000000"
                  className="w-full px-3 py-2 text-sm rounded-xl border border-slate-200 focus:border-indigo-500 outline-none"
                />
              </div>
            </div>
          </section>

          {/* Footer Actions inside form */}
          <div className="pt-4 border-t border-slate-200 flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 rounded-xl border border-slate-200 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:bg-indigo-400 text-white text-sm font-semibold flex items-center gap-2 cursor-pointer"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Provisioning Tenant...</span>
                </>
              ) : (
                <>
                  <ShieldCheck className="w-4 h-4" />
                  <span>Onboard School & Generate Credentials</span>
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
