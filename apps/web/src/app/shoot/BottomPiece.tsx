"use client";

// Optional bottom worn with a top, hoodie, sweatshirt or jacket (lib/outfit.ts, backend app/locked/outfit.py).
// Kept out of ShootFlow.tsx: the flow only calls useBottom() and renders <BottomPicker> / <BottomStatus>.

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { Check, Loader2, Plus, X } from "lucide-react";
import { ACCEPTED_TYPES, MAX_UPLOAD_MB } from "@/config/studio";
import { btnPrimary } from "@/components/studio/StudioShell";
import { rejectionMessage } from "@/lib/garment-scan";
import { BOTTOM_TYPES, BOTTOM_TYPE_REQUIRED, bottomAllowsContinue, type BottomScan, type BottomType } from "@/lib/outfit";
import { uploadBottom, type UploadedBottom } from "@/lib/outfit-api";
import { recheckApparel, waitForApparel } from "@/lib/studio-api";
import type { StudioMode } from "@/lib/studio-mode";
import type { ApparelCheck } from "@/lib/types";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
const ghost =
  "inline-flex min-h-[40px] items-center justify-center gap-2 rounded-full bg-[#F3F3F1] px-5 text-[13.5px] font-semibold text-[#0A0A0A] transition-colors hover:bg-[#EAEAE6] disabled:opacity-40";

export type Bottom = ReturnType<typeof useBottom>;

/** The bottom's state: chosen type and photo (uploaded only on Continue, like the top), then its upload and check. */
export function useBottom(mode: StudioMode) {
  const [type, setType] = useState<BottomType | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [uploaded, setUploaded] = useState<UploadedBottom | null>(null);
  const [check, setCheck] = useState<ApparelCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failed, setFailed] = useState(false); // the upload or the check itself failed (not the photo)
  const [preview, setPreview] = useState<string | null>(null);
  const run = useRef(0);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => { run.current++; abort.current?.abort(); }, []);
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const scan: BottomScan = !file && !uploaded ? "none"
    : check?.status === "ready" ? "ready"
      : check?.status === "rejected" || failed ? "rejected" : "checking";

  function place(f: File | undefined) {
    setError(null);
    if (!f) return;
    if (!type) return setError(BOTTOM_TYPE_REQUIRED);
    if (!ACCEPTED_TYPES.includes(f.type)) return setError("Use a JPG, PNG or WebP photo.");
    if (f.size > MAX_UPLOAD_MB * 1024 * 1024) return setError(`Photos must be under ${MAX_UPLOAD_MB} MB.`);
    setFile(f);
  }

  async function follow(r: number, start: () => Promise<ApparelCheck>) {
    abort.current?.abort();
    abort.current = new AbortController();
    try {
      const c = await start();
      if (r === run.current) setCheck(c);
    } catch (e) {
      if (r === run.current) { setFailed(true); setError(e instanceof Error ? e.message : "Could not check the bottom. Try again."); }
    }
  }

  /** Called with the top's Continue. Nothing happens without a bottom photo. */
  async function start() {
    if (!file) return;
    const r = ++run.current;
    setUploaded(null); setCheck(null); setError(null); setFailed(false);
    setPreview(URL.createObjectURL(file));
    try {
      const b = await uploadBottom(file, type, mode);
      if (r !== run.current) return;
      setUploaded(b);
      await follow(r, () => waitForApparel(b.id, abort.current!.signal, (p) => { if (r === run.current) setCheck(p); }));
    } catch (e) {
      if (r === run.current) { setFailed(true); setError(e instanceof Error ? e.message : "Could not upload the bottom. Try again."); }
    }
  }

  async function recheck() {
    if (!uploaded) return start();
    const r = ++run.current;
    setCheck(null); setError(null); setFailed(false);
    await follow(r, () => recheckApparel(uploaded.id, abort.current!.signal, (p) => { if (r === run.current) setCheck(p); }));
  }

  /** Drops the bottom: the shoot continues with the top alone. */
  function remove() {
    run.current++;
    abort.current?.abort();
    setFile(null); setUploaded(null); setCheck(null); setError(null); setFailed(false); setPreview(null);
  }

  function reset() {
    remove();
    setType(null);
  }

  return {
    type, setType, file, place, preview, uploaded, check, error, scan,
    /** Sent with the shoot only once the bottom passed its check. */
    id: scan === "ready" ? uploaded?.id ?? null : null,
    canContinue: bottomAllowsContinue(scan),
    start, recheck, remove, reset,
  };
}

/** Upload step: "Add the bottom too" under the top's photos. Shown only for a top, hoodie, sweatshirt or jacket. */
export function BottomPicker({ bottom, fileUrl }: { bottom: Bottom; fileUrl: string | null }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <section aria-labelledby="bottom-heading" className="mt-9 rounded-[20px] border border-[#EDEDEA] p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p id="bottom-heading" className="text-[13px] font-semibold text-[#0A0A0A]">Add the bottom too <span className="font-normal text-[#8A8A86]">(optional)</span></p>
          <p className="mt-1 text-[12.5px] leading-snug text-[#8A8A86]">Both are changed on the photo: your top and the trousers, jeans or skirt worn with it. Full-length photos only.</p>
        </div>
      </div>
      <div role="group" aria-label="Bottom type" className="mt-3.5 flex flex-wrap gap-2">
        {BOTTOM_TYPES.map((t) => (
          <button key={t.id} type="button" aria-pressed={t.id === bottom.type} onClick={() => bottom.setType(t.id)}
            className={cx(
              "min-h-[36px] rounded-full px-4 text-[13.5px] font-medium transition-colors",
              t.id === bottom.type ? "bg-[#0A0A0A] text-white" : "bg-[#F3F3F1] text-[#3A3A3A] hover:bg-[#EAEAE6] hover:text-[#0A0A0A]",
            )}>
            {t.id}
          </button>
        ))}
      </div>
      <div className="mt-3.5 flex items-center gap-3">
        {fileUrl ? (
          <>
            <span className="relative h-20 w-20 shrink-0 overflow-hidden rounded-2xl bg-[#F3F3F1]">
              <Image src={fileUrl} alt="Bottom photo" fill sizes="80px" className="object-contain p-1.5" unoptimized />
            </span>
            <button type="button" className={ghost} onClick={() => input.current?.click()}>Replace</button>
            <button type="button" className={ghost} onClick={bottom.remove} aria-label="Remove bottom"><X size={15} aria-hidden /> Remove</button>
          </>
        ) : (
          <button type="button" className={ghost} disabled={!bottom.type} onClick={() => input.current?.click()}>
            <Plus size={15} aria-hidden /> Add bottom photo
          </button>
        )}
        <input ref={input} type="file" accept={ACCEPTED_TYPES.join(",")} className="hidden" tabIndex={-1}
          onChange={(e) => { bottom.place(e.target.files?.[0]); e.target.value = ""; }} />
      </div>
      {bottom.error && <p role="alert" className="mt-3 text-[13px] text-[#B42318]">{bottom.error}</p>}
    </section>
  );
}

/** Details / photo steps: the bottom's check, with Remove (continue with the top alone) and Check again. */
export function BottomStatus({ bottom }: { bottom: Bottom }) {
  if (bottom.scan === "none") return null;
  const rejected = bottom.scan === "rejected";
  const text = bottom.scan === "ready" ? `${bottom.type ?? "Bottom"} ready · it will be changed too`
    : rejected ? (bottom.check ? rejectionMessage(bottom.check) : bottom.error ?? "The bottom could not be checked.")
      : "Checking the bottom…";
  return (
    <div role="status" className={cx("mb-6 flex items-center gap-3 rounded-[18px] px-4 py-3", rejected ? "bg-[#FEF3F2]" : "bg-[#F7F7F5]")}>
      {bottom.preview && (
        <span className="relative h-12 w-12 shrink-0 overflow-hidden rounded-xl bg-white">
          <Image src={bottom.preview} alt="" fill sizes="48px" className="object-contain" unoptimized />
        </span>
      )}
      <p className="flex min-w-0 flex-1 items-center gap-2 text-[13.5px] text-[#3A3A3A]">
        {bottom.scan === "checking" && <Loader2 size={15} className="shrink-0 animate-spin" aria-hidden />}
        {bottom.scan === "ready" && <Check size={15} className="shrink-0" aria-hidden />}
        <span>{text}{rejected && " Remove it to continue with the top only."}</span>
      </p>
      {rejected && bottom.uploaded && <button type="button" className={ghost} onClick={() => void bottom.recheck()}>Check again</button>}
      {bottom.scan !== "checking" && (
        <button type="button" className={rejected ? btnPrimary : ghost} onClick={bottom.remove}>Remove</button>
      )}
    </div>
  );
}
