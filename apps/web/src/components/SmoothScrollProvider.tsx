"use client";

import Lenis from "lenis";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";

export function SmoothScrollProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const instance = useRef<Lenis | null>(null);

  useEffect(() => {
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let cleanup = () => {};
    const configure = () => {
      cleanup();
      if (motion.matches) return;
      const lenis = new Lenis({ lerp: 0.1, wheelMultiplier: 1, smoothWheel: true, syncTouch: false });
      instance.current = lenis;
      let frame = 0;
      const raf = (time: number) => { lenis.raf(time); frame = requestAnimationFrame(raf); };
      frame = requestAnimationFrame(raf);
      const syncModal = () => {
        if (document.querySelector('[aria-modal="true"]:not([aria-hidden="true"])')) lenis.stop();
        else lenis.start();
      };
      const observer = new MutationObserver(syncModal);
      observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["aria-hidden", "aria-modal"] });
      syncModal();
      const onAnchor = (event: MouseEvent) => {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = (event.target as Element).closest<HTMLAnchorElement>("a[href]");
        if (!link || link.target || link.hasAttribute("download")) return;
        const url = new URL(link.href, location.href);
        if (url.origin !== location.origin || url.pathname !== location.pathname || url.search !== location.search || !url.hash) return;
        let target: HTMLElement | null;
        try { target = document.getElementById(decodeURIComponent(url.hash.slice(1))); } catch { return; }
        if (!target) return;
        event.preventDefault();
        history.pushState(null, "", url.hash);
        lenis.scrollTo(target, { offset: -80 });
      };
      document.addEventListener("click", onAnchor);
      cleanup = () => {
        document.removeEventListener("click", onAnchor);
        observer.disconnect();
        cancelAnimationFrame(frame);
        lenis.destroy();
        instance.current = null;
      };
    };
    configure();
    motion.addEventListener("change", configure);
    return () => { motion.removeEventListener("change", configure); cleanup(); };
  }, []);

  useEffect(() => { instance.current?.scrollTo(0, { immediate: true }); }, [pathname]);
  return children;
}
