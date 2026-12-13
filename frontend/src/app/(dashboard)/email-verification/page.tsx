"use client";

import { useCallback, useEffect, useRef, useState } from "react";

type Coverage = {
  total_guardians: number;
  already_verified: number;
  eligible_for_invitation: number;
  existing_pending_invitation: number;
  invalid_email: number;
  missing_email: number;
  restricted_or_inactive: number;
};

type BulkJob = {
  id: string;
  status: string;
  eligible_count: number;
  invited_count: number;
  skipped_count: number;
  deferred_count: number;
  next_cursor: string | null;
};

const bulkUrl = "/api/v1/email-verification/bulk";

async function readResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : body?.detail?.message;
    throw new Error(detail || "Unable to complete the request. Try again shortly.");
  }
  return response.json();
}

function postBulk(route: string, body: Record<string, unknown>) {
  return fetch(`${bulkUrl}/${route}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
}

export default function EmailVerificationDashboard() {
  const [coverage, setCoverage] = useState<Coverage>();
  const [jobs, setJobs] = useState<BulkJob[]>([]);
  const [busy, setBusy] = useState(true);
  const [review, setReview] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const pendingKeys = useRef(new Map<string, string>());

  const refresh = useCallback(async () => {
    const [counts, recentJobs] = await Promise.all([
      postBulk("dry-run", { unverified_only: true }).then(readResponse<Coverage>),
      fetch(`${bulkUrl}/jobs`, { cache: "no-store" }).then(readResponse<BulkJob[]>),
    ]);
    setCoverage(counts);
    setJobs(recentJobs);
  }, []);

  const reload = useCallback(async () => {
    setBusy(true);
    setError("");
    setReview(false);
    try {
      await refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }, [refresh]);

  useEffect(() => { void reload(); }, [reload]);

  async function queue(job?: BulkJob) {
    setBusy(true);
    setReview(false);
    setError("");
    setNotice("");
    const action = job ? `${job.id}:${job.next_cursor ?? ""}` : "new";
    const key = pendingKeys.current.get(action) ?? crypto.randomUUID();
    pendingKeys.current.set(action, key);
    try {
      await postBulk("confirm", {
        idempotency_key: key,
        bulk_job_id: job?.id,
        cursor_guardian_profile_id: job?.next_cursor,
        unverified_only: true,
      }).then(readResponse);
      pendingKeys.current.delete(action);
      setNotice("Batch processed. Check bulk jobs for queued and deferred counts.");
      await refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const tiles = coverage ? [
    ["Verified", coverage.already_verified],
    ["Unverified", coverage.total_guardians - coverage.already_verified],
    ["Pending invitation", coverage.existing_pending_invitation],
    ["Invalid email", coverage.invalid_email],
    ["Missing email", coverage.missing_email],
    ["Restricted or inactive", coverage.restricted_or_inactive],
  ] as const : [];

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold text-slate-900">Email verification</h1>
        <button type="button" disabled={busy} onClick={reload}
          className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium disabled:opacity-50">
          Refresh
        </button>
      </header>
      {busy && <p role="status" className="text-sm text-slate-600">Reading verification data…</p>}
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      {notice && <p role="status" className="text-sm text-slate-700">{notice}</p>}
      {coverage && (
        <>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
            {tiles.map(([label, value]) => (
              <div key={label} className="rounded-xl border border-slate-200 bg-white p-4">
                <dt className="text-sm text-slate-600">{label}</dt>
                <dd className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</dd>
              </div>
            ))}
          </dl>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="font-semibold text-slate-900">Bulk invitation dry run</h2>
            <p className="my-3 text-sm text-slate-600">
              {coverage.eligible_for_invitation} guardian contacts are eligible for a verification invitation.
            </p>
            {review ? (
              <div className="flex flex-wrap items-center gap-3">
                <button type="button" disabled={busy} onClick={() => queue()}
                  className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                  Confirm and queue invitations
                </button>
                <button type="button" onClick={() => setReview(false)} className="px-2 py-2 text-sm">Cancel</button>
              </div>
            ) : (
              <button type="button" disabled={busy || coverage.eligible_for_invitation === 0}
                onClick={() => setReview(true)}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                Review invitations
              </button>
            )}
          </section>
        </>
      )}
      {coverage && (
        <section className="overflow-x-auto rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="mb-3 font-semibold text-slate-900">Recent bulk jobs</h2>
          {jobs.length === 0 ? <p className="text-sm text-slate-600">No bulk jobs yet.</p> : (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-slate-600">
                <tr>
                  {["Job", "Status", "Eligible", "Queued", "Skipped", "Deferred", "Actions"].map((label) => (
                    <th key={label} scope="col" className="p-2 font-medium">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className="border-b border-slate-100">
                    <td className="whitespace-nowrap p-2 font-mono text-xs">{job.id}</td>
                    <td className="p-2">{job.status === "PROCESSING" && job.deferred_count && !job.next_cursor
                      ? "Waiting for quota" : job.status.toLowerCase()}</td>
                    <td className="p-2">{job.eligible_count}</td>
                    <td className="p-2">{job.invited_count}</td>
                    <td className="p-2">{job.skipped_count}</td>
                    <td className="p-2">{job.deferred_count}</td>
                    <td className="p-2">
                      {job.status === "PROCESSING" && (
                        <button type="button" disabled={busy} onClick={() => queue(job)}
                          className="whitespace-nowrap rounded border border-slate-300 px-2 py-1 disabled:opacity-50">
                          {job.next_cursor ? "Run next batch" : "Resume job"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}
