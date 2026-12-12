"use client";

import { useState } from "react";
import type { CSSProperties } from "react";
import type { ImageSlot } from "@/config/homepage-images";
import { assetUrl } from "@/lib/asset-url";

export function StudioImage({ image, className = "", style, priority = false }: { image: ImageSlot; className?: string; style?: CSSProperties; priority?: boolean }) {
  const primary = assetUrl(image.src);
  const [failed, setFailed] = useState<string[]>([]);
  const source = primary && !failed.includes(primary) ? primary : !failed.includes(image.fallback) ? image.fallback : undefined;
  const imageStyle: CSSProperties = { aspectRatio: /(?:^|\s)(?:aspect-|h-full)/.test(className) ? undefined : image.aspectRatio, objectFit: image.objectFit, objectPosition: image.objectPosition, ...style };
  if (!source) return <span role="img" aria-label={image.alt} className={`block visual-card ${className}`} style={imageStyle} />;
  return (
    // External R2 URLs and local SVG fallbacks do not need Next's image optimizer.
    // eslint-disable-next-line @next/next/no-img-element
    <img src={source} alt={image.alt} width={image.width} height={image.height} className={`block visual-card ${className}`} style={imageStyle} loading={priority ? "eager" : "lazy"} fetchPriority={priority ? "high" : "auto"} decoding="async" onError={() => setFailed((previous) => [...previous, source])} />
  );
}
