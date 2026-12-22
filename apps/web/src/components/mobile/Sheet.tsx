"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, X } from "lucide-react";
import { useDrawer } from "@/components/useDrawer";
import { cx } from "@/components/studio/StudioShell";

/**
 * Mobile bottom sheet: grab handle, centred title, ✕ close. Slides up with a spring, backdrop fades in,
 * drag the handle/title down to close. Focus is trapped and the page behind does not scroll (useDrawer).
 */
export function BottomSheet({ open, onClose, title, children, trigger }: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  trigger?: React.RefObject<HTMLElement | null>;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const fallback = useRef<HTMLElement | null>(null);
  const [mounted, setMounted] = useState(false);
  const [shown, setShown] = useState(false);
  const [drag, setDrag] = useState(0);
  const start = useRef<number | null>(null);
  useEffect(() => setMounted(true), []);
  // Keep it rendered during the close animation.
  useEffect(() => {
    if (open) {
      setShown(true);
      return;
    }
    const t = setTimeout(() => setShown(false), 260);
    return () => clearTimeout(t);
  }, [open]);
  useDrawer(open, onClose, panel, trigger ?? fallback);
  if (!mounted || (!open && !shown)) return null;
  const onDown = (e: React.PointerEvent) => {
    start.current = e.clientY;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const onMove = (e: React.PointerEvent) => {
    if (start.current != null) setDrag(Math.max(0, e.clientY - start.current));
  };
  const onUp = () => {
    if (start.current == null) return;
    start.current = null;
    if (drag > 80) onClose();
    setDrag(0);
  };
  return createPortal(
    <div className="sp fixed inset-0 z-[60] !bg-transparent font-jakarta md:hidden" role="dialog" aria-modal="true" aria-label={title}>
      <button type="button" aria-label="Close" tabIndex={-1} onClick={onClose}
        className={cx("absolute inset-0 bg-[rgba(11,42,58,0.4)] transition-opacity duration-200", open ? "opacity-100 m-fade-in" : "opacity-0")} />
      <div
        ref={panel}
        className={cx(
          "sp-panel absolute inset-x-0 bottom-0 flex max-h-[85dvh] flex-col rounded-t-[24px] bg-white shadow-[0_-12px_40px_rgba(11,42,58,0.18)]",
          "pb-[max(12px,env(safe-area-inset-bottom))]",
          open ? "m-sheet-in" : "m-sheet-out",
        )}
        style={drag ? { transform: `translateY(${drag}px)`, transition: "none" } : undefined}
      >
        <div className="touch-none select-none pt-2" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
          <span aria-hidden className="mx-auto block h-1 w-10 rounded-full bg-[#D5DADF]" />
          <div className="relative flex h-12 items-center justify-center px-14">
            <h2 className="truncate text-[16px] font-semibold text-sp-primary">{title}</h2>
            <button type="button" aria-label="Close" onClick={onClose} onPointerDown={(e) => e.stopPropagation()}
              className="absolute right-2 top-0 flex h-11 w-11 items-center justify-center rounded-full text-sp-secondary active:bg-[#F1F3F5]">
              <X size={20} aria-hidden />
            </button>
          </div>
        </div>
        {/* The sheet body is a modal layer, so it may scroll on its own when the list is long. */}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-2" data-lenis-prevent>{children}</div>
      </div>
    </div>,
    document.body,
  );
}

export type SheetOption = { value: string; label: string };

/** List of options for a BottomSheet: selected row in green with a ✓. */
export function OptionList({ options, value, onPick }: { options: SheetOption[]; value: string; onPick: (v: string) => void }) {
  return (
    <ul role="listbox" className="divide-y divide-[#EEF1F3]">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <li key={o.value}>
            <button type="button" role="option" aria-selected={active} onClick={() => onPick(o.value)}
              className={cx("m-tap flex min-h-[52px] w-full items-center justify-between gap-3 px-2 text-left text-[15px]", active ? "font-semibold text-[#2F8F1F]" : "text-sp-primary")}>
              {o.label}
              {active && <Check size={18} strokeWidth={2.5} aria-hidden />}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Select that stays the native <select> on md+ (desktop unchanged) and becomes a full-width row
 * opening a bottom-sheet picker below md. Keep it inside the <label> so the label text still applies.
 */
export function SheetSelect({ value, onChange, options, title, disabled }: {
  value: string;
  onChange: (v: string) => void;
  options: SheetOption[];
  title: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setOpen(false), []);
  const current = options.find((o) => o.value === value)?.label ?? "Choose";
  return (
    <>
      <select className="sheet-native" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <button ref={btn} type="button" disabled={disabled} aria-haspopup="listbox" aria-label={`${title}: ${current}`} onClick={() => setOpen(true)}
        className="sheet-row m-tap mt-1.5 hidden min-h-[48px] w-full items-center justify-between gap-2 rounded-[14px] border border-[#E3E7EA] bg-white px-4 text-left text-[15px] text-sp-primary disabled:opacity-50">
        <span className="truncate">{current}</span>
        <ChevronDown size={18} className="shrink-0 text-sp-secondary" aria-hidden />
      </button>
      <BottomSheet open={open} onClose={close} title={`Select ${title.toLowerCase()}`} trigger={btn}>
        <OptionList options={options} value={value} onPick={(v) => { onChange(v); setOpen(false); }} />
      </BottomSheet>
    </>
  );
}
