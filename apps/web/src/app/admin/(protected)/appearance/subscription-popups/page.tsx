"use client";

import { useEffect, useRef, useState } from "react";
import { imageProblem } from "@/components/admin/PictureEditor";
import { PopupCard } from "@/components/subscription/PopupCard";
import { Button, ErrorNote } from "@/components/ui";
import type { Device, PopupData, PopupState } from "@/lib/subscription-popup";
import { ContentEditor, DisplayEditor, ImagesEditor, PlanEditor, PromotionsEditor, TrialEditor } from "./editors";
import { Panel, Segments } from "./fields";
import { Results } from "./Results";
import { DEVICES, STATES, UPLOADS, call, exampleNumbers, includedIn, send, type Choices, type Config, type Settings } from "./types";

type Tab = "content" | "images" | "trial" | "display" | "promotions" | "results";
const TABS: { id: Tab; name: string }[] = [
  { id: "content", name: "Content" }, { id: "images", name: "Images" }, { id: "trial", name: "Free trial" },
  { id: "display", name: "Display" }, { id: "promotions", name: "Promotions" }, { id: "results", name: "Results" },
];
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export default function SubscriptionPopupsAdmin() {
  const [state, setState] = useState<Settings | null>(null);
  const [choices, setChoices] = useState<Choices | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [tab, setTab] = useState<Tab>("content");
  const [popup, setPopup] = useState<PopupState>("new");
  const [device, setDevice] = useState<Device>("desktop");
  const [promotion, setPromotion] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    call<Settings & { choices: Choices }>("").then(({ choices, ...next }) => { setChoices(choices); setState(next); setConfig(next.draft ?? next.published); })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load this page."));
  }, []);

  const unsaved = !!state && !same(config, state.draft ?? state.published);
  const unpublished = !!state && !same(config, state.published);
  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  async function run(action: string, request: () => Promise<Settings>, done: string, after = (next: Settings) => setConfig(next.draft ?? next.published)) {
    if (busy) return;
    setBusy(action); setError(null); setMessage("");
    try {
      const next = await request();
      setState(next); after(next); setMessage(done);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Something went wrong. Please try again.");
    } finally { setBusy(null); }
  }

  function set(part: Partial<Config>) { setMessage(""); setConfig((now) => now && { ...now, ...part }); }

  function upload(target: Device, file: File) {
    const problem = imageProblem(file);
    if (problem) return setError(problem);
    const body = new FormData();
    body.append("file", file);
    setDevice(target);
    // The server puts the photo into the stored draft; other edits on this page are kept
    void run(`upload-${target}`, () => call(`/image?device=${target}&expected_revision=${state!.revision}`, { method: "POST", body }), "Photo uploaded. Position it, then publish.",
      (next) => setConfig((now) => now && { ...now, images: { ...now.images, [target]: next.draft!.images[target] } }));
  }

  if (!state || !config || !choices) return <div className="space-y-6"><Title /><ErrorNote error={error} />{!error && <p className="text-sm text-ink-soft">Loading…</p>}</div>;

  const payload = { config, expected_revision: state.revision };
  const shownPromotion = tab === "promotions" ? config.promotions.find((p) => p.id === promotion) : undefined;
  const preview: PopupData = {
    state: popup, content: shownPromotion?.content ?? config.contents[popup], images: config.images, plan: config.plan, display: config.display,
    numbers: exampleNumbers(popup, config.trial), included: includedIn(config.trial),
  };

  return (
    <div className="space-y-6">
      <Title />
      <Segments label="Settings" value={tab} options={TABS} onChange={setTab} />
      {tab === "results" ? <Results /> : <>
        <Panel title="Preview">
          <div className="flex flex-wrap justify-between gap-2">
            <Segments label="Popup" value={popup} options={STATES} onChange={setPopup} />
            <Segments label="Screen" value={device} options={DEVICES} onChange={setDevice} />
          </div>
          <Preview data={preview} device={device} />
          <p className="text-sm text-ink-soft">{shownPromotion ? `Showing the promotion “${shownPromotion.name}”.` : STATES.find((s) => s.id === popup)!.when} The numbers are examples.</p>
        </Panel>

        {tab === "content" && <>
          <Panel title={STATES.find((s) => s.id === popup)!.name} note="Choose another popup above the preview to edit it.">
            <ContentEditor key={popup} value={config.contents[popup]} onChange={(content) => set({ contents: { ...config.contents, [popup]: content } })} />
          </Panel>
          <PlanEditor value={config.plan} onChange={(plan) => set({ plan })} />
        </>}
        {tab === "images" && <ImagesEditor value={config.images} defaults={state.defaults.images} uploading={busy?.startsWith("upload-") ? (busy.slice(7) as Device) : null} onChange={(images) => set({ images })} onUpload={upload} />}
        {tab === "trial" && <TrialEditor value={config.trial} onChange={(trial) => set({ trial })} choices={choices}
          onPriceSaved={(id, credits) => setChoices((now) => now && { ...now, presets: now.presets.map((p) => (p.id === id ? { ...p, credits_per_image: credits } : p)) })} />}
        {tab === "display" && <DisplayEditor value={config.display} onChange={(display) => set({ display })} />}
        {tab === "promotions" && <PromotionsEditor value={config.promotions} onChange={(promotions) => set({ promotions })} selected={promotion} onSelect={setPromotion} start={config.contents[popup]} />}

        <section aria-label="Publish" className="content-surface sticky bottom-3 z-10 space-y-3 rounded-[22px] border p-4 shadow-[0_12px_32px_-16px_rgba(22,21,26,.3)] sm:px-6">
          <ErrorNote error={error} />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm" aria-live="polite">{message || (unsaved ? "You have unsaved changes." : unpublished ? "Draft saved. Not published yet." : "Everything is published.")}</p>
            <div className="flex flex-wrap gap-2">
              {!same(config, state.defaults) && <Button type="button" variant="ghost" disabled={!!busy} onClick={() => { setConfig(state.defaults); setPromotion(null); setMessage("Defaults restored here. Publish to make them live."); }}>Restore defaults</Button>}
              {(state.draft || unsaved) && <Button type="button" variant="ghost" loading={busy === "discard"} disabled={!!busy}
                onClick={() => (state.draft ? void run("discard", () => call(`/draft?expected_revision=${state.revision}`, { method: "DELETE" }), "Draft discarded.") : setConfig(state.published))}>Discard changes</Button>}
              <Button type="button" variant="secondary" loading={busy === "save"} disabled={!!busy || !unsaved} onClick={() => void run("save", () => call("/draft", send("PUT", payload)), "Draft saved. Not published yet.")}>Save draft</Button>
              <Button type="button" loading={busy === "publish"} disabled={!!busy || !unpublished} onClick={() => void run("publish", () => call("/publish", send("POST", payload)), "Published. Customers see this from now on.")}>Publish</Button>
            </div>
          </div>
        </section>
      </>}
    </div>
  );
}

function Title() {
  return (
    <div>
      <p className="text-sm text-ink-soft">Appearance</p>
      <h1 className="mt-1 text-2xl font-medium">Subscription popups</h1>
      <p className="mt-2 max-w-[65ch] text-sm text-ink-soft">The free trial, and the popup customers see after they log in.</p>
    </div>
  );
}

/** The real card at the real screen size, scaled down to fit. */
function Preview({ data, device }: { data: PopupData; device: Device }) {
  const box = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setRoom(entry.contentRect.width));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);
  const { width, height } = DEVICES.find((d) => d.id === device)!;
  const scale = Math.min(1, room / width, 620 / height);
  return (
    <div ref={box} className="w-full">
      <div inert className="mx-auto overflow-hidden rounded-[14px] border border-line bg-[#F3F6F4]" style={{ width: width * scale, height: height * scale }}>
        <div style={{ width, height, transform: `scale(${scale})`, transformOrigin: "0 0" }}>
          <PopupCard data={data} device={device} base={UPLOADS} />
        </div>
      </div>
    </div>
  );
}
