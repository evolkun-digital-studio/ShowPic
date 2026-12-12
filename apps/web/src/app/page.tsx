"use client";

import Link from "next/link";
import { useRef } from "react";
import { ArrowLeft, ArrowRight, Camera, CloudUpload, Download } from "lucide-react";
import { ActionTile, Card, IconCircle, SiteImg, StudioShell, TwoTone, cx } from "@/components/studio/StudioShell";
import { EXAMPLES, HOME_IMAGES, RECOMMENDED_TOOLS, type ExamplePanel } from "@/config/studio";

const STEPS = [
  { icon: CloudUpload, title: "Show the apparel", text: "Upload a flat-lay, hanger or packshot; we clean the background and detect the category." },
  { icon: Camera, title: "Run the model shoot", text: "Choose an AI model, pose and scene." },
  { icon: Download, title: "See the look", text: "Compare garment vs. on-model, switch poses and angles, export for your store." },
];

function FeatureCard() {
  return (
    <div
      className="flex min-h-[300px] flex-col gap-4 card-glow rounded-[24px] p-5 sm:p-[30px]"
    >
      <h1 className="text-[32px] font-normal leading-tight sm:text-[38px]">
        <span className="block text-white">From apparel</span>
        <span className="block text-sp-text3">to on-model shoot</span>
      </h1>
      <p className="text-[15px] text-sp-text2">Upload your clothes, pick an AI model, and see exactly how every piece looks when worn.</p>
      <div className="mt-auto">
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
  return (
    <section className="flex flex-col gap-5 card-glow rounded-[24px] p-5 sm:p-[30px] md:flex-row">
      <div className="flex shrink-0 flex-col md:w-[200px]">
        <h3 className="text-[20px] font-semibold">{panel.title}</h3>
        <p className="mt-2 text-[14px] text-sp-text2">{panel.text}</p>
        <div className="mt-4 hidden gap-2 md:mt-auto md:flex md:pt-4">
          <button type="button" aria-label={`Previous ${panel.title} examples`} onClick={() => scroll(-1)} className="rounded-full"><IconCircle icon={ArrowLeft} size={40} /></button>
          <button type="button" aria-label={`Next ${panel.title} examples`} onClick={() => scroll(1)} className="rounded-full"><IconCircle icon={ArrowRight} size={40} /></button>
        </div>
      </div>
      <div ref={ref} className="sp-scroll flex min-w-0 flex-1 snap-x gap-3 overflow-x-auto">
        {panel.images.map((im) => (
          <figure key={im.slot} className="w-[148px] shrink-0 snap-start sm:w-[180px]">
            <div className="relative">
              <SiteImg slot={im.slot} alt={im.label} />
              {im.inset && (
                <div className="absolute bottom-2 left-2 h-[68px] w-[56px] overflow-hidden rounded-md border-2 border-sp-card bg-sp-apparel">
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

// Light feature cards (Quick Shoot / Studio Canvas): same radius, padding and layout as <Card>, without the dark hover glow.
const lightCard = "flex flex-col gap-4 rounded-[24px] border border-[#E3E7EA] bg-[#F5F7F8] p-5 sm:p-[30px]";
const lightCardBtn =
  "mt-auto inline-flex min-h-[48px] w-full items-center justify-center gap-2 rounded-full bg-[#0F1113] px-6 py-3.5 text-sm font-semibold !text-[#FFFFFF] transition hover:bg-[#1F2328] active:bg-[#000000] focus-visible:!outline focus-visible:!outline-2 focus-visible:!outline-offset-2 focus-visible:!outline-[#0F1113]";

export default function HomePage() {
  const imageTools = RECOMMENDED_TOOLS.filter((t) => t.image);
  const tileTools = RECOMMENDED_TOOLS.filter((t) => t.icon);
  return (
    <StudioShell sidebar>
      <div className="mx-auto flex max-w-[1120px] flex-col gap-8 px-4 py-4 sm:gap-11 sm:px-8 sm:py-6">
        <div className="grid gap-[18px] [grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr))]">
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
          <TwoTone a="How it" b="works" className="mb-4" />
          <div className="grid gap-[18px] sm:grid-cols-3">
            {STEPS.map((s, i) => (
              <Card key={s.title} className="!p-[22px]">
                <SiteImg slot={HOME_IMAGES.steps[i]} alt={s.title} fit={i === 0 ? "contain" : "cover"} className={cx(i === 0 && "!bg-sp-apparel")} />
                <div className="flex items-center gap-3">
                  <IconCircle icon={s.icon} size={40} />
                  <span className="text-[12px] font-semibold tracking-wider text-sp-text3">STEP {i + 1}</span>
                </div>
                <h3 className="text-[18px] font-semibold">{s.title}</h3>
                <p className="text-[14px] text-sp-text2">{s.text}</p>
              </Card>
            ))}
          </div>
        </section>

        <section>
          <TwoTone a="Recommended" b="tools" className="mb-4" />
          <div className="grid grid-cols-2 gap-3 sm:gap-[18px] lg:grid-cols-4">
            {imageTools.map((t) => (
              <Link key={t.label} href={t.href} className="group flex flex-col gap-3 card-glow rounded-[22px] !border-0 p-3">
                <SiteImg slot={t.image!} alt="" sizes="260px" />
                <p className="px-1 pb-1 text-[14px] font-semibold group-hover:text-white sm:text-[15px]">{t.label}</p>
              </Link>
            ))}
          </div>
          <div className="mt-3 grid grid-cols-3 gap-1 card-glow rounded-[24px] !border-0 p-3 sm:mt-[18px] sm:gap-2 sm:p-5 sm:grid-cols-6">
            {tileTools.map((t) => <ActionTile key={t.label} icon={t.icon!} label={t.label} href={t.href} />)}
          </div>
        </section>

        <section className="flex flex-col gap-[18px]">
          <TwoTone a="See the" b="results" />
          {EXAMPLES.map((p) => <ExampleRow key={p.title} panel={p} />)}
        </section>
      </div>
    </StudioShell>
  );
}
