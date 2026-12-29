"use client";

import { useState } from "react";
import Announcements from "./Announcements";
import EmailSettings from "./EmailSettings";
import EmailTemplates from "./EmailTemplates";
import ExamSchedules from "./ExamSchedules";
import Results from "./Results";
import SentEmails from "./SentEmails";
import { Alert, Options, useLoad } from "./shared";

const tabs = ["Announcements", "Exams", "Results", "Sent emails", "Settings", "Templates"] as const;

/** School communication for administrators and principals. Both use the same screen and the same API. */
export default function SchoolCommunications() {
  const [tab, setTab] = useState<(typeof tabs)[number]>("Announcements");
  const { data: options, error } = useLoad<Options>("/options");
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900">School communication</h1>
      <nav aria-label="School communication" className="flex flex-wrap gap-1 border-b border-slate-200">
        {tabs.map((name) => (
          <button key={name} type="button" onClick={() => setTab(name)} aria-current={tab === name ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === name ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-600 hover:text-slate-900"}`}>
            {name}
          </button>
        ))}
      </nav>
      <Alert error={error} />
      {tab === "Announcements" && <Announcements options={options} />}
      {tab === "Exams" && <ExamSchedules options={options} />}
      {tab === "Results" && <Results options={options} />}
      {tab === "Sent emails" && <SentEmails />}
      {tab === "Settings" && <EmailSettings />}
      {tab === "Templates" && <EmailTemplates />}
    </div>
  );
}
