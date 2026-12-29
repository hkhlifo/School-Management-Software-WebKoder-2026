"use client";

import { useState } from "react";
import {
  Alert, Badge, EmailCounts, EmailSummary, Options, buttonClass, call, currentYear, dateTime, inputClass, labelClass,
  useAction, useLoad,
} from "./shared";

type Result = {
  academic_year_id: string;
  section_id: string;
  term_name: string;
  class_name: string;
  section_name: string;
  students: number;
  subjects: number;
  publication_id: string | null;
  status: "NOT_PUBLISHED" | "PUBLISHED" | "WITHDRAWN";
  published_at: string | null;
  emails: EmailCounts | null;
};

export default function Results({ options }: { options?: Options }) {
  const [chosen, setChosen] = useState<string>();
  const yearId = chosen ?? currentYear(options)?.id;
  const { data, error, reload } = useLoad<Result[]>(yearId ? `/results?academic_year_id=${encodeURIComponent(yearId)}` : null);
  const { busy, message, run } = useAction(reload);

  function publish(row: Result) {
    if (!window.confirm(`Tell parents that ${row.class_name} ${row.section_name} results for ${row.term_name} are ready?`)) return;
    const { academic_year_id, section_id, term_name } = row;
    void run(
      () => call("/results/publish", "POST", { academic_year_id, section_id, term_name }),
      "Results published. Parents are told in about 10 minutes.",
    );
  }

  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600">
        Publishing emails parents that results are ready. Marks are never in the email. Parents sign in to see them.
      </p>
      <label className={`${labelClass} max-w-xs`}>Academic year
        <select className={inputClass} value={yearId ?? ""} onChange={(e) => setChosen(e.target.value)}>
          {options?.years.map((year) => <option key={year.id} value={year.id}>{year.name}</option>)}
        </select>
      </label>
      <Alert message={message} error={error} />
      {data?.length === 0 && <p className="text-sm text-slate-600">No marks are recorded for this year.</p>}
      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-600">
              <tr>{["Class", "Term", "Marks recorded", "Status", ""].map((heading) => <th key={heading} className="px-4 py-3 font-medium">{heading}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-slate-800">
              {data.map((row) => (
                <tr key={`${row.section_id}-${row.term_name}`}>
                  <td className="px-4 py-3">{row.class_name} {row.section_name}</td>
                  <td className="px-4 py-3">{row.term_name}</td>
                  <td className="px-4 py-3">{row.students} students, {row.subjects} subjects</td>
                  <td className="px-4 py-3">
                    <Badge status={row.status} />
                    {row.published_at && <p className="mt-1 text-xs text-slate-600">{dateTime(row.published_at)} · <EmailSummary emails={row.emails} /></p>}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {row.status === "PUBLISHED" ? (
                      <button type="button" disabled={busy} className={buttonClass}
                        onClick={() => window.confirm("Withdraw these results? Unsent emails stop. You can publish again after corrections.")
                          && run(() => call(`/results/${row.publication_id}/withdraw`, "POST"), "Results withdrawn.")}>
                        Withdraw
                      </button>
                    ) : (
                      <button type="button" disabled={busy} className={buttonClass} onClick={() => publish(row)}>Publish</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
