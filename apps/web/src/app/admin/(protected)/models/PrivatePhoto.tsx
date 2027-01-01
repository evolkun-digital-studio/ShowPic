"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { modelPhoto } from "@/lib/model-identities-admin";

/** A photo behind the admin session, shown from an object URL that is released with the component. */
export function PrivatePhoto({ path, alt, className }: { path: string | null; alt: string; className: string }) {
  const [shown, setShown] = useState<{ path: string; url: string } | null>(null);
  useEffect(() => {
    if (!path) return;
    let live = true;
    let url = "";
    void modelPhoto(path).then((u) => { url = u; if (live) setShown({ path, url: u }); else URL.revokeObjectURL(u); }).catch(() => undefined);
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [path]);
  return (
    <span className={`relative block overflow-hidden bg-[#F1F1EE] ${className}`}>
      {shown && shown.path === path && <Image src={shown.url} alt={alt} fill unoptimized sizes="240px" className="object-contain" />}
    </span>
  );
}
