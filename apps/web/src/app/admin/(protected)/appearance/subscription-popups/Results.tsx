"use client";

import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { Panel, Segments } from "./fields";
import { DEVICES, STATES, call, type Results as Data } from "./types";

const COLUMNS = [["impression", "Shown"], ["pro", "Pro clicks"], ["trial", "Free trial clicks"], ["dismiss", "Closed"]] as const;

export function Results() {
  const [days, setDays] = useState<"7" | "30" | "90">("30");
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    let stale = false;
    call<Data>(`/analytics?days=${days}`).then((next) => { if (!stale) { setData(next); setError(null); } }).catch((reason: unknown) => { if (!stale) setError(reason); });
    return () => { stale = true; };
  }, [days]);

  const figures = data && [
    ["Popups shown", data.impression], ["People reached", data.users], ["Pro clicks", data.pro], ["Free trial clicks", data.trial], ["Closed", data.dismiss],
    ["Moved to a paid plan", data.conversions], ["Conversion rate", data.conversion_rate === null ? "No data" : `${(data.conversion_rate * 100).toFixed(1)}%`],
    ["Ran out of credits", data.credits_exhausted], ["Trials ended", data.trials_expired],
  ] as const;

  return (
    <Panel title="Results" note="Conversion rate is the share of accounts that saw the popup in this period and moved to a paid plan. Names, emails and addresses are not recorded with these events.">
      <Segments label="Period" value={days} onChange={setDays} options={[{ id: "7", name: "7 days" }, { id: "30", name: "30 days" }, { id: "90", name: "90 days" }]} />
      <ErrorNote error={error} />
      {!data && !error && <p className="text-sm text-ink-soft">Loading…</p>}
      {data && figures && <>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-3 lg:grid-cols-5">
          {figures.map(([name, value]) => <div key={name}><dt className="text-sm text-ink-soft">{name}</dt><dd className="mt-1 text-2xl font-medium tabular-nums">{value}</dd></div>)}
        </dl>
        <Table title="Screen" rows={DEVICES.map((d) => [d.name, data.devices[d.id]])} />
        <Table title="Popup" rows={STATES.map((s) => [s.name, data.states[s.id]])} />
      </>}
    </Panel>
  );
}

function Table({ title, rows }: { title: string; rows: [string, Data["devices"]["desktop"]][] }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`Results by ${title.toLowerCase()}`}>
      <table className="w-full min-w-[520px] text-sm">
        <thead><tr className="border-b border-line text-left text-ink-soft"><th scope="col" className="py-2 font-normal">{title}</th>{COLUMNS.map(([id, name]) => <th key={id} scope="col" className="py-2 text-right font-normal">{name}</th>)}</tr></thead>
        <tbody>{rows.map(([name, counts]) => <tr key={name} className="border-b border-line last:border-0"><th scope="row" className="py-2.5 text-left font-normal">{name}</th>{COLUMNS.map(([id]) => <td key={id} className="py-2.5 text-right tabular-nums">{counts[id]}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
