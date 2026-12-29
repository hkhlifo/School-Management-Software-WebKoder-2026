"use client";

import { FormEvent, useState } from "react";
import {
  Alert, Badge, EmailCounts, EmailSummary, Options, buttonClass, call, currentYear, inputClass, labelClass, panelClass,
  primaryClass, useAction, useLoad,
} from "./shared";

type Paper = { subject_id: string; exam_date: string; start_time: string; end_time: string; room: string | null };
type Exam = {
  id: string;
  academic_year_id: string;
  class_id: string;
  section_id: string | null;
  title: string;
  instructions: string | null;
  status: "DRAFT" | "PUBLISHED" | "CANCELLED";
  papers: Paper[];
  emails: EmailCounts;
};
type Form = Omit<Exam, "id" | "status" | "emails"> & { id?: string; published?: boolean };

const emptyPaper: Paper = { subject_id: "", exam_date: "", start_time: "09:00", end_time: "12:00", room: "" };
const emptyForm = (yearId = ""): Form => ({
  academic_year_id: yearId, class_id: "", section_id: null, title: "", instructions: "", papers: [emptyPaper],
});

export default function ExamSchedules({ options }: { options?: Options }) {
  const { data, error, reload } = useLoad<Exam[]>("/exam-schedules");
  const { busy, message, run } = useAction(reload);
  const [form, setForm] = useState<Form>();
  const name = (list: { id: string; name: string }[] | undefined, id: string | null) =>
    list?.find((item) => item.id === id)?.name ?? "";
  const year = options?.years.find((item) => item.id === form?.academic_year_id);
  const subjects = options?.subjects.filter((item) => !item.class_id || item.class_id === form?.class_id) ?? [];

  function setPaper(index: number, change: Partial<Paper>) {
    if (form) setForm({ ...form, papers: form.papers.map((paper, i) => (i === index ? { ...paper, ...change } : paper)) });
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    const { id, published, academic_year_id, class_id, section_id, title, instructions, papers } = form;
    const body = { academic_year_id, class_id, section_id, title, instructions, papers };
    const saved = await run(
      () => call<Exam>(id ? `/exam-schedules/${id}` : "/exam-schedules", id ? "PUT" : "POST", body),
      published ? "Schedule updated. Parents get one email about the change in about 10 minutes." : "Draft saved. Publish it to tell parents.",
    );
    if (saved) setForm(undefined);
  }

  function act(exam: Exam, action: "publish" | "cancel", question: string, done: string) {
    if (window.confirm(question)) void run(() => call(`/exam-schedules/${exam.id}/${action}`, "POST"), done);
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">Parents are told only after you publish. Changes made within 10 minutes go out as one email.</p>
        {!form && (
          <button type="button" className={primaryClass} onClick={() => setForm(emptyForm(currentYear(options)?.id))}>
            New exam schedule
          </button>
        )}
      </div>
      <Alert message={message} error={error} />

      {form && (
        <form onSubmit={save} className={`${panelClass} space-y-4`}>
          <h2 className="font-semibold text-slate-900">{form.id ? "Edit exam schedule" : "New exam schedule"}</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            <label className={labelClass}>Academic year
              <select required disabled={form.published} className={inputClass} value={form.academic_year_id}
                onChange={(e) => setForm({ ...form, academic_year_id: e.target.value, section_id: null })}>
                <option value="">Choose</option>
                {options?.years.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
            <label className={labelClass}>Class
              <select required disabled={form.published} className={inputClass} value={form.class_id}
                onChange={(e) => setForm({
                  ...form, class_id: e.target.value, section_id: null,
                  papers: form.papers.map((paper) => ({ ...paper, subject_id: "" })),
                })}>
                <option value="">Choose</option>
                {options?.classes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
            <label className={labelClass}>Section
              <select disabled={form.published} className={inputClass} value={form.section_id ?? ""}
                onChange={(e) => setForm({ ...form, section_id: e.target.value || null })}>
                <option value="">All sections</option>
                {options?.sections
                  .filter((item) => item.class_id === form.class_id && item.academic_year_id === form.academic_year_id)
                  .map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
          </div>
          <label className={labelClass}>Title
            <input required maxLength={150} placeholder="Half-yearly examination" className={inputClass} value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </label>
          <label className={labelClass}>Instructions (optional)
            <textarea maxLength={2000} rows={3} className={inputClass} value={form.instructions ?? ""}
              onChange={(e) => setForm({ ...form, instructions: e.target.value })} />
          </label>
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium text-slate-700">Papers</legend>
            {form.papers.map((paper, index) => (
              <div key={index} className="grid items-end gap-2 sm:grid-cols-[2fr_1.3fr_1fr_1fr_1fr_auto]">
                <select required aria-label="Subject" className={inputClass} value={paper.subject_id}
                  onChange={(e) => setPaper(index, { subject_id: e.target.value })}>
                  <option value="">Subject</option>
                  {subjects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
                <input required type="date" aria-label="Date" className={inputClass} value={paper.exam_date}
                  min={year?.start_date} max={year?.end_date} onChange={(e) => setPaper(index, { exam_date: e.target.value })} />
                <input required type="time" aria-label="Start time" className={inputClass} value={paper.start_time}
                  onChange={(e) => setPaper(index, { start_time: e.target.value.slice(0, 5) })} />
                <input required type="time" aria-label="End time" className={inputClass} value={paper.end_time}
                  onChange={(e) => setPaper(index, { end_time: e.target.value.slice(0, 5) })} />
                <input maxLength={50} placeholder="Room" aria-label="Room" className={inputClass} value={paper.room ?? ""}
                  onChange={(e) => setPaper(index, { room: e.target.value })} />
                <button type="button" className={buttonClass} disabled={form.papers.length === 1}
                  onClick={() => setForm({ ...form, papers: form.papers.filter((_, i) => i !== index) })}>
                  Remove
                </button>
              </div>
            ))}
            <button type="button" className={buttonClass} disabled={form.papers.length >= 40}
              onClick={() => setForm({ ...form, papers: [...form.papers, emptyPaper] })}>
              Add paper
            </button>
          </fieldset>
          <div className="flex gap-2">
            <button type="submit" disabled={busy} className={primaryClass}>{form.published ? "Save changes" : "Save draft"}</button>
            <button type="button" className={buttonClass} onClick={() => setForm(undefined)}>Close</button>
          </div>
        </form>
      )}

      {data?.length === 0 && !form && <p className="text-sm text-slate-600">No exam schedules yet.</p>}
      {data?.map((exam) => (
        <article key={exam.id} className={panelClass}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="font-semibold text-slate-900">{exam.title} <Badge status={exam.status} /></h3>
              <p className="mt-1 text-xs text-slate-600">
                {name(options?.classes, exam.class_id)} · {exam.section_id ? `Section ${name(options?.sections, exam.section_id)}` : "All sections"}
                {" · "}{name(options?.years, exam.academic_year_id)}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              {exam.status !== "CANCELLED" && (
                <button type="button" disabled={busy} className={buttonClass}
                  onClick={() => {
                    setForm({ ...exam, published: exam.status === "PUBLISHED" });
                  }}>
                  Edit
                </button>
              )}
              {exam.status === "DRAFT" && (
                <>
                  <button type="button" disabled={busy} className={buttonClass}
                    onClick={() => act(exam, "publish", "Publish this schedule and tell parents?", "Schedule published.")}>
                    Publish
                  </button>
                  <button type="button" disabled={busy} className={`${buttonClass} !text-red-700`}
                    onClick={() => window.confirm("Delete this draft?")
                      && run(() => call(`/exam-schedules/${exam.id}`, "DELETE"), "Draft deleted.")}>
                    Delete
                  </button>
                </>
              )}
              {exam.status === "PUBLISHED" && (
                <button type="button" disabled={busy} className={`${buttonClass} !text-red-700`}
                  onClick={() => act(exam, "cancel", "Cancel this schedule? Parents who were told get a cancellation email.", "Schedule cancelled.")}>
                  Cancel exams
                </button>
              )}
            </div>
          </div>
          <table className="mt-3 w-full text-left text-sm">
            <thead className="text-xs text-slate-500">
              <tr><th className="py-1 pr-3">Subject</th><th className="py-1 pr-3">Date</th><th className="py-1 pr-3">Time</th><th className="py-1">Room</th></tr>
            </thead>
            <tbody className="text-slate-800">
              {exam.papers.map((paper) => (
                <tr key={`${paper.subject_id}-${paper.exam_date}-${paper.start_time}`} className="border-t border-slate-100">
                  <td className="py-1 pr-3">{name(options?.subjects, paper.subject_id) || "Subject"}</td>
                  <td className="py-1 pr-3">{paper.exam_date}</td>
                  <td className="py-1 pr-3">{paper.start_time} to {paper.end_time}</td>
                  <td className="py-1">{paper.room ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {exam.status !== "DRAFT" && <p className="mt-3 text-xs text-slate-600"><EmailSummary emails={exam.emails} /></p>}
        </article>
      ))}
    </div>
  );
}
