"use client";

import Link from "next/link";
import { ArrowUpRight, ImageOff } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Apparel, type Shoot, type StyleLibraryEntry } from "@/lib/api";
import { ProtectedImage } from "@/components/ProtectedImage";
import { scanCheck } from "@/lib/garment-scan";
import { shootHref, verification } from "@/lib/workspace";

export function WorkspaceHeading({ title, titleClassName, description, action }: { title: string; titleClassName?: string; description?: string; action?: ReactNode }) {
  return <header className="dc-heading"><div><h1 className={titleClassName}>{title}</h1>{description && <p>{description}</p>}</div>{action}</header>;
}

export function WorkspaceSection({ title, href, linkLabel, children }: { title: string; href?: string; linkLabel?: string; children: ReactNode }) {
  return <section className="dc-section"><div className="dc-section-head"><h2>{title}</h2>{href && <Link href={href} className="dc-textlink">{linkLabel ?? "View all"} <ArrowUpRight size={15} aria-hidden /></Link>}</div>{children}</section>;
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="dc-empty"><strong>{title}</strong>{children && <div>{children}</div>}</div>;
}

export function WorkspaceError({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return <div role="alert" className="dc-error"><span>{children}</span>{retry && <button className="dc-secondary" onClick={retry}>Try again</button>}</div>;
}

export function LoadingCards({ label = "Loading workspace" }: { label?: string }) {
  return <div role="status" className="dc-grid" aria-label={label}>{[0, 1, 2].map((i) => <div key={i} aria-hidden className="dc-skeleton" />)}</div>;
}

export function useLibrary(enabled = true) {
  return useQuery({ queryKey: ["style-references"], queryFn: api.styleLibrary, enabled, staleTime: 5 * 60_000 });
}

export function useGarments() {
  return useQuery({
    queryKey: ["Apparels"], queryFn: api.Apparels,
    refetchInterval: (q) => q.state.data?.some((g) => scanCheck(g).status === "pending") ? 3000 : false,
  });
}

export function usePhotoshoots() {
  return useQuery({
    queryKey: ["shoots"], queryFn: api.shoots,
    refetchInterval: (q) => q.state.data?.some((s) => ["queued", "processing"].includes(s.status) || s.outputs.some((o) => ["pending", "generating"].includes(o.status))) ? 3000 : false,
  });
}

export function FramedImage({ src, alt }: { src?: string | null; alt: string }) {
  const [loaded, setLoaded] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <div className="dc-frame" aria-busy={!!src && src !== loaded && src !== failed}>
      {src && src !== failed ? (
        // Signed and object URLs are rendered directly to preserve their access and framing.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt={alt} loading="lazy" decoding="async" onLoad={() => setLoaded(src)} onError={() => setFailed(src)} />
      ) : <span className="dc-missing"><ImageOff size={20} aria-hidden /> Image unavailable</span>}
    </div>
  );
}

/** The authorized preview of a model photo as an object URL. Every caller shares one request per photo. */
export function useReferencePreview(entry?: StyleLibraryEntry, enabled = true) {
  const preview = useQuery({
    queryKey: ["style-references", "preview", entry?.preview_url],
    queryFn: () => api.galleryReferencePreview(entry!),
    enabled: enabled && !!entry,
    staleTime: 5 * 60_000,
  });
  const [image, setImage] = useState<{ blob: Blob; src: string }>();
  useEffect(() => {
    if (!preview.data) return;
    const src = URL.createObjectURL(preview.data);
    setImage({ blob: preview.data, src });
    return () => URL.revokeObjectURL(src);
  }, [preview.data]);
  return { src: image && image.blob === preview.data ? image.src : undefined, isError: preview.isError };
}

export function ReferenceImage({ entry }: { entry: StyleLibraryEntry }) {
  const host = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const target = host.current;
    if (!target || visible) return;
    if (!window.IntersectionObserver) { setVisible(true); return; }
    const observer = new IntersectionObserver(([item]) => { if (item.isIntersecting) setVisible(true); }, { rootMargin: "250px" });
    observer.observe(target);
    return () => observer.disconnect();
  }, [visible]);
  const preview = useReferencePreview(entry, visible);
  return <div ref={host}>{preview.src ? <FramedImage src={preview.src} alt={entry.name} /> : preview.isError ? <FramedImage alt={entry.name} /> : <div className="dc-frame" aria-busy="true" aria-label={`Loading ${entry.name}`} />}</div>;
}

export function ModelCard({ entry }: { entry: StyleLibraryEntry }) {
  return (
    <article className="dc-card">
      <ReferenceImage entry={entry} />
      <div className="dc-card-body"><h3>{entry.name}</h3><Link className="dc-primary mt-2" href={shootHref(undefined, entry.id)}>Use Model <ArrowUpRight size={15} aria-hidden /></Link></div>
    </article>
  );
}

export function GarmentCard({ garment }: { garment: Apparel }) {
  const status = { ready: "Analysis complete", rejected: "Needs attention", pending: "Analysing" }[scanCheck(garment).status];
  return (
    <Link href={`/garments/${garment.id}`} className="dc-card dc-card-link content-surface">
      <FramedImage src={garment.image_url} alt={garment.name} />
      <div className="dc-card-body"><h3>{garment.name}</h3><p className="capitalize">{garment.category} · {status}</p></div>
    </Link>
  );
}

export function PhotoshootRow({ shoot }: { shoot: Shoot }) {
  const status = { queued: "Queued", processing: "Generating", done: "Ready for review", failed: "Failed" }[shoot.status];
  return <Link href={`/shoots/${shoot.id}`} className="dc-row">
    <div className="dc-row-thumb"><FramedImage src={shoot.source_url} alt="" /></div>
    <div className="min-w-0 flex-1"><strong className="block truncate">{shoot.params.reference_locked ? "Reference photoshoot" : shoot.preset_name || "Photoshoot"}</strong>
    <span>{new Date(shoot.created_at).toLocaleDateString()} · {shoot.num_images} {shoot.num_images === 1 ? "photo" : "photos"}</span></div>
    <span>{shoot.finalized ? "Finished" : status}</span><ArrowUpRight size={17} aria-hidden />
  </Link>;
}

export function RecentOutput({ shoot, output }: { shoot: Shoot; output: Shoot["outputs"][number] }) {
  return <article className="dc-card content-surface">
    <ProtectedImage src={output.image_url!} alt={`Photo ${output.position + 1}`} preview={output.preview} fit="contain" ratio="4/5" className="bg-paper" />
    <div className="dc-card-body"><h3>{verification(output.accepted, output.status, output.qa_details.quality_report)}</h3><Link className="dc-textlink" href={`/shoots/${shoot.id}#output-${output.id}`}>Review photo <ArrowUpRight size={15} aria-hidden /></Link></div>
  </article>;
}
