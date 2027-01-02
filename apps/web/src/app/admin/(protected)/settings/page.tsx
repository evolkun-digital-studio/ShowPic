"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { adminFetch } from "@/lib/admin-client";
import {
  STATUS_LABEL, changedAt, loadInsights, loadSelfLearning, saveSelfLearning, setWeakness, type Insights, type SelfLearning,
} from "@/lib/self-learning";

const REFRESH_MS = 15_000; // the status follows the worker and the models, not only this page

export default function AdminSettingsPage() {
  const [state, setState] = useState<SelfLearning | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busy = useRef(false); // set before React re-renders, so a double click sends one request
  const request = useRef(0); // a slow status read must never overwrite a newer answer

  const load = useCallback(async (quiet = false) => {
    const mine = ++request.current;
    try {
      const fresh = await loadSelfLearning(adminFetch);
      if (mine !== request.current) return;
      setState(fresh);
      if (!quiet) setError(null);
    } catch (e) {
      if (mine !== request.current) return;
      setState(null);
      setError(e instanceof Error ? e.message : "Could not load the saved setting.");
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(() => { if (!busy.current && !document.hidden) void load(true); }, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  async function toggle() {
    if (busy.current || state?.enabled == null || state.revision == null) return;
    busy.current = true;
    request.current++;
    setSaving(true);
    setError(null);
    const result = await saveSelfLearning(adminFetch, !state.enabled, state.revision);
    request.current++;
    setState(result.state);
    setError(result.error);
    setSaving(false);
    busy.current = false;
  }

  const on = state?.enabled ?? false;
  const locked = loading || state?.enabled == null; // nothing known to change
  const status = state?.status ?? "unavailable";

  return (
    <div className="space-y-8">
      <div>
        <p className="text-xs uppercase tracking-[.16em] text-ink-mute">Drapecam admin</p>
        <h1 className="mt-1 text-2xl font-medium">Settings</h1>
      </div>
      <section aria-labelledby="self-learning-label" className="rounded-xl border border-line p-5" aria-busy={loading || saving}>
        <div className="flex items-start justify-between gap-6">
          <div className="min-w-0">
            <h2 id="self-learning-label" className="font-medium">Self-learning</h2>
            <p id="self-learning-help" className="mt-2 max-w-[60ch] text-sm leading-6 text-ink-soft">
              Use eligible feedback to improve best-shot ranking and apply fixed correction instructions. Turning this off returns new shoots to standard generation.
            </p>
          </div>
          {/* aria-disabled while saving, not disabled: a disabled button would drop the keyboard focus */}
          <button
            type="button"
            role="switch"
            aria-checked={on}
            aria-labelledby="self-learning-label"
            aria-describedby="self-learning-help"
            aria-disabled={saving || undefined}
            disabled={locked}
            onClick={toggle}
            className={`relative inline-flex h-11 w-16 shrink-0 items-center justify-center rounded-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black disabled:cursor-not-allowed disabled:opacity-50 ${saving ? "cursor-wait opacity-50" : ""}`}
          >
            <span className={`inline-flex h-7 w-12 items-center rounded-full border transition-colors ${on ? "border-black bg-black" : "border-[#767676] bg-[#767676]"}`}>
              <span className={`h-5 w-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-6" : "translate-x-1"}`} />
            </span>
          </button>
        </div>
        <dl className="mt-5 grid gap-4 border-t border-line pt-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-ink-soft">Status</dt>
            <dd role="status" className="mt-1">
              <span className="font-medium">{loading ? "Loading…" : saving ? "Saving…" : STATUS_LABEL[status]}</span>
              {!loading && !saving && state && <span className="mt-1 block text-ink-soft">{state.status_reason}</span>}
            </dd>
          </div>
          <div>
            <dt className="text-ink-soft">Last changed</dt>
            <dd className="mt-1">{state?.enabled == null ? "—" : state.updated_at && state.revision !== 1 ? <time dateTime={state.updated_at}>{changedAt(state.updated_at)}</time> : changedAt(null)}</dd>
          </div>
        </dl>
        {error && (
          <p role="alert" className="mt-4 text-sm text-red-700">
            {error}{" "}
            {!state && <button type="button" onClick={() => { setLoading(true); void load(); }} className="underline">Try again</button>}
          </p>
        )}
      </section>
      <ReportedProblems />
    </div>
  );
}

const count = (n: number | undefined) => n ?? 0;

/** Problems many separate customers report, and whether corrections work. Applying one is the administrator's choice. */
function ReportedProblems() {
  const [data, setData] = useState<Insights | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void loadInsights(adminFetch).then((fresh) => { if (live) setData(fresh); });
    return () => { live = false; };
  }, []);

  async function apply(id: string, enabled: boolean) {
    setSaving(id);
    setError(null);
    try {
      const saved = await setWeakness(adminFetch, id, enabled);
      setData((d) => d && { ...d, weaknesses: d.weaknesses.map((w) => (w.id === id ? saved : w)) });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the change.");
    } finally {
      setSaving(null);
    }
  }

  if (!data) return null;
  return (
    <section aria-labelledby="reported-title" className="rounded-xl border border-line p-5">
      <h2 id="reported-title" className="font-medium">Problems many customers report</h2>
      <p className="mt-2 max-w-[60ch] text-sm leading-6 text-ink-soft">
        Listed when at least {data.minimum.workspaces} workspaces and {data.minimum.images} images report the same problem.
        When applied, the correction shown is sent with every new image of that garment type.
      </p>
      {data.weaknesses.length === 0 ? <p className="mt-4 text-sm">None yet.</p> : (
        <ul className="mt-4 divide-y divide-line border-t border-line text-sm">
          {data.weaknesses.map((w) => (
            <li key={w.id} className="flex items-start justify-between gap-6 py-3">
              <div className="min-w-0">
                <p className="font-medium">{w.issue} · {w.garment_category}</p>
                <p className="mt-1 text-ink-soft">{w.correction}</p>
                <p className="mt-1 text-ink-soft">{w.images} of {w.rated_images} rated images, {w.workspaces} workspaces</p>
              </div>
              <button type="button" aria-pressed={w.enabled} disabled={saving === w.id} onClick={() => void apply(w.id, !w.enabled)}
                className="min-h-[44px] shrink-0 underline underline-offset-4 disabled:opacity-50">
                {w.enabled ? "Stop applying" : "Apply"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <h3 className="mt-6 text-sm font-medium">Do corrections work?</h3>
      {data.effectiveness.length === 0 ? <p className="mt-2 text-sm">Not enough answers yet.</p> : (
        <ul className="mt-2 space-y-2 text-sm">
          {data.effectiveness.map((e) => (
            <li key={e.issue}>
              <span className="font-medium">{e.issue}</span>
              <span className="text-ink-soft">
                {" "}· customers: {count(e.answers.yes)} yes, {count(e.answers.partially)} partially, {count(e.answers.no)} no
                {" "}· measured: {count(e.measured.improved)} improved, {count(e.measured.unchanged)} unchanged,{" "}
                {count(e.measured.worse)} worse, {count(e.measured.unknown)} unknown
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
