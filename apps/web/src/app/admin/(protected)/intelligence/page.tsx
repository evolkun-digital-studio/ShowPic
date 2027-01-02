"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { adminFetch } from "@/lib/admin-client";
import { intelligenceJson, intelligenceSwitches, parseObservationImport,
  type IntelligenceControls, type IntelligenceOverview, type FashionSource, type FashionTrend,
  type ShadowModel, type CrawlRun, type IntelligenceHealth, type IntelligenceJob,
  type TrainingRun, type MasterLearning, type FashionObservation } from "@/lib/intelligence";

type Data = { overview: IntelligenceOverview; controls?: IntelligenceControls; sources: FashionSource[];
  models: ShadowModel[]; trends: FashionTrend[]; runs: CrawlRun[]; quality?: Quality;
  health?: IntelligenceHealth; jobs?: IntelligenceJob[]; training?: TrainingRun[]; master?: MasterLearning;
  warnings?: string[] };
type Quality = { sample_events: number; timing_samples: number; generation_total_ms_p50: number | null;
  generation_total_ms_p95: number | null; failures: Record<string, number>;
  quality_verdicts: Record<string, Record<string, number>>; prompt_versions: Record<string, number> };
const base = "/intelligence";
const input = "w-full rounded-md border border-line px-3 py-2 text-sm";
const button = "rounded-md border border-line px-3 py-2 text-sm hover:bg-stone-50 disabled:opacity-40";

export default function IntelligencePage() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState("Overview");
  const [name, setName] = useState("");
  const [license, setLicense] = useState("");
  const [terms, setTerms] = useState("");
  const [connector, setConnector] = useState("approved_dataset");
  const [independenceGroup, setIndependenceGroup] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [records, setRecords] = useState("");
  const [resultSource, setResultSource] = useState<string | null>(null);
  const [observations, setObservations] = useState<FashionObservation[] | null>(null);
  const pending = useRef(false);
  const sequence = useRef(0);
  const invalidate = useCallback(() => { sequence.current++; }, []);

  const read = useCallback(async () => {
    const mine = ++sequence.current;
    const overview = await intelligenceJson<IntelligenceOverview>(await adminFetch(base));
    if (mine !== sequence.current) return;
    if (overview.status === "disabled") {
      setData({ overview, sources: [], models: [], trends: [], runs: [] });
      return;
    }
    const results = await Promise.allSettled([
      adminFetch(`${base}/settings`).then(intelligenceJson<IntelligenceControls>),
      adminFetch(`${base}/sources`).then(intelligenceJson<FashionSource[]>),
      adminFetch(`${base}/models`).then(intelligenceJson<ShadowModel[]>),
      adminFetch(`${base}/trends`).then(intelligenceJson<FashionTrend[]>),
      adminFetch(`${base}/crawl-runs`).then(intelligenceJson<CrawlRun[]>),
      adminFetch(`${base}/quality-analytics`).then(intelligenceJson<Quality>),
      adminFetch(`${base}/health`).then(intelligenceJson<IntelligenceHealth>),
      adminFetch(`${base}/jobs`).then(intelligenceJson<IntelligenceJob[]>),
      adminFetch(`${base}/training-history`).then(intelligenceJson<TrainingRun[]>),
      adminFetch("/settings/self-learning").then(intelligenceJson<MasterLearning>),
    ]);
    const [controls, sources, models, trends, runs, quality, health, jobs, training, master] = results.map(
      result => result.status === "fulfilled" ? result.value : undefined) as
      [IntelligenceControls?, FashionSource[]?, ShadowModel[]?, FashionTrend[]?, CrawlRun[]?, Quality?,
       IntelligenceHealth?, IntelligenceJob[]?, TrainingRun[]?, MasterLearning?];
    const sections = ["Settings", "Sources", "Models", "Trends", "Crawl runs", "Quality", "Component health", "Jobs", "Training history", "Master learning"];
    const warnings = results.flatMap((result, i) => result.status === "rejected"
      ? [`${sections[i]}: ${result.reason instanceof Error ? result.reason.message : "Unavailable"}`] : []);
    if (mine === sequence.current) setData({ overview, controls, sources: sources ?? [], models: models ?? [],
      trends: trends ?? [], runs: runs ?? [], quality, health, jobs, training, master, warnings });
  }, []);

  useEffect(() => {
    void read().catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load intelligence."));
    return invalidate;
  }, [read, invalidate]);

  useEffect(() => {
    if (!resultSource) return;
    const abort = new AbortController();
    setObservations(null);
    void adminFetch(`${base}/sources/${resultSource}/observations`, { signal: abort.signal })
      .then(intelligenceJson<FashionObservation[]>).then(rows => {
        if (!abort.signal.aborted) setObservations(rows);
      }).catch((e: unknown) => {
        if (!abort.signal.aborted) setError(e instanceof Error ? e.message : "Could not load crawl results.");
      });
    return () => abort.abort();
  }, [resultSource, data?.sources]);

  async function mutate(path: string, method = "POST", body?: unknown, absolute = false) {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(null); setNotice(null); sequence.current++;
    try {
      const result = await intelligenceJson<{ queued?: number }>(await adminFetch(absolute ? path : base + path, { method,
        headers: body === undefined ? undefined : { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body) }));
      setNotice(result.queued === undefined ? "Saved successfully." : `${result.queued} eligible jobs queued.`);
      await read();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save this change."); }
    finally { pending.current = false; setBusy(false); }
  }

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><p className="text-xs uppercase tracking-widest text-ink-mute">Drapecam admin</p>
        <h1 className="mt-1 text-2xl font-medium">AI Intelligence</h1></div>
      <button className={button} disabled={busy} onClick={() => { setError(null); void read().catch((e: Error) => setError(e.message)); }}>Refresh</button>
    </div>
    {error && <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    {notice && <p role="status" className="rounded-md bg-green-50 p-3 text-sm text-green-800">{notice}</p>}
    {data?.warnings?.map(warning => <p role="alert" key={warning} className="rounded-md bg-amber-50 p-3 text-sm">{warning}</p>)}
    {!data && !error && <p role="status">Loading intelligence…</p>}
    {data?.overview.status === "disabled" && <p className="rounded-lg border border-line p-5 text-sm text-ink-soft">
      AI Intelligence is not activated for this environment. Normal image generation remains available.
    </p>}
    {data?.overview.status === "available" && <>
      <nav aria-label="Intelligence sections" className="flex flex-wrap gap-2 border-b border-line pb-3">
        {["Overview", "Continuous Learning", "Fashion Sources", "Fashion Trends", "Model Registry", "Quality Analytics", "Failure Analysis", "Jobs & Training", "Settings"].map(label =>
          <button key={label} className={`${button} ${tab === label ? "bg-stone-100 font-medium" : ""}`}
            aria-current={tab === label ? "page" : undefined} onClick={() => setTab(label)}>{label}</button>)}
      </nav>
      {tab === "Overview" && <dl className="grid gap-x-8 gap-y-5 sm:grid-cols-3">
        {Object.entries({ generations: "Total output records", successful_generations: "Successful output records", failed_generations: "Failed output records",
          feedback: "Customer feedback", training_examples: "Labelled feedback (before consent filtering)",
          active_models: "Active validated models", shadow_models: "Shadow model checkpoints", outfit_recommendations: "Recorded outfit recommendations",
          events: "Learning events", eligible_events: "Consent-eligible events", pending_events: "Pending events",
          shadow_predictions: "Recorded shadow predictions",
          sources: "Registered sources", observations: "Fashion observations", trends: "Trend snapshots" }).map(([key, label]) =>
          <div key={key} className="border-b border-line pb-3"><dt className="text-sm text-ink-soft">{label}</dt>
            <dd className="mt-1 text-xl">{data.overview.metrics?.[key]?.toLocaleString() ?? "Unavailable"}</dd></div>)}
        <p className="text-sm text-ink-soft sm:col-span-3">Event counts include operational records. They are not counts of verified training examples.</p>
        {Object.entries(data.overview.latest ?? {}).map(([key, value]) => <div key={key}><dt className="text-sm text-ink-soft">Last {key.replaceAll("_", " ")}</dt>
          <dd className="mt-1 text-sm">{value ? new Date(value).toLocaleString() : "None recorded"}</dd></div>)}
        {data.health && <div className="space-y-2 sm:col-span-3"><h2 className="font-medium">Operational services</h2>
          {Object.entries(data.health.services).map(([name, service]) => <p key={name} className="text-sm">{name.replaceAll("_", " ")}: {service.status}
            {service.queues && ` · ${service.queues.join(", ") || "No responding queues"}`}</p>)}</div>}
      </dl>}
      {tab === "Continuous Learning" && <section className="space-y-4 text-sm leading-6">
        <h2 className="text-lg font-medium">Workspace learning</h2>
        <p>Eligible explicit feedback can update a workspace’s experimental output acceptance model. Shadow predictions do not change customer recommendations.</p>
        <p>Learning requires the master switch, workspace consent, feedback enrollment and incremental learning to be enabled. Missing feedback stays unlabelled.</p>
        {data.master && <label className="flex items-center justify-between gap-4 border-b border-line py-3">
          <span>Master self-learning · {data.master.status}<span className="block text-ink-soft">{data.master.status_reason}</span></span>
          <input type="checkbox" aria-label="Master self-learning" checked={data.master.enabled === true}
            disabled={busy || data.master.enabled === null || data.master.revision === null}
            onChange={e => void mutate("/settings/self-learning", "PATCH", { enabled: e.target.checked, expected_revision: data.master?.revision }, true)} />
        </label>}
        <button className={button} onClick={() => setTab("Settings")}>Learning controls</button>{" "}
        <Link href="/admin/settings" className="underline">Feedback insights</Link>
        <p className="text-ink-soft">There is no validated measurement of real-world fashion improvement.</p>
      </section>}
      {tab === "Settings" && data.controls && <section className="space-y-2" aria-busy={busy}>
        <p className="mb-4 text-sm text-ink-soft">Changes persist immediately. Local embeddings also require reviewed model files. Unavailable automation stays off.</p>
        {intelligenceSwitches.map(([key, label, supported]) => <label key={key} className="flex min-h-12 items-center justify-between gap-4 border-b border-line py-2 text-sm">
          <span>{label}{!supported && key !== "human_approval_required" && <span className="ml-2 text-ink-mute">Unavailable</span>}</span>
          <input type="checkbox" checked={Boolean(data.controls?.flags[key])} disabled={busy || !supported}
            onChange={e => void mutate("/settings", "PATCH", { expected_revision: data.controls?.revision, flags: { [key]: e.target.checked } })} />
        </label>)}
      </section>}
      {tab === "Fashion Sources" && <section className="space-y-6">
        <p className="text-sm text-ink-soft">The Met connector provides historical garment metadata. Current fashion observations require an authorized dataset. External images are not retained.</p>
        {data.sources.length === 0 && <p className="text-sm">No registered fashion sources.</p>}
        {data.sources.map(source => <div key={source.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-line py-3 text-sm">
          <div><p className="font-medium">{source.name}</p><p className="text-ink-soft">{source.connector} · {source.permissions.license} · {source.enabled ? "Enabled" : "Disabled"}</p>
            <p className="text-ink-soft">Last successful crawl: {source.last_success_at ? new Date(source.last_success_at).toLocaleString() : "None"}</p></div>
          <div className="flex flex-wrap gap-2"><button className={button} aria-expanded={resultSource === source.id}
              onClick={() => setResultSource(resultSource === source.id ? null : source.id)}>View results</button>
            <button disabled={busy} className={button} onClick={() => void mutate(`/sources/${source.id}`, "PATCH", { enabled: !source.enabled })}>{source.enabled ? "Disable" : "Enable"}</button>
            {source.connector === "met_open_access" && <button className={button} disabled={busy || !source.enabled || !data.controls?.flags.crawler}
              onClick={() => void mutate(`/sources/${source.id}/crawl`)}>Queue crawl</button>}</div>
        </div>)}
        {resultSource && <section aria-label="Crawl results" className="space-y-3 rounded-md border border-line p-4 text-sm">
          <h2 className="font-medium">Crawl results · {data.sources.find(s => s.id === resultSource)?.name}</h2>
          <p className="text-ink-soft">Latest 100 stored observations. Historical records and test fixtures do not establish current trends. Collecting records does not train a model.</p>
          {observations === null && <p role="status">Loading crawl results…</p>}
          {observations?.length === 0 && <p>No observations have been stored for this source.</p>}
          {observations?.map(observation => <article key={observation.id} className="space-y-1 border-t border-line pt-3">
            <p className="font-medium">Record {observation.external_id} · {observation.fixture ? "Test fixture" : observation.historical ? "Historical metadata" : "Source observation"}</p>
            {observation.attributes.components.map((component, index) => <p key={index}>{component.category.replaceAll("_", " ")} · Colour: {component.color ?? "Unknown"} · Fit: {component.fit ?? "Unknown"}</p>)}
            <p className="text-ink-soft">Collected {new Date(observation.collected_at).toLocaleString()}</p>
            <a href={observation.source_url} target="_blank" rel="noopener noreferrer" className="underline">Open original source</a>
            <details><summary className="cursor-pointer">View stored JSON</summary><pre className="mt-2 overflow-auto rounded bg-stone-50 p-3 text-xs">{JSON.stringify(observation, null, 2)}</pre></details>
          </article>)}
        </section>}
        <form className="space-y-3 border-t border-line pt-5" onSubmit={e => { e.preventDefault(); void mutate("/sources", "POST", { name, connector, license, terms_url: terms, metadata_retrieval: true, independence_group: independenceGroup || null }); }}>
          <h2 className="font-medium">Register an authorized source</h2>
          <label className="block text-sm">Name<input required className={input} value={name} onChange={e => setName(e.target.value)} /></label>
          <label className="block text-sm">Connector<select className={input} value={connector} onChange={e => setConnector(e.target.value)}>
            <option value="approved_dataset">Approved dataset import</option><option value="met_open_access">Met Open Access</option></select></label>
          <label className="block text-sm">License<input required className={input} value={license} onChange={e => setLicense(e.target.value)} /></label>
          <label className="block text-sm">Permission or terms URL<input required type="url" className={input} value={terms} onChange={e => setTerms(e.target.value)} /></label>
          <label className="block text-sm">Reviewed independent publisher group (optional)<input className={input} pattern="[a-z0-9][a-z0-9._-]+" value={independenceGroup} onChange={e => setIndependenceGroup(e.target.value)} />
            <span className="text-ink-soft">Use the same group for sources with the same publisher or owner. Ungrouped sources cannot establish independent trend evidence.</span></label>
          <label className="flex gap-2 text-sm"><input type="checkbox" required />I have verified permission to retrieve and use this source’s metadata.</label>
          <button disabled={busy} className={button}>Register disabled source</button>
        </form>
        <form className="space-y-3 border-t border-line pt-5" onSubmit={e => { e.preventDefault(); try { const batch = parseObservationImport(records); void mutate(`/sources/${sourceId}/import`, "POST", batch); }
          catch (e) { setError(e instanceof Error ? e.message : "Invalid JSON."); } }}>
          <h2 className="font-medium">Import authorized observations</h2>
          <label className="block text-sm">Enabled source<select required className={input} value={sourceId} onChange={e => setSourceId(e.target.value)}>
            <option value="">Choose source</option>{data.sources.filter(s => s.enabled).map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
          <label className="block text-sm">Observation JSON<textarea required rows={5} className={`${input} font-mono`} value={records} onChange={e => setRecords(e.target.value)} /></label>
          <button disabled={busy || !sourceId} className={button}>Import observations</button>
        </form>
        <div className="space-y-2"><h2 className="font-medium">Recent crawl runs</h2>
          {data.runs.length === 0 ? <p className="text-sm text-ink-soft">No crawl runs.</p> : data.runs.map(r => <p className="text-sm" key={r.id}>{data.sources.find(s => s.id === r.source_id)?.name ?? "Source"} · {new Date(r.started_at).toLocaleString()} · {r.status} · {r.records < 0 ? "Record count unavailable for this older run" : `${r.records} new records`} {r.error_code && `· ${r.error_code}`}</p>)}
        </div>
      </section>}
      {tab === "Fashion Trends" && <section className="space-y-4">
        <button className={button} disabled={busy || !data.controls?.flags.trend_analysis} onClick={() => void mutate("/trends/recalculate")}>Queue recalculation</button>
        <p className="text-sm text-ink-soft">Statistics describe approved source observations. Historical and fixture records are excluded. Sparse evidence does not establish a current trend.</p>
        {data.trends.length === 0 && <p className="text-sm">No calculated trend evidence.</p>}
        {data.trends.map(t => <div key={t.id} className="border-b border-line py-3 text-sm"><p className="font-medium">{t.evidence.key} · {t.evidence.window_days} days</p>
          <p>{t.evidence.status.replaceAll("_", " ")} · {t.evidence.observations} observations · {t.evidence.source_count} sources</p>
          <p className="text-ink-soft">Valid until {new Date(t.valid_until).toLocaleString()}</p></div>)}
      </section>}
      {tab === "Model Registry" && <section className="space-y-4">
        {data.health && <div className="grid gap-4 sm:grid-cols-2">{Object.entries(data.health.components).map(([name, component]) =>
          <div key={name} className="rounded-md border border-line p-3 text-sm"><h2 className="font-medium">{name}</h2>
            <p className="mt-1">{component.status}</p><p className="mt-1 text-ink-soft">{component.detail}</p>
            {component.model_id && <p className="mt-1 break-all text-xs text-ink-mute">{component.model_id}{component.revision ? `@${component.revision.slice(0, 8)}` : ""}{component.dimension ? ` · ${component.dimension}-d image vectors` : ""}</p>}
            {component.purpose && <p className="mt-1 text-xs text-ink-soft">{component.purpose}</p>}</div>)}</div>}
        <p className="text-sm text-ink-soft">These models predict output acceptance from QA measurements. They do not train the image provider. Rollback restores a checkpoint and pauses further updates for that workspace.</p>
        {data.models.length === 0 && <p className="text-sm">No trained shadow models.</p>}
        {data.models.map(m => <div key={m.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-line py-3 text-sm">
          <div className="min-w-0"><p className="font-medium">{m.model_type} · v{m.sequence} · {m.state}</p>
            <p>{m.examples} examples · test-then-train loss {m.metrics.prequential_log_loss?.toFixed(4) ?? "Unavailable"}</p>
            <p className="break-all text-xs text-ink-mute">Workspace {m.workspace_id}</p></div>
          <button className={button} disabled={busy} onClick={() => void mutate(`/models/${m.id}/rollback`)}>Restore checkpoint</button>
        </div>)}
      </section>}
      {tab === "Quality Analytics" && data.quality && <section className="space-y-4 text-sm">
        <p className="text-ink-soft">Last 30 days, up to 5,000 terminal events. Missing or unknown measurements do not pass.</p>
        <p>{data.quality.sample_events} sampled events · {data.quality.timing_samples} duration measurements</p>
        <p>Generation total P50: {data.quality.generation_total_ms_p50 == null ? "Unavailable" : `${Math.round(data.quality.generation_total_ms_p50)} ms`}</p>
        <p>Generation total P95: {data.quality.generation_total_ms_p95 == null ? "Unavailable" : `${Math.round(data.quality.generation_total_ms_p95)} ms`}</p>
        {Object.entries(data.quality.quality_verdicts).map(([name, verdicts]) => <div key={name} className="border-b border-line py-2">
          <p className="font-medium">{name}</p><p>{Object.entries(verdicts).map(([verdict, count]) => `${verdict}: ${count}`).join(" · ")}</p>
        </div>)}
        {Object.keys(data.quality.quality_verdicts).length === 0 && <p>No measured quality reports in this sample.</p>}
      </section>}
      {tab === "Failure Analysis" && data.quality && <section className="space-y-4 text-sm">
        <p className="text-ink-soft">Recorded terminal errors and mapped measured failures. Unavailable checks do not establish a defect.</p>
        {Object.entries(data.quality.failures).map(([code, count]) => <p key={code} className="border-b border-line py-2">{code}: {count}</p>)}
        {Object.keys(data.quality.failures).length === 0 && <p>No mapped failures in this sample.</p>}
      </section>}
      {tab === "Jobs & Training" && <section className="space-y-5 text-sm">
        <div className="flex flex-wrap gap-2">
          <button className={button} disabled={busy || !data.controls?.flags.event_collection} onClick={() => void mutate("/actions", "POST", { action: "process_pending" })}>Process pending events</button>
          <button className={button} disabled={busy || !data.jobs?.some(j => j.retry_eligible)} onClick={() => void mutate("/actions", "POST", { action: "retry_failed" })}>Retry eligible failed events</button>
          <button className={button} disabled={busy || !data.controls?.flags.embedding_extraction} onClick={() => void mutate("/actions", "POST", { action: "generate_embeddings" })}>Generate missing embeddings</button>
          <button className={button} disabled={busy || !data.master?.enabled || !data.controls?.flags.scheduled_training} onClick={() => void mutate("/actions", "POST", { action: "train_evaluate" })}>Train and evaluate eligible models</button>
        </div>
        <p className="text-ink-soft">Operations run in the background and recheck permissions. Training uses verified eligible labels and remains in shadow mode.</p>
        <h2 className="font-medium">Pending and failed learning events</h2>
        {data.jobs?.length === 0 && <p>No pending or failed events.</p>}
        {data.jobs?.map(job => <p key={job.id} className="border-b border-line pb-2">{job.event_type} · {job.status} · {job.attempts} attempts{job.last_error && ` · ${job.last_error}`}</p>)}
        <h2 className="font-medium">Training history</h2>
        {data.training?.length === 0 && <p>INSUFFICIENT DATA · No training runs recorded.</p>}
        {data.training?.map(run => <p key={run.id} className="border-b border-line pb-2">{new Date(run.created_at).toLocaleString()} · {run.status} · {run.examples} examples · {run.reason}</p>)}
      </section>}
    </>}
  </div>;
}
