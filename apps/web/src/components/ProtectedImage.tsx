"use client";

import { X } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type SyntheticEvent } from "react";
import { registerProtectedImage } from "@/lib/preview-shield";

const stop = (e: SyntheticEvent) => e.preventDefault();

/**
 * Every generated image goes through this. The picture is a CSS background under a transparent shield, so
 * "Save image as", drag-and-drop and long-press "Save image"/"Share" find no <img> to save. Previews (unkept) are
 * also blurred while the page is in the background or a screenshot shortcut is pressed (see lib/preview-shield),
 * cannot be pinch-zoomed, and are hidden when printing. Kept images keep the drag/context-menu protection only.
 *
 * Sizing: by default the box sizes itself with an aspect ratio (2/3 unless `ratio` is given); with `fill` it fills
 * the nearest positioned parent instead. The component picks its own position class: never pass relative/absolute
 * in className (two position utilities conflict, and the box can collapse to zero height).
 *
 * The image is preloaded: a skeleton shows while it loads; if it fails (e.g. the signed link expired) `onRefresh`
 * fetches fresh URLs once, then a "Preview unavailable - retry" button is shown.
 */
export function ProtectedImage({
  src,
  alt,
  preview,
  fit = "cover",
  ratio,
  fill = false,
  className = "",
  style,
  onOpen,
  onRefresh,
  onSettled,
  children,
}: {
  src: string;
  alt: string;
  /** true = watermarked preview of an unkept image (blur + toasts); false = kept/clean image */
  preview: boolean;
  fit?: "cover" | "contain";
  /** CSS aspect-ratio, e.g. "3/4" (default "2/3"); ignored with `fill` */
  ratio?: string;
  /** fill the nearest positioned parent instead of sizing by aspect ratio */
  fill?: boolean;
  className?: string;
  style?: CSSProperties;
  /** click/tap on the image, e.g. open a lightbox */
  onOpen?: () => void;
  /** fetch fresh image URLs (refetch the shoot); called once when the image fails to load */
  onRefresh?: () => unknown;
  /** the image is decoded and shown, or gave up loading */
  onSettled?: () => void;
  /** Overlays drawn above the shield (badges, a before/after slider) */
  children?: ReactNode;
}) {
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const refreshed = useRef(false);
  const refresh = useRef(onRefresh);
  const settled = useRef(onSettled);
  // Keep the latest callback without re-running the load effect (refs may only be written outside render)
  useEffect(() => {
    refresh.current = onRefresh;
    settled.current = onSettled;
  }, [onRefresh, onSettled]);

  useEffect(() => registerProtectedImage(preview), [preview]);

  useEffect(() => {
    let alive = true;
    setState("loading");
    const img = new Image();
    const settle = (next: "ok" | "error") => {
      if (!alive) return;
      setState(next);
      settled.current?.();
    };
    img.onload = () => void img.decode().catch(() => {}).then(() => settle("ok"));
    img.onerror = () => {
      if (!alive) return;
      if (!refreshed.current && refresh.current) {
        refreshed.current = true; // the signed link may have expired: get a fresh one, once
        Promise.resolve(refresh.current()).finally(() => alive && setAttempt((a) => a + 1));
      } else settle("error");
    };
    img.src = src;
    return () => {
      alive = false;
      img.onload = img.onerror = null;
    };
  }, [src, attempt]);

  const retry = () => {
    refreshed.current = true;
    setState("loading");
    Promise.resolve(refresh.current?.()).finally(() => setAttempt((a) => a + 1));
  };

  return (
    <div
      role="img"
      aria-label={alt}
      aria-busy={state === "loading"}
      className={`protected-image ${fill ? "absolute inset-0" : "relative w-full"} overflow-hidden ${className}`}
      data-preview={preview ? "true" : "false"}
      style={{ aspectRatio: fill ? undefined : (ratio ?? "2/3"), ...style }}
      draggable={false}
      onDragStart={stop}
      onContextMenu={stop}
    >
      {state === "ok" ? (
        <div
          aria-hidden
          className="protected-image__pic absolute inset-0"
          style={{
            backgroundImage: `url(${JSON.stringify(src)})`,
            backgroundSize: fit,
            backgroundPosition: "center",
            backgroundRepeat: "no-repeat",
          }}
        />
      ) : (
        state === "loading" && <div aria-hidden className="absolute inset-0 animate-pulse bg-slate-200/70" />
      )}
      {/* "Save image as", drag and long-press all land here: a transparent div, not the picture */}
      <div
        aria-hidden
        className={`protected-image__shield absolute inset-0 ${onOpen && state === "ok" ? "cursor-zoom-in" : ""}`}
        draggable={false}
        onContextMenu={stop}
        onClick={state === "ok" ? onOpen : undefined}
      />
      <div aria-hidden className="protected-image__print">
        {preview ? "Printing is disabled for previews" : "Download the image to print it"}
      </div>
      {state === "error" && (
        <div className="absolute inset-0 flex items-center justify-center p-3">
          <button
            type="button"
            onClick={retry}
            className="rounded-full bg-white/90 px-3 py-1.5 text-xs font-medium text-ink shadow hover:bg-white"
          >
            Preview unavailable - retry
          </button>
        </div>
      )}
      {children}
    </div>
  );
}

/** Full-screen view of the same image the card shows (the watermarked preview while unkept, never the original). */
export function ImageLightbox({
  src,
  alt,
  preview,
  onClose,
  comparison,
}: {
  src: string;
  alt: string;
  preview: boolean;
  onClose: () => void;
  comparison?: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (!element || element.open) return;
    const trigger = document.activeElement;
    element.showModal();
    return () => {
      element.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      aria-label={alt}
      className="m-0 h-[100dvh] max-h-none w-screen max-w-none bg-black/90 p-4 text-white backdrop:bg-black/85 open:flex open:items-center open:justify-center"
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div className={comparison ? "grid h-[84dvh] w-full max-w-6xl grid-rows-2 gap-3 sm:grid-cols-2 sm:grid-rows-1" : "relative h-[88dvh] w-[92vw]"}>
        {comparison && <figure className="flex min-h-0 flex-col gap-1">
          <figcaption className="text-sm">Model reference</figcaption>
          <div className="min-h-0 flex-1 [&>div]:h-full [&_.dc-frame]:h-full [&_.dc-frame]:aspect-auto">{comparison}</div>
        </figure>}
        {comparison ? <figure className="flex min-h-0 flex-col gap-1">
          <figcaption className="text-sm">Generated photo</figcaption>
          <div className="relative min-h-0 flex-1"><ProtectedImage src={src} alt={alt} preview={preview} fit="contain" fill /></div>
        </figure> : <ProtectedImage src={src} alt={alt} preview={preview} fit="contain" fill />}
      </div>
      <button
        type="button"
        onClick={onClose}
        aria-label="Close"
        className="absolute right-4 top-4 rounded-full bg-white/90 p-2 text-ink shadow hover:bg-white"
      >
        <X size={18} aria-hidden />
      </button>
      {preview && (
        <p className="absolute bottom-4 left-1/2 -translate-x-1/2 text-center text-xs text-white/80">
          Preview · download for full quality
        </p>
      )}
    </dialog>
  );
}

/** The line under an unkept image. */
export function PreviewCaption({ className = "" }: { className?: string }) {
  return (
    <p className={`text-xs text-ink-mute ${className}`}>Preview · download for full quality</p>
  );
}
