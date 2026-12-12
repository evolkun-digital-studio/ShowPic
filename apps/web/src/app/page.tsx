"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Camera, ChevronRight, CloudUpload, Download } from "lucide-react";
import { ActionTile, Card, IconBadge, SiteImg, StudioShell, TwoTone, cx } from "@/components/studio/StudioShell";
import { EXAMPLES, HOME_IMAGES, RECOMMENDED_TOOLS, type ExamplePanel } from "@/config/studio";

const STEPS = [
  { icon: CloudUpload, title: "Show the apparel", text: "Upload a flat-lay, hanger or packshot; we clean the background and detect the category." },
  { icon: Camera, title: "Run the model shoot", text: "Choose an AI model, pose and scene." },
  { icon: Download, title: "See the look", text: "Compare garment vs. on-model, switch poses and angles, export for your store." },
];

function FeatureCard() {
  return (
    <div
      className="flex flex-col gap-4 card-glow card-light rounded-[24px] p-5 max-md:items-center max-md:text-center sm:p-[30px] md:min-h-[300px]"
    >
      <h1 className="text-[28px] font-normal leading-[1.15] md:text-[32px] md:leading-tight lg:text-[38px]">
        <span className="block text-white">From apparel</span>
        <span className="block text-sp-text3">to on-model shoot</span>
      </h1>
      <p className="text-[15px] text-sp-text2">Upload your clothes, pick an AI model, and see exactly how every piece looks when worn.</p>
      <div className="mt-auto max-md:flex max-md:flex-col max-md:items-center">
        <p className="text-[15px] font-semibold text-white">3 simple steps</p>
        <div className="mt-3 flex gap-2" aria-hidden>
          <span className="h-2.5 w-2.5 rounded-full bg-white" />
          <span className="h-2.5 w-2.5 rounded-full border border-white" />
          <span className="h-2.5 w-2.5 rounded-full border border-white" />
        </div>
        <p className="mt-3 text-[13px] text-sp-text2">Apparel → Model shoot → The look. No prompts, no photographer, no studio.</p>
      </div>
    </div>
  );
}

function ExampleRow({ panel }: { panel: ExamplePanel }) {
  const ref = useRef<HTMLDivElement>(null);
  const scroll = (dir: number) => ref.current?.scrollBy({ left: dir * 220, behavior: "smooth" });
  const [edge, setEdge] = useState({ start: true, end: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setEdge({ start: el.scrollLeft <= 1, end: el.scrollLeft + el.clientWidth >= el.scrollWidth - 1 });
    update();
    el.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => { el.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, []);
  return (
    <section className="flex flex-col gap-4 card-glow card-light rounded-[24px] p-4 sm:p-[30px] md:flex-row md:gap-5">
      <div className="flex shrink-0 flex-col md:w-[200px]">
        <h3 className="text-[20px] font-semibold">{panel.title}</h3>
        <p className="mt-2 text-[14px] text-sp-text2">{panel.text}</p>
        <div className="mt-4 hidden gap-2 md:mt-auto md:flex md:pt-4">
          <button type="button" aria-label={`Previous ${panel.title} examples`} onClick={() => scroll(-1)} disabled={edge.start} className="badge-arrow rounded-full"><IconBadge icon={ArrowLeft} size={40} /></button>
          <button type="button" aria-label={`Next ${panel.title} examples`} onClick={() => scroll(1)} disabled={edge.end} className="badge-arrow rounded-full"><IconBadge icon={ArrowRight} size={40} /></button>
        </div>
      </div>
      <div ref={ref} className="sp-scroll flex min-w-0 flex-1 snap-x snap-mandatory gap-3 overflow-x-auto max-md:-mx-4 max-md:scroll-px-4 max-md:px-4">
        {panel.images.map((im) => (
          <figure key={im.slot} className="w-[70%] shrink-0 snap-start md:w-[180px]">
            <div className="relative">
              <SiteImg slot={im.slot} alt={im.label} className="max-md:!rounded-[16px]" sizes="(max-width: 767px) 70vw, 180px" />
              {im.inset && (
                <div className="absolute bottom-2 left-2 h-[68px] w-[56px] overflow-hidden rounded-[10px] border-2 border-white bg-sp-apparel md:rounded-md md:border-sp-card">
                  <SiteImg slot={im.inset} alt="" fit="contain" className="!rounded-none !bg-sp-apparel" sizes="56px" />
                </div>
              )}
            </div>
            <figcaption className="mt-2 text-[12px] text-sp-text3">{im.label}</figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}

/** Mobile (<768px): compact Quick Shoot / Studio Canvas card. */
function CompactCard({ slot, title, text, href, cta }: { slot: "home-quick-result" | "home-canvas"; title: string; text: string; href: string; cta: string }) {
  return (
    <div className="flex flex-col gap-2 card-glow card-light rounded-[20px] p-3">
      <SiteImg slot={slot} alt="" ratio="4/5" sizes="45vw" />
      <h2 className="mt-1 text-[16px] font-semibold text-[#0F1113]">{title}</h2>
      <p className="line-clamp-2 text-[13px] text-[#5B6470]">{text}</p>
      {/* 40px pill; the ::after extends the tap target to 44px. */}
      <Link href={href} className={cx(lightCardBtn, "relative !min-h-0 h-10 !py-0 after:absolute after:-inset-y-0.5 after:inset-x-0 after:content-['']")}>{cta}</Link>
    </div>
  );
}

/** Mobile tool tiles: 2 columns, first 8 visible, the rest behind More/Less with a height transition. */
function MobileToolGrid({ tools }: { tools: typeof RECOMMENDED_TOOLS }) {
  const [more, setMore] = useState(false);
  const first = tools.slice(0, 8);
  const rest = tools.slice(8);
  const tile = (t: (typeof tools)[number]) => (
    <Link key={t.label} href={t.href}
      className="badge-host flex h-14 items-center gap-3 rounded-[16px] border border-[#E3E7EA] bg-[#F5F7F8] px-3 text-[14px] text-[#0F1113] transition-colors duration-150 hover:bg-[var(--tile-hover-bg)] active:bg-[var(--tile-hover-bg)]">
      <IconBadge icon={t.icon!} size={32} />
      <span className="min-w-0 leading-tight">{t.label}</span>
    </Link>
  );
  return (
    <div className="flex flex-col gap-2.5">
      <div className="grid grid-cols-2 gap-2.5">{first.map(tile)}</div>
      {rest.length > 0 && (
        <>
          <div className={cx("grid transition-[grid-template-rows] duration-300 ease-out", more ? "[grid-template-rows:1fr]" : "[grid-template-rows:0fr]")}>
            <div className="overflow-hidden" inert={!more || undefined}>
              <div className="grid grid-cols-2 gap-2.5">{rest.map(tile)}</div>
            </div>
          </div>
          <button type="button" aria-expanded={more} onClick={() => setMore((m) => !m)}
            className="min-h-[44px] w-full rounded-full border border-[#E3E7EA] bg-white text-sm font-semibold text-[#0F1113]">
            {more ? "Less" : "More"}
          </button>
        </>
      )}
    </div>
  );
}

// Light feature cards (Quick Shoot / Studio Canvas): same radius, padding and layout as <Card>, with the light #D8FFC5 hover glow.
const lightCard = "flex flex-col gap-4 card-glow card-light rounded-[24px] p-5 sm:p-[30px]";
const lightCardBtn =
  "mt-auto inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-full bg-[#2C2C2C] px-6 py-3.5 text-sm font-semibold !text-[#FFFFFF] transition hover:bg-[#3A3A3A] active:bg-[#1F1F1F] focus-visible:!outline focus-visible:!outline-2 focus-visible:!outline-offset-2 focus-visible:!outline-[#2C2C2C]";

export default function HomePage() {
  const imageTools = RECOMMENDED_TOOLS.filter((t) => t.image);
  const tileTools = RECOMMENDED_TOOLS.filter((t) => t.icon);
  return (
    <StudioShell sidebar>
      <div className="home-page mx-auto flex max-w-[1120px] flex-col gap-7 px-4 py-4 md:gap-11 md:px-8 md:py-6">
        {/* Mobile hero: feature card, then Quick Shoot / Studio Canvas side by side. */}
        <div className="flex flex-col gap-3 md:hidden">
          <FeatureCard />
          <div className="grid grid-cols-2 gap-3">
            <CompactCard slot="home-quick-result" title="Quick Shoot" text="Upload one garment, pick a model, get a full on-model shoot." href="/shoot" cta="Start" />
            <CompactCard slot="home-canvas" title="Studio Canvas" text="Shoot a whole collection: many garments, models and scenes." href="/shoots/new" cta="New canvas" />
          </div>
        </div>
        <div className="hidden gap-[18px] md:grid [grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr))]">
          <FeatureCard />
          <div className={lightCard}>
            <div className="flex items-center gap-3">
              <SiteImg slot="home-quick-garment" alt="Garment packshot" fit="contain" className="w-[90px] shrink-0 !bg-sp-apparel" sizes="90px" />
              <ArrowRight size={18} className="shrink-0 text-[#8A929C]" aria-hidden />
              <SiteImg slot="home-quick-result" alt="On-model result" className="w-[120px] shrink-0" sizes="120px" />
            </div>
            <h2 className="text-[20px] font-semibold text-[#0F1113]">Quick Shoot</h2>
            <p className="text-[14px] text-[#5B6470]">Upload one garment, pick a model, get a full on-model shoot.</p>
            <Link href="/shoot" className={lightCardBtn}>Start shooting</Link>
          </div>
          <div className={lightCard}>
            <SiteImg slot="home-canvas" alt="Collection preview" sizes="360px" />
            <h2 className="text-[20px] font-semibold text-[#0F1113]">Studio Canvas</h2>
            <p className="text-[14px] text-[#5B6470]">Shoot a whole collection: many garments, models and scenes.</p>
            <Link href="/shoots/new" className={lightCardBtn}>New canvas</Link>
          </div>
        </div>

        <section>
          <TwoTone a="How it" b="works" className="mb-4 max-md:mb-3 max-md:!text-[20px]" />
          {/* Mobile: swipeable row, 78vw cards so the next one peeks. md+: three columns. */}
          <div className="sp-scroll -mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 md:mx-0 md:grid md:grid-cols-3 md:gap-[18px] md:overflow-visible md:px-0">
            {STEPS.map((s, i) => (
              <Card key={s.title} className="card-light badge-host w-[78vw] shrink-0 snap-start !gap-3 !p-4 md:w-auto md:!gap-4 md:!p-[22px]">
                <SiteImg slot={HOME_IMAGES.steps[i]} alt={s.title} fit={i === 0 ? "contain" : "cover"} className={cx(i === 0 && "!bg-sp-apparel", "md:hidden")} ratio="4/3" sizes="78vw" />
                <SiteImg slot={HOME_IMAGES.steps[i]} alt={s.title} fit={i === 0 ? "contain" : "cover"} className={cx(i === 0 && "!bg-sp-apparel", "max-md:hidden")} sizes="(max-width: 1023px) 30vw, 340px" />
                <div className="flex items-center gap-3">
                  <IconBadge icon={s.icon} size={40} />
                  <span className="text-[12px] font-semibold tracking-wider text-sp-text3">STEP {i + 1}</span>
                </div>
                <h3 className="text-[18px] font-semibold">{s.title}</h3>
                <p className="text-[14px] text-sp-text2 max-md:line-clamp-2">{s.text}</p>
              </Card>
            ))}
          </div>
        </section>

        <section>
          <TwoTone a="Recommended" b="tools" className="mb-4 max-md:mb-3 max-md:!text-[20px]" />
          {/* Mobile: full-width list rows + 2-column tool tiles. */}
          <div className="flex flex-col gap-2.5 md:hidden">
            {imageTools.map((t) => (
              <Link key={t.label} href={t.href} className="flex h-[72px] items-center gap-3 overflow-hidden rounded-[16px] border border-[#E3E7EA] bg-[#F5F7F8] pr-3 transition-colors active:bg-[var(--tile-hover-bg)]">
                <SiteImg slot={t.image!} alt="" ratio="4/3" className="h-full w-[96px] shrink-0 !rounded-[12px]" sizes="96px" />
                <span className="min-w-0 flex-1 text-[15px] font-semibold text-[#0F1113]">{t.label}</span>
                <ChevronRight size={18} className="shrink-0 text-[#5B6470]" aria-hidden />
              </Link>
            ))}
            <div className="mt-1"><MobileToolGrid tools={tileTools} /></div>
          </div>
          <div className="hidden grid-cols-2 gap-3 sm:gap-[18px] md:grid lg:grid-cols-4">
            {imageTools.map((t) => (
              <Link key={t.label} href={t.href} className="group flex flex-col gap-3 card-glow card-light rounded-[22px] !border-0 p-3">
                <SiteImg slot={t.image!} alt="" sizes="260px" />
                <p className="px-1 pb-1 text-[14px] font-semibold group-hover:text-white sm:text-[15px]">{t.label}</p>
              </Link>
            ))}
          </div>
          <div className="mt-[18px] hidden grid-cols-3 gap-2 card-glow card-light rounded-[24px] !border-0 p-5 md:grid lg:grid-cols-6">
            {tileTools.map((t) => <ActionTile key={t.label} icon={t.icon!} label={t.label} href={t.href} badge />)}
          </div>
        </section>

        <section className="flex flex-col gap-3 md:gap-[18px]">
          <TwoTone a="See the" b="results" className="max-md:!text-[20px]" />
          {EXAMPLES.map((p) => <ExampleRow key={p.title} panel={p} />)}
        </section>
      </div>
    </StudioShell>
  );
}
