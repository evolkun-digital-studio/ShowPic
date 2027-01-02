"use client";

import { useEffect, useState, type CSSProperties } from "react";
import { useReferencePreview } from "@/components/workspace/Workspace";
import type { StyleLibraryEntry } from "@/lib/api";

const SEGMENTS = Array.from({ length: 12 }, (_, i) => i);
/** Matches the .dc-generating fade in workspace.css, plus a little slack. */
const FADE_MS = 550;

/** Covers the nearest positioned parent while an image is generated: the shoot's own model photo, blurred, behind a
 * spinner. When `active` turns false it fades out over whatever is underneath and removes itself, so the caller must
 * have the result painted by then. The blur is CSS only; no image data is changed. */
export function GenerationLoading({ active, reference, src, message }: {
  active: boolean;
  /** The chosen model photo. Shares its request with every other place that shows it. */
  reference?: StyleLibraryEntry;
  /** Used when there is no reference, e.g. the photo an image tool is working on. */
  src?: string | null;
  /** A stage the back end actually reported. */
  message?: string;
}) {
  const [mounted, setMounted] = useState(active);
  if (active && !mounted) setMounted(true);
  useEffect(() => {
    if (active) return;
    const timer = setTimeout(() => setMounted(false), FADE_MS);
    return () => clearTimeout(timer);
  }, [active]);
  if (!mounted) return null;
  return (
    <div className="dc-generating" data-leaving={!active || undefined}>
      <Backdrop reference={reference} src={src} />
      <div className="dc-generating-label">
        <span className="dc-roller" aria-hidden>
          {SEGMENTS.map((i) => <i key={i} style={{ "--i": i } as CSSProperties} />)}
        </span>
        <div>
          <strong>GENERATING</strong>
          {message && <small>{message}</small>}
        </div>
      </div>
    </div>
  );
}

function Backdrop({ reference, src }: { reference?: StyleLibraryEntry; src?: string | null }) {
  const preview = useReferencePreview(reference);
  // Signed links change on every poll: keep the first one so the backdrop never reloads.
  const [first, setFirst] = useState(src);
  if (!first && src) setFirst(src);
  const image = reference ? preview.src : first;
  const [loaded, setLoaded] = useState<string>();
  if (!image) return null;
  return (
    <div className="dc-generating-backdrop" data-loaded={loaded === image || undefined} aria-hidden>
      <div className="dc-generating-photo" style={{ backgroundImage: `url(${JSON.stringify(image)})` }} />
      {/* Only reports when the photo has loaded, so the backdrop can fade in. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={image} alt="" hidden onLoad={() => setLoaded(image)} />
    </div>
  );
}
