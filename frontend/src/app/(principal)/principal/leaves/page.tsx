"use client";

import React, { useState, useEffect } from "react";
import {
  FileText,
  CheckCircle,
  XCircle,
  Clock,
  User,
  Calendar,
  AlertCircle,
  Search,
  Filter,
} from "lucide-react";

export default function PrincipalLeavesPage() {
  const [requests, setRequests] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [filterStatus, setFilterStatus] = useState("ALL");
  const [reviewModalOpen, setReviewModalOpen] = useState(false);
  const [activeRequest, setActiveRequest] = useState<any>(null);
  const [reviewerRemarks, setReviewerRemarks] = useState("");
  const [processing, setProcessing] = useState(false);

  useEffect(() => {
    fetchRequests();
  }, [filterStatus]);

  async function fetchRequests() {
    setLoading(true);
    try {
      const url =
        filterStatus === "ALL"
          ? "/api/v1/principal/leaves/requests"
          : `/api/v1/principal/leaves/requests?status=${filterStatus}`;
      const res = await fetch(url);
      const data = await res.json();
      if (data.status === "success") {
        setRequests(data.data.requests || []);
      }
    } catch (e) {
      console.error("Failed to load requests", e);
    } finally {
      setLoading(false);
    }
  }

  async function handleReview(status: "APPROVED" | "REJECTED") {
    if (!activeRequest) return;
    setProcessing(true);
    try {
      const res = await fetch(`/api/v1/principal/leaves/requests/${activeRequest.id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status,
          reviewer_remarks: reviewerRemarks,
        }),
      });
      const data = await res.json();
      if (data.status === "success") {
        setReviewModalOpen(false);
        setActiveRequest(null);
        setReviewerRemarks("");
        fetchRequests();
      } else {
        alert(data.detail || "Failed to process request");
      }
    } catch (e) {
      alert("Error submitting review");
    } finally {
      setProcessing(false);
    }
  }

  return (
    <div className="p-6 md:p-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b pb-5">
        <div>
          <h1 className="text-2xl font-black text-slate-800 flex items-center gap-2">
            <FileText className="w-6 h-6 text-indigo-600" />
            Staff Leave Administration
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Review teacher leave applications, approve/reject requisitions, and maintain school-wide quota
          </p>
        </div>

        {/* Filters */}
        <div className="flex items-center gap-2">
          {["ALL", "PENDING", "APPROVED", "REJECTED"].map((st) => (
            <button
              key={st}
              onClick={() => setFilterStatus(st)}
              className={`px-3 py-1.5 text-xs font-bold rounded-xl transition-all ${
                filterStatus === st
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {/* Requests Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        {loading ? (
          <div className="py-16 text-center text-slate-400 text-xs">Loading leave requests...</div>
        ) : requests.length === 0 ? (
          <div className="py-16 text-center text-slate-400 text-xs">
            No staff leave applications found matching filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 font-bold border-b border-slate-200">
                <tr>
                  <th className="p-4">Teacher / Staff</th>
                  <th className="p-4">Leave Type</th>
                  <th className="p-4">Duration</th>
                  <th className="p-4">Reason</th>
                  <th className="p-4">Status</th>
                  <th className="p-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {requests.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="p-4">
                      <div className="font-bold text-slate-800">{r.staff_name}</div>
                      <div className="text-[10px] text-slate-400">{r.email}</div>
                    </td>
                    <td className="p-4">
                      <span className="px-2 py-0.5 rounded font-black text-[10px] bg-slate-100 text-slate-700">
                        {r.leave_type}
                      </span>
                    </td>
                    <td className="p-4">
                      <div className="text-slate-700 font-semibold">
                        {r.start_date} to {r.end_date}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        Applied: {new Date(r.created_at).toLocaleDateString()}
                      </div>
                    </td>
                    <td className="p-4 max-w-xs truncate text-slate-600 font-medium">
                      {r.reason}
                    </td>
                    <td className="p-4">
                      <span
                        className={`px-2.5 py-1 rounded-full text-[10px] font-bold ${
                          r.status === "APPROVED"
                            ? "bg-emerald-100 text-emerald-800"
                            : r.status === "REJECTED"
                            ? "bg-red-100 text-red-800"
                            : "bg-amber-100 text-amber-800 animate-pulse"
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                    <td className="p-4 text-right">
                      {r.status === "PENDING" ? (
                        <button
                          onClick={() => {
                            setActiveRequest(r);
                            setReviewModalOpen(true);
                          }}
                          className="px-3 py-1.5 bg-indigo-50 hover:bg-indigo-100 text-indigo-700 font-bold rounded-lg transition-colors"
                        >
                          Review
                        </button>
                      ) : (
                        <span className="text-[11px] text-slate-400 font-semibold">
                          {r.reviewer_remarks || "Processed"}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Review Modal */}
      {reviewModalOpen && activeRequest && (
        <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-xs z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-3xl max-w-md w-full p-6 shadow-2xl border border-slate-200">
            <h3 className="text-lg font-black text-slate-800 mb-1">
              Review Leave Requisition
            </h3>
            <p className="text-xs text-slate-500 mb-4">
              Applicant: <span className="font-bold text-slate-700">{activeRequest.staff_name}</span>
            </p>

            <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1 mb-4">
              <div>
                <span className="text-slate-500">Dates:</span>{" "}
                <span className="font-bold text-slate-800">
                  {activeRequest.start_date} to {activeRequest.end_date}
                </span>
              </div>
              <div>
                <span className="text-slate-500">Reason:</span>{" "}
                <span className="text-slate-700">{activeRequest.reason}</span>
              </div>
            </div>

            <div className="mb-4">
              <label className="text-xs font-bold text-slate-700 block mb-1">
                Principal Remarks (Optional)
              </label>
              <textarea
                rows={2}
                value={reviewerRemarks}
                onChange={(e) => setReviewerRemarks(e.target.value)}
                placeholder="e.g. Approved. Substitute assigned."
                className="w-full text-xs p-2.5 border rounded-xl bg-slate-50"
              />
            </div>

            <div className="flex gap-3">
              <button
                disabled={processing}
                onClick={() => handleReview("APPROVED")}
                className="flex-1 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs rounded-xl shadow-xs transition-colors"
              >
                Approve & Deduct Quota
              </button>
              <button
                disabled={processing}
                onClick={() => handleReview("REJECTED")}
                className="flex-1 py-2.5 bg-red-600 hover:bg-red-700 text-white font-bold text-xs rounded-xl shadow-xs transition-colors"
              >
                Reject
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
