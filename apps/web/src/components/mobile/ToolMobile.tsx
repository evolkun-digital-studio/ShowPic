"use client";

import Image from "next/image";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { Crop, Download, Info, Plus, Sparkles, X } from "lucide-react";
import { BLUR, type MobileTool } from "@/config/mobile";
import { cx } from "@/components/studio/StudioShell";
import { BottomSheet } from "@/components/mobile/Sheet";

/** Tilted "Before" card overlapping a bigger "After" card, with a hand-drawn dashed arrow. */
export function ExamplePreview({ tool }: { tool: MobileTool }) {
  return (
    <div aria-label={`${tool.label} example`} role="img" className="relative mx-auto h-[min(40dvh,340px)] w-full max-w-[340px]">
      <div className="absolute left-2 top-[8%] h-[52%] w-[38%] -rotate-[8deg] overflow-hidden rounded-[14px] border-[3px] border-white bg-sp-apparel shadow-[0_8px_24px_rgba(11,42,58,0.2)]">
        <Image src={tool.before} alt="" fill sizes="130px" placeholder="blur" blurDataURL={BLUR} className="object-cover" />
        <span className="absolute left-1.5 top-1.5 rounded-full bg-black/50 px-2 py-0.5 text-[10px] font-medium text-white">Before</span>
      </div>
      <svg aria-hidden viewBox="0 0 90 60" className="absolute left-[30%] top-[2%] h-[60px] w-[90px] text-sp-onpage">
        <path d="M4 40 C 20 6, 60 2, 82 26" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="5 5" strokeLinecap="round" />
        <path d="M72 24 L 83 27 L 80 15" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <div className="absolute bottom-0 right-2 h-[82%] w-[58%] rotate-[3deg] overflow-hidden rounded-[18px] border-[3px] border-white shadow-[0_12px_32px_rgba(11,42,58,0.25)]">
        <Image src={tool.after} alt="" fill sizes="200px" placeholder="blur" blurDataURL={BLUR} priority className="object-cover" />
        <span className="absolute left-2 top-2 rounded-full bg-sp-sidebar-active px-2 py-0.5 text-[10px] font-semibold text-[#0F1113]">After</span>
      </div>
    </div>
  );
}

export function PreviewShimmer({ label = "Generating…" }: { label?: string }) {
  return (
    <div className="m-shimmer mx-auto flex aspect-[3/4] h-[min(40dvh,340px)] items-end justify-center rounded-[18px] pb-4" role="status" aria-live="polite">
      <span className="rounded-full bg-white/80 px-3 py-1 text-[12px] font-medium text-sp-primary">{label}</span>
    </div>
  );
}

/** Drag the handle to compare. Keyboard: arrow keys on the slider. */
export function BeforeAfterSlider({ before, after, onRemove, onDownload }: { before: string; after: string; onRemove?: () => void; onDownload?: () => void }) {
  const [pos, setPos] = useState(50);
  const box = useRef<HTMLDivElement>(null);
  const move = useCallback((clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setPos(Math.min(100, Math.max(0, ((clientX - r.left) / r.width) * 100)));
  }, []);
  return (
    <div ref={box} className="relative mx-auto aspect-[3/4] h-[min(46dvh,400px)] touch-pan-y select-none overflow-hidden rounded-[18px] bg-white shadow-[0_12px_32px_rgba(11,42,58,0.2)]"
      onPointerDown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); move(e.clientX); }}
      onPointerMove={(e) => e.buttons && move(e.clientX)}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={after} alt="After" className="absolute inset-0 h-full w-full object-contain" draggable={false} />
      <div className="absolute inset-0" style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={before} alt="Before" className="absolute inset-0 h-full w-full bg-sp-apparel object-contain" draggable={false} />
      </div>
      <span className="absolute left-2 top-2 rounded-full bg-black/50 px-2 py-0.5 text-[10px] text-white">Before</span>
      <span className="absolute right-2 top-2 rounded-full bg-sp-sidebar-active px-2 py-0.5 text-[10px] font-semibold text-[#0F1113]">After</span>
      <div className="absolute inset-y-0 w-0.5 -translate-x-1/2 bg-white" style={{ left: `${pos}%` }}>
        <span role="slider" tabIndex={0} aria-label="Compare before and after" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pos)}
          onKeyDown={(e) => { if (e.key === "ArrowLeft") setPos((p) => Math.max(0, p - 5)); if (e.key === "ArrowRight") setPos((p) => Math.min(100, p + 5)); }}
          className="absolute left-1/2 top-1/2 flex h-11 w-11 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-white text-[13px] font-bold text-sp-primary shadow-md">‹›</span>
      </div>
      {onRemove && <button type="button" aria-label="Remove photo" onPointerDown={(e) => e.stopPropagation()} onClick={onRemove} className="absolute right-0 top-8 flex h-11 w-11 items-center justify-center"><span className="flex h-7 w-7 items-center justify-center rounded-full bg-black/55 text-white"><X size={15} aria-hidden /></span></button>}
      {onDownload && <button type="button" aria-label="Download generated image" onPointerDown={(e) => e.stopPropagation()} onClick={onDownload} className="absolute bottom-0 right-0 flex h-11 w-11 items-center justify-center"><span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/90 text-sp-primary"><Download size={15} aria-hidden /></span></button>}
    </div>
  );
}

/** Tool name + ⓘ that opens a short explainer sheet. */
export function ToolTitle({ tool, label }: { tool?: MobileTool; label: string }) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  return (
    <div className="flex items-center gap-1">
      <h1 className="text-[22px] font-semibold text-sp-primary">{label}</h1>
      {tool && (
        <>
          <button ref={btn} type="button" aria-label={`About ${label}`} onClick={() => setOpen(true)} className="m-tap flex h-11 w-11 items-center justify-center rounded-full text-sp-secondary">
            <Info size={18} aria-hidden />
          </button>
          <BottomSheet open={open} onClose={() => setOpen(false)} title={label} trigger={btn}>
            <p className="pb-4 text-center text-[15px] leading-relaxed text-sp-secondary">{tool.info}</p>
          </BottomSheet>
        </>
      )}
    </div>
  );
}

/** Square-ish upload tile: empty "+" state, or the image with a label chip, ✕ remove and replace icon. */
export function UploadTile({ label, sub = "Up to 1 image", image, status, onOpen, onRemove }: {
  label: string; sub?: string; image?: string; status?: ReactNode; onOpen: () => void; onRemove?: () => void;
}) {
  if (!image)
    return (
      <button type="button" onClick={onOpen}
        className="m-tap flex aspect-[4/5] w-full flex-col items-center justify-center gap-2 rounded-[14px] border-[1.5px] border-dashed border-[#C9D3D8] bg-[#F7FAFA] p-2 text-center">
        <span className="flex h-10 w-10 items-center justify-center rounded-full bg-sp-sidebar-active text-[#0F1113]"><Plus size={20} aria-hidden /></span>
        <span className="text-[14px] font-medium text-sp-primary">{label}</span>
        <span className="text-[12px] text-sp-secondary">{status ?? sub}</span>
      </button>
    );
  return (
    <div className="relative aspect-[4/5] w-full overflow-hidden rounded-[14px] bg-sp-apparel">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={image} alt={label} className="absolute inset-0 h-full w-full object-cover" />
      <span className="absolute left-2 top-2 max-w-[70%] truncate rounded-full bg-black/55 px-2 py-0.5 text-[11px] text-white">{label}</span>
      {onRemove && (
        <button type="button" aria-label={`Remove ${label}`} onClick={onRemove} className="absolute right-0 top-0 flex h-11 w-11 items-center justify-center">
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-black/55 text-white"><X size={15} aria-hidden /></span>
        </button>
      )}
      <button type="button" aria-label={`Replace ${label}`} onClick={onOpen} className="absolute bottom-0 right-0 flex h-11 w-11 items-center justify-center">
        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/90 text-sp-primary"><Crop size={15} aria-hidden /></span>
      </button>
      {status && <span className="absolute inset-x-2 bottom-2 mr-9 truncate rounded-full bg-white/90 px-2 py-0.5 text-[11px] text-sp-primary">{status}</span>}
    </div>
  );
}

/** Full-width 52px Generate button: grey/50% until ready, green when enabled. */
export function GenerateButton({ disabled, pending, credits }: { disabled: boolean; pending: boolean; credits: number }) {
  return (
    <button type="submit" disabled={disabled || pending}
      className={cx("m-tap flex h-[52px] w-full items-center justify-center gap-2 rounded-full text-[15px] font-semibold transition-colors",
        disabled || pending ? "bg-[#C9CFD4] text-[#4A5058] opacity-50" : "bg-sp-sidebar-active text-[#0F1113] shadow-[0_6px_18px_rgba(90,160,60,0.3)]")}>
      <Sparkles size={18} aria-hidden />
      {pending ? "Starting…" : `Generate (${credits} credit${credits === 1 ? "" : "s"})`}
    </button>
  );
}
