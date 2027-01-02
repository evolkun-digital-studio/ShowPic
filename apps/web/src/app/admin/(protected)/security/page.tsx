"use client";

import Link from "next/link";
import { useState } from "react";
import { useAdmin } from "@/components/admin/AdminAccess";
import { Choice, Dialog, Facts, Head, Panel, primary, Search, small, Table, Tag, usePage, words, type Column } from "@/components/admin/kit";
import { ErrorNote } from "@/components/ui";
import { adminApi } from "@/lib/admin-client";
import { when } from "@/lib/when";

type Event = {
  id: string; user_id: string | null; email: string | null; type: string; severity: string; reason: string; details: Record<string, unknown>; request_id: string | null; occurrences: number;
  status: string; reviewed_by: string | null; reviewed_at: string | null; resolution: string | null; created_at: string; last_seen_at: string;
};
const STATES: [string, string][] = [["open", "Open"], ["under_review", "Under review"], ["resolved", "Resolved"], ["false_positive", "False positive"]];

function Review({ event, close, saved }: { event: Event; close: () => void; saved: () => void }) {
  const { can } = useAdmin();
  const [status, setStatus] = useState(event.status);
  const [resolution, setResolution] = useState(event.resolution ?? "");
  const [error, setError] = useState<unknown>(null);
  const final = status === "resolved" || status === "false_positive";
  return <Dialog title={words(event.type)} close={close}><div className="space-y-4 text-sm">
    <p className="leading-6">{event.reason}</p>
    <Facts items={[["Severity", <Tag key="s" value={event.severity} />], ["Times", event.occurrences], ["First seen", when(event.created_at)], ["Last seen", when(event.last_seen_at)],
      ["Account", event.user_id ? can("users.view") ? <Link className="underline" href={`/admin/users/${event.user_id}`}>{event.email}</Link> : event.email : "None"], ["Request", event.request_id ?? "—"],
      ...Object.entries(event.details).map(([key, value]): [string, string] => [words(key), String(value)]), ...(event.reviewed_by ? [["Reviewed", `${event.reviewed_by}, ${when(event.reviewed_at)}`] as [string, string]] : [])]} />
    {can("security.review") ? <form className="space-y-3 border-t border-line pt-4" onSubmit={async (submit) => { submit.preventDefault(); setError(null); try { await adminApi(`/security/events/${event.id}`, "PATCH", { status, resolution }); saved(); close(); } catch (problem) { setError(problem); } }}>
      <Choice label="Review" value={status} onChange={setStatus} options={STATES} />
      <label className="block space-y-1.5"><span>What you found{final ? "" : " (optional)"}</span><textarea required={final} rows={3} maxLength={500} className="w-full rounded-lg border border-line bg-white px-3 py-2" value={resolution} onChange={(change) => setResolution(change.target.value)} /></label>
      <ErrorNote error={error} /><div className="flex justify-end"><button type="submit" className={primary}>Save review</button></div>
    </form> : event.resolution && <p>{event.resolution}</p>}
  </div></Dialog>;
}

export default function SecurityEventsPage() {
  const [filters, setFilters] = useState<Record<string, string>>({ status: "open" });
  const [open, setOpen] = useState<Event | null>(null);
  const set = (name: string) => (value: string) => setFilters((current) => ({ ...current, [name]: value }));
  const list = usePage<Event>("/security/events", filters);
  const columns: Column<Event>[] = [
    { title: "Last seen", cell: (row) => when(row.last_seen_at), className: "whitespace-nowrap" }, { title: "Severity", cell: (row) => <Tag value={row.severity} /> },
    { title: "Event", cell: (row) => <span className="block min-w-52 font-medium">{words(row.type)}<span className="block font-normal text-ink-soft">{row.reason}</span></span> },
    { title: "Account", cell: (row) => row.email ?? "—" }, { title: "Times", cell: (row) => row.occurrences }, { title: "Review", cell: (row) => <Tag value={row.status} /> },
    { title: "Details", cell: (row) => <button type="button" className={small} onClick={() => setOpen(row)}>Open</button> },
  ];
  return <div className="space-y-5">
    <Head title="Security events" text="Unusual activity for a person to judge. Nobody is blocked automatically." />
    <Panel>
      <div className="mb-4 flex flex-wrap items-end gap-3"><Search label="Search by email" onChange={set("q")} />
        <Choice label="Review" value={filters.status ?? ""} onChange={set("status")} options={[["", "Any"], ...STATES]} />
        <Choice label="Severity" value={filters.severity ?? ""} onChange={set("severity")} options={[["", "Any"], ["critical", "Critical"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]]} /></div>
      <Table list={list} columns={columns} empty={filters.status === "open" ? "Nothing is waiting for a review." : "No events match these filters."} />
    </Panel>
    {open && <Review event={open} close={() => setOpen(null)} saved={() => void list.refetch()} />}
  </div>;
}
