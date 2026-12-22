"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import { BLUR, HERO_SLIDES, MOBILE_TOOLS, QUICK_TOOLS, type MobileTool } from "@/config/mobile";
import { toolPath } from "@/config/studio";
import { cx } from "@/components/studio/StudioShell";

/** Tools left off the Home grid (still on the Tools tab). */
const HOME_HIDDEN = ["dress-try-on", "enhance-image"];

const reduced = () => typeof window !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Before | After split card (16:9) with the title under it. */
export function ToolCard({ tool, priority }: { tool: MobileTool; priority?: boolean }) {
  return (
    <Link href={tool.href} className="m-tap block">
      <div className="relative grid aspect-video grid-cols-2 gap-px overflow-hidden rounded-[12px] bg-white/70">
        {[tool.before, tool.after].map((src, i) => (
          <div key={src + i} className="relative">
            <Image src={src} alt="" fill sizes="25vw" placeholder="blur" blurDataURL={BLUR} priority={priority}
              className="object-cover" />
            <span className="absolute bottom-1 left-1 rounded-full bg-black/45 px-1.5 py-px text-[9px] font-medium text-white backdrop-blur-sm">{i ? "After" : "Before"}</span>
          </div>
        ))}
      </div>
      <p className="mt-1.5 text-[14px] font-medium leading-tight text-sp-onpage">{tool.label}</p>
    </Link>
  );
}

export function ToolGrid({ tools }: { tools: MobileTool[] }) {
  return (
    <div className="grid grid-cols-2 gap-3 px-4">
      {tools.map((t, i) => <ToolCard key={t.id} tool={t} priority={i < 2} />)}
    </div>
  );
}

function Hero() {
  const track = useRef<HTMLDivElement>(null);
  const [index, setIndex] = useState(0);
  const [offset, setOffset] = useState(0);
  const touching = useRef(false);
  // Active slide follows the scroll position (swipe or auto).
  useEffect(() => {
    const el = track.current;
    if (!el) return;
    const onScroll = () => setIndex(Math.round(el.scrollLeft / el.clientWidth));
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);
  // Auto-slide every 4s; pauses while touched.
  useEffect(() => {
    if (reduced()) return;
    const t = setInterval(() => {
      const el = track.current;
      if (!el || touching.current) return;
      const next = (Math.round(el.scrollLeft / el.clientWidth) + 1) % HERO_SLIDES.length;
      el.scrollTo({ left: next * el.clientWidth, behavior: "smooth" });
    }, 4000);
    return () => clearInterval(t);
  }, []);
  // Subtle parallax on page scroll.
  useEffect(() => {
    if (reduced()) return;
    let raf = 0;
    const onScroll = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setOffset(Math.min(window.scrollY, 320) * 0.3));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => { window.removeEventListener("scroll", onScroll); cancelAnimationFrame(raf); };
  }, []);
  return (
    <section aria-roledescription="carousel" aria-label="Featured" className="relative h-[calc(300px+env(safe-area-inset-top))] overflow-hidden">
      <div ref={track}
        onTouchStart={() => { touching.current = true; }} onTouchEnd={() => { touching.current = false; }}
        className="sp-scroll flex h-full snap-x snap-mandatory overflow-x-auto overscroll-x-contain">
        {HERO_SLIDES.map((s, i) => (
          <div key={s.cta} role="group" aria-roledescription="slide" aria-label={`${i + 1} of ${HERO_SLIDES.length}`} className="relative h-full w-full shrink-0 snap-start snap-always overflow-hidden">
            <div className="absolute inset-0" style={{ transform: `translateY(${offset}px) scale(1.08)` }}>
              <Image src={s.image} alt="" fill priority={i === 0} sizes="100vw" placeholder="blur" blurDataURL={BLUR} className="object-cover object-[center_25%]" />
            </div>
            <div className="absolute bottom-12 left-4 max-w-[62%]">
              <h2 className="text-[28px] font-bold leading-[1.12] text-white">
                <span className="block">{s.title[0]}</span>
                <span className="block">{s.title[1]}</span>
              </h2>
              <Link href={s.href} tabIndex={index === i ? 0 : -1}
                className="m-tap mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-full bg-sp-sidebar-active px-4 text-[13px] font-semibold !text-[#0F1113]">
                {s.cta} <ArrowRight size={15} aria-hidden />
              </Link>
            </div>
            {s.before && (
              <div aria-hidden className="absolute bottom-12 right-4 h-[120px] w-[110px]">
                <div className="absolute left-0 top-0 h-[92px] w-[68px] -rotate-6 overflow-hidden rounded-[12px] border-2 border-white bg-sp-apparel">
                  <Image src={s.before} alt="" fill sizes="68px" className="object-contain" />
                </div>
                <div className="absolute bottom-0 right-0 h-[100px] w-[74px] rotate-3 overflow-hidden rounded-[12px] border-2 border-white">
                  <Image src={s.image} alt="" fill sizes="74px" className="object-cover" />
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="absolute bottom-5 left-1/2 flex -translate-x-1/2 gap-1.5">
        {HERO_SLIDES.map((s, i) => (
          <button key={s.cta} type="button" aria-label={`Show slide ${i + 1}`} aria-current={index === i}
            onClick={() => track.current?.scrollTo({ left: i * track.current.clientWidth, behavior: reduced() ? "auto" : "smooth" })}
            className="flex h-6 items-center">
            <span className={cx("block h-1.5 rounded-full transition-all duration-300", index === i ? "w-5 bg-white" : "w-1.5 bg-white/55")} />
          </button>
        ))}
      </div>
    </section>
  );
}

/** 4 quick tools below the hero. */
function QuickTools() {
  return (
    <>
      <div aria-hidden className="h-px" />
      <nav aria-label="Quick tools" style={{ gridTemplateColumns: `repeat(${QUICK_TOOLS.length}, minmax(0, 1fr))` }}
        className="relative grid px-2 py-2">
        {QUICK_TOOLS.map((q) => (
          <Link key={q.id} href={toolPath(q.id)} className="m-tap relative flex min-h-[64px] flex-col items-center justify-center gap-1.5 rounded-2xl text-center">
            <q.icon size={28} strokeWidth={1.6} className="text-sp-onpage" aria-hidden />
            <span className="text-[12px] leading-tight text-sp-onpage">{q.label}</span>
            {q.badge && <span className="absolute right-2 top-0 rounded-full bg-sp-sidebar-active px-1.5 py-px text-[9px] font-bold text-[#0F1113]">{q.badge}</span>}
          </Link>
        ))}
      </nav>
    </>
  );
}

export function MobileFooter() {
  return (
    <footer className="mt-10 px-4 text-center text-[12px] text-sp-onpage2">
      <p className="text-[16px] font-bold tracking-[2px] text-sp-onpage">ShowPic</p>
      <nav aria-label="Footer" className="mt-2 flex flex-wrap items-center justify-center gap-x-1">
        {[["Pricing", "/credits"], ["Privacy", "/privacy"], ["Terms", "/terms"], ["Contact", "/contact"]].map(([l, h], i) => (
          <span key={l} className="flex items-center">
            {i > 0 && <span aria-hidden className="px-1">·</span>}
            <Link href={h} className="inline-flex min-h-[44px] items-center px-1">{l}</Link>
          </span>
        ))}
      </nav>
      <p>© {new Date().getFullYear()} ShowPic. All rights reserved.</p>
    </footer>
  );
}

export function MobileHome() {
  return (
    <div className="md:hidden">
      <Hero />
      <QuickTools />
      <section aria-label="Tools" className="pt-3">
        <ToolGrid tools={MOBILE_TOOLS.filter((t) => !HOME_HIDDEN.includes(t.id))} />
      </section>
      <MobileFooter />
    </div>
  );
}

