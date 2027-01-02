"use client";

import { useEffect, useRef, useState } from "react";
import { Frame, IMAGE_TYPES, PictureSliders, imageProblem } from "@/components/admin/PictureEditor";
import { Button, ErrorNote } from "@/components/ui";
import { Panel, Text } from "../subscription-popups/fields";
import { adminFetch } from "@/lib/admin-client";
import {
  DEFAULT_PICTURE, DEFAULT_TEXT, TEXT_LIMITS, devicePicture, pictureSrc, sameAuthContent, samePicture,
  type AuthContent, type AuthText, type Device, type Picture,
} from "@/lib/auth-page";

const API = "/appearance/auth-page";
const UPLOADS = `/internal/admin/backend${API}/image`; // drafts are only readable with the admin session
const SHORT_SIDE = 900; // px: below this the photo looks soft on a large screen
const DEVICES = { desktop: "Desktop", tablet: "Tablet", mobile: "Mobile" } as const;
const DEVICE_OPTIONS = ["desktop", "tablet", "mobile"] as const;

type State = { revision: number; published: AuthContent; draft: AuthContent | null; updated_at: string | null; published_at: string | null };
type Action = "upload" | "save" | "publish" | "discard";

async function call(path: string, init?: RequestInit): Promise<State> {
  const response = await adminFetch(API + path, init);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error?.message || "Could not reach the admin API. Please try again.");
  return body;
}
const send = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const describe = ({ image }: Picture) => (image === "default" ? "Default photo" : image === "none" ? "No photo" : "Your photo");

export default function AuthenticationPageAdmin() {
  const [state, setState] = useState<State | null>(null);
  const [device, setDevice] = useState<Device>("desktop");
  const [pictures, setPictures] = useState<AuthContent>({ ...DEFAULT_PICTURE, text: DEFAULT_TEXT });
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [size, setSize] = useState<{ image: string; short: number } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const picture = devicePicture(pictures, device);
  const { text } = pictures;
  const noHeading = !text.heading.trim();
  const inherited = device !== "desktop" && !pictures[device];

  function accept(next: State) {
    setState(next);
    setPictures(next.draft ?? next.published);
  }

  useEffect(() => {
    call("").then(accept).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load this page."));
  }, []);

  useEffect(() => {
    const src = pictureSrc(picture.image, UPLOADS);
    if (!src) return;
    const probe = new Image();
    probe.onload = () => setSize({ image: picture.image, short: Math.min(probe.naturalWidth, probe.naturalHeight) });
    probe.src = src;
    return () => { probe.onload = null; };
  }, [picture.image]);

  const unsaved = !!state && !sameAuthContent(pictures, state.draft ?? state.published);
  const unpublished = !!state && !sameAuthContent(pictures, state.published);

  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  async function run(action: Action, request: () => Promise<State>, done: string) {
    if (busy) return;
    setBusy(action);
    setError(null);
    setMessage("");
    try {
      accept(await request());
      setMessage(done);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(null);
    }
  }

  function edit(next: Picture | null) {
    setMessage("");
    setPictures((current) => device === "desktop" ? { ...current, ...next } : { ...current, [device]: next });
  }

  function write(key: keyof AuthText, value: string) {
    setMessage("");
    setPictures((current) => ({ ...current, text: { ...current.text, [key]: value } }));
  }

  function upload(chosen: File | undefined) {
    if (!chosen || !state) return;
    const problem = imageProblem(chosen);
    if (problem) return setError(problem);
    if (noHeading) return setError("Add a heading before uploading a photo.");
    const body = new FormData();
    body.append("file", chosen);
    body.append("pictures", JSON.stringify(pictures));
    void run("upload", () => call(`/image?expected_revision=${state.revision}&device=${device}`, { method: "POST", body }), "Photo uploaded. Position it, then publish your changes.");
  }

  const payload = state && { ...pictures, tablet: pictures.tablet ?? null, mobile: pictures.mobile ?? null, expected_revision: state.revision };
  const locked = !state || !!busy;
  const noPhoto = picture.image === "none";
  const isUpload = picture.image !== "default" && !noPhoto;

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm text-ink-soft">Appearance</p>
        <h1 className="mt-1 text-2xl font-medium">Authentication page</h1>
        <p className="mt-2 max-w-[65ch] text-sm text-ink-soft">Set the text and the desktop, tablet and mobile photos of the login and sign-up pages. Publish to make your changes live.</p>
      </div>

      <ErrorNote error={error} />

      {state && <>
        <section aria-label="Preview" className="content-surface rounded-[22px] border p-4 sm:p-6">
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
            <h2 className="text-lg font-medium">Preview</h2>
            <p className="text-sm text-ink-soft">{noPhoto ? "This view uses a plain panel." : "Drag the photo to choose what stays in view."}</p>
          </div>
          <div role="group" aria-label="Device preview" className="mt-4 flex flex-wrap gap-2">
            {DEVICE_OPTIONS.map((option) => (
              <Button key={option} type="button" variant={device === option ? "primary" : "secondary"}
                aria-pressed={device === option} disabled={locked} onClick={() => setDevice(option)}>{DEVICES[option]}</Button>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap items-start gap-6">
            {device === "desktop" ? <figure className="w-full max-w-[520px]">
              <div className="grid grid-cols-2 overflow-hidden rounded-[18px] border border-line bg-white shadow-[0_16px_40px_-20px_rgba(58,20,32,.3)]">
                <Frame base={UPLOADS} picture={picture} label="" ratio="720/900" disabled={locked} onChange={edit} className="[&>div]:rounded-none [&>figcaption]:hidden" />
                <div aria-hidden className="flex flex-col justify-center gap-3 px-[12%] text-ink">
                  <div className="[overflow-wrap:anywhere]">
                    <p className="font-display text-[clamp(13px,1.6vw,19px)] leading-tight tracking-tight">{text.heading}{text.highlight && <span className="block text-[#6B3946]">{text.highlight}</span>}</p>
                    {text.description && <p className="mt-1.5 text-[10px] leading-snug text-ink-soft">{text.description}</p>}
                  </div>
                  <span className="mt-2 h-6 rounded-md border border-line" /><span className="h-6 rounded-md border border-line" />
                  <span className="h-6 rounded-md bg-[#FF0049]" />
                </div>
              </div>
              <figcaption className="mt-2 text-xs text-ink-soft">Desktop</figcaption>
            </figure> : <Frame key={device} base={UPLOADS} picture={picture} label={DEVICES[device]}
              ratio={device === "tablet" ? "360/1100" : "390/220"} disabled={locked} onChange={edit}
              className={device === "tablet" ? "w-full max-w-[140px]" : "w-full max-w-[320px]"} />}
          </div>
        </section>

        <Panel title="Text" note="Shown above the login and sign-up forms on every screen size.">
          <div className="grid gap-4 sm:grid-cols-2">
            <Text label="Heading" value={text.heading} max={TEXT_LIMITS.heading} disabled={locked} onChange={(value) => write("heading", value)}
              hint={noHeading ? "Add a heading to save or publish." : undefined} />
            <Text label="Second line" value={text.highlight} max={TEXT_LIMITS.highlight} disabled={locked} onChange={(value) => write("highlight", value)}
              hint="In the accent colour. Leave empty to hide it." />
          </div>
          <Text long label="Description" value={text.description} max={TEXT_LIMITS.description} disabled={locked} onChange={(value) => write("description", value)}
            hint="Leave empty to hide it." />
          {!sameAuthContent({ ...pictures, text: DEFAULT_TEXT }, pictures) && (
            <Button type="button" variant="ghost" disabled={locked} onClick={() => { setMessage(""); setPictures((current) => ({ ...current, text: DEFAULT_TEXT })); }}>Restore default text</Button>
          )}
        </Panel>

        <div className="grid gap-6 lg:grid-cols-2">
          <section className="content-surface space-y-4 rounded-[22px] border p-4 sm:p-6">
            <h2 className="text-lg font-medium">{DEVICES[device]} photo</h2>
            <p className="text-sm text-ink-soft">{inherited ? "Using desktop photo" : describe(picture)}. Upload a {device === "mobile" ? "landscape" : "portrait"} JPEG, PNG or WebP up to 20 MB.</p>
            {isUpload && size?.image === picture.image && size.short < SHORT_SIDE && (
              <p className="rounded-xl bg-[#FFF4E5] px-4 py-3 text-sm text-[#7A4B00]">This photo is only {size.short} px on its short side and may look soft on large screens.</p>
            )}
            <input ref={file} type="file" accept={IMAGE_TYPES.join(",")} hidden onChange={(event) => { upload(event.target.files?.[0]); event.target.value = ""; }} />
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant="secondary" loading={busy === "upload"} disabled={locked} onClick={() => file.current?.click()}>{isUpload && !inherited ? "Replace photo" : "Upload photo"}</Button>
              {!noPhoto && <Button type="button" variant="ghost" disabled={locked} onClick={() => edit({ ...DEFAULT_PICTURE, image: "none" })}>Remove photo</Button>}
              {(inherited || !samePicture(picture, DEFAULT_PICTURE)) && <Button type="button" variant="ghost" disabled={locked} onClick={() => edit(DEFAULT_PICTURE)}>Restore default</Button>}
              {device !== "desktop" && !inherited && <Button type="button" variant="ghost" disabled={locked} onClick={() => edit(null)}>Use desktop photo</Button>}
            </div>
          </section>

          <section className="content-surface space-y-3 rounded-[22px] border p-4 sm:p-6">
            <h2 className="text-lg font-medium">Position and crop</h2>
            <PictureSliders picture={picture} disabled={locked} onChange={edit} />
          </section>
        </div>

        <section aria-label="Publish" className="content-surface flex flex-wrap items-center justify-between gap-4 rounded-[22px] border p-4 sm:px-6">
          <div className="text-sm" aria-live="polite">
            <p>{message || (unsaved ? "You have unsaved changes." : unpublished ? "Draft saved. Not published yet." : "Everything is published.")}</p>
            <p className="mt-1 text-ink-soft">Live on {DEVICES[device].toLowerCase()}: {device !== "desktop" && !state.published[device] ? "using desktop photo" : describe(devicePicture(state.published, device)).toLowerCase()}{state.published_at && `, published ${new Date(state.published_at).toLocaleString()}`}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {(state.draft || unsaved) && (
              <Button type="button" variant="ghost" loading={busy === "discard"} disabled={locked}
                onClick={() => (state.draft ? void run("discard", () => call(`/draft?expected_revision=${state.revision}`, { method: "DELETE" }), "Draft discarded.") : accept(state))}>Discard changes</Button>
            )}
            <Button type="button" variant="secondary" loading={busy === "save"} disabled={locked || noHeading || !unsaved} onClick={() => void run("save", () => call("/draft", send("PUT", payload)), "Draft saved. Not published yet.")}>Save draft</Button>
            <Button type="button" loading={busy === "publish"} disabled={locked || noHeading || !unpublished} onClick={() => void run("publish", () => call("/publish", send("POST", payload)), "Published. The login and sign-up pages now show this.")}>Publish</Button>
          </div>
        </section>
      </>}
      {!state && !error && <p className="text-sm text-ink-soft">Loading…</p>}
    </div>
  );
}
