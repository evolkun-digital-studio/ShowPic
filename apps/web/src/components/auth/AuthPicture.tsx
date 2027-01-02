"use client";

import { useState, type CSSProperties } from "react";
import { DEFAULT_IMAGE_SRC, DEFAULT_PICTURE, cropStyle, devicePicture, pictureSrc, type AuthPictures, type Picture } from "@/lib/auth-page";
import styles from "./auth.module.css";

/** The cropped photo, filling its (positioned, overflow-hidden) parent. Renders nothing for "none". */
export function AuthPicture({ picture, base, priority, style }: { picture: Picture; base?: string; priority?: boolean; style?: CSSProperties }) {
  const [failed, setFailed] = useState("");
  const wanted = pictureSrc(picture.image, base);
  if (!wanted) return null;
  // An upload that cannot be loaded gives way to the bundled photo, never to a broken image
  const broken = failed === wanted;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- uploads are already resized WebP served by the API
    <img
      src={broken ? DEFAULT_IMAGE_SRC : wanted}
      alt=""
      draggable={false}
      fetchPriority={priority ? "high" : undefined}
      decoding="async"
      onError={() => setFailed(wanted)}
      style={{ position: "absolute", inset: 0, width: "100%", height: "100%", maxWidth: "none", ...cropStyle(broken ? DEFAULT_PICTURE : picture), ...style }}
    />
  );
}

// An empty source must still match its media query, otherwise the browser uses the next photo.
const EMPTY = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";

export function ResponsiveAuthPicture({ pictures }: { pictures: AuthPictures }) {
  const [failed, setFailed] = useState<string[]>([]);

  function source(picture: Picture) {
    const url = pictureSrc(picture.image);
    const fallback = url && failed.includes(url);
    return { url: fallback ? DEFAULT_IMAGE_SRC : url ?? EMPTY, crop: cropStyle(fallback ? DEFAULT_PICTURE : picture) };
  }

  const desktop = source(devicePicture(pictures, "desktop"));
  const tablet = source(devicePicture(pictures, "tablet"));
  const mobile = source(devicePicture(pictures, "mobile"));
  const crop = {
    "--desktop-position": desktop.crop.objectPosition,
    "--desktop-transform": desktop.crop.transform ?? "none",
    "--tablet-position": tablet.crop.objectPosition,
    "--tablet-transform": tablet.crop.transform ?? "none",
    "--mobile-position": mobile.crop.objectPosition,
    "--mobile-transform": mobile.crop.transform ?? "none",
  } as CSSProperties;

  return (
    <div className={styles.visual} data-empty={mobile.url === EMPTY} aria-hidden>
      <picture>
        <source media="(width < 768px)" srcSet={mobile.url} />
        <source media="(width < 1024px)" srcSet={tablet.url} />
        <img src={desktop.url} alt="" className={styles.responsivePhoto} style={crop} draggable={false}
          decoding="async" fetchPriority="high" onError={({ currentTarget }) => {
            const url = new URL(currentTarget.currentSrc || currentTarget.src).pathname;
            if (url && url !== DEFAULT_IMAGE_SRC) setFailed((current) => current.includes(url) ? current : [...current, url]);
          }} />
      </picture>
    </div>
  );
}
