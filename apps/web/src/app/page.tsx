import Link from "next/link";
import { Reveal } from "@/components/home/Reveal";
import { Flat, GARMENTS, Look } from "@/components/home/visuals";

// Shared horizontal shell — full-width backgrounds, aligned inner content.
const SHELL = "px-4 sm:px-6 md:px-8 lg:px-10 xl:px-16";
const BTN = "inline-flex h-9 items-center rounded-full bg-[#171717] px-4 text-[13px] font-medium text-white transition hover:bg-black/80";
const BTN2 = "inline-flex h-9 items-center rounded-full border border-[#E6E6E6] bg-white px-4 text-[13px] font-medium text-[#171717] transition hover:border-[#171717]";

const [denim, jersey, sweat, track, leather, chore, band, y2k] = GARMENTS;

function Window({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <div className={`overflow-hidden rounded-xl border border-[#E6E6E6] bg-white ${className}`}>{children}</div>;
}

function Chip({ on, children }: { on?: boolean; children: React.ReactNode }) {
  return (
    <span className={`rounded-full px-2.5 py-1 text-[11px] ${on ? "bg-[#171717] text-white" : "bg-[#F2F1EF] text-[#686868]"}`}>{children}</span>
  );
}

/* ---------------- Feature demonstrations ---------------- */

function DemoOnModel() {
  return (
    <Window className="p-4 sm:p-6">
      <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 sm:gap-5">
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Garment photo</p>
          <Flat g={denim} className="aspect-square w-full rounded-lg border border-[#E6E6E6]" />
        </div>
        <span className="text-[#686868]">→</span>
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">AI model</p>
          <div className="grid grid-cols-3 gap-1.5">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className={`overflow-hidden rounded-md ${i === 2 ? "ring-2 ring-[#171717] ring-offset-1" : ""}`}>
                <Look g={GARMENTS[(i + 3) % 8]} i={i} className="aspect-[3/4] w-full" />
              </div>
            ))}
          </div>
        </div>
      </div>
      <p className="mb-2 mt-5 text-[11px] text-[#686868]">On-model results</p>
      <div className="grid grid-cols-3 gap-2 sm:gap-3">
        {[0, 1, 2].map((p) => (
          <Look key={p} g={denim} i={2} pose={p} className="aspect-[3/4] w-full rounded-lg" />
        ))}
      </div>
    </Window>
  );
}

function DemoScale() {
  const rows: [string, string][] = [
    [denim.name, "Ready"], [jersey.name, "Ready"], [sweat.name, "Ready"],
    [track.name, "Generating"], [leather.name, "Generating"], [chore.name, "Queued"],
  ];
  return (
    <Window className="grid gap-4 p-4 sm:grid-cols-[1.6fr_1fr] sm:p-5">
      <div className="grid grid-cols-3 gap-2">
        {[denim, jersey, sweat, track, leather, chore].map((g, i) => (
          <div key={g.name} className="relative">
            <Look g={g} i={i + 1} className={`aspect-[3/4] w-full rounded-lg ${i > 2 ? "opacity-40" : ""}`} />
            {i < 3 && <span className="absolute bottom-1.5 right-1.5 grid h-4 w-4 place-items-center rounded-full bg-white text-[9px]">✓</span>}
          </div>
        ))}
      </div>
      <div className="flex flex-col">
        <p className="mb-2 text-[11px] text-[#686868]">Collection · Autumn drop</p>
        <ul className="space-y-2 text-[12px]">
          {rows.map(([n, s]) => (
            <li key={n} className="flex items-center justify-between gap-2 border-b border-[#E6E6E6] pb-2">
              <span className="truncate text-[#171717]">{n}</span>
              <span className={`shrink-0 ${s === "Ready" ? "text-[#171717]" : "text-[#686868]"}`}>
                <span className={`mr-1 inline-block h-1.5 w-1.5 rounded-full ${s === "Ready" ? "bg-[#171717]" : s === "Generating" ? "bg-[#9a9a9a]" : "bg-[#E6E6E6]"}`} />
                {s}
              </span>
            </li>
          ))}
        </ul>
        <div className="mt-auto pt-4">
          <p className="text-[11px] text-[#686868]">3 of 6 ready</p>
          <div className="mt-1.5 h-1 rounded-full bg-[#F2F1EF]"><div className="h-1 w-1/2 rounded-full bg-[#171717]" /></div>
        </div>
      </div>
    </Window>
  );
}

function DemoEditorial() {
  return (
    <Window className="grid sm:grid-cols-[1.15fr_1fr]">
      <div className="relative">
        <Look g={leather} i={3} pose={1} className="aspect-[4/5] h-full w-full" />
        <span className="absolute bottom-3 left-3 rounded-md bg-white/90 px-2 py-1 text-[11px]">Street · Walking · Medium</span>
      </div>
      <div className="space-y-4 p-4 sm:p-5">
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Scene</p>
          <div className="grid grid-cols-4 gap-1.5">
            {["Studio", "Interior", "Street", "Coast"].map((s, i) => (
              <div key={s} className="text-center">
                <Look g={[track, sweat, leather, jersey][i]} i={i + 2} className={`aspect-square w-full rounded-md ${i === 2 ? "ring-2 ring-[#171717] ring-offset-1" : ""}`} />
                <span className="mt-1 block text-[10px] text-[#686868]">{s}</span>
              </div>
            ))}
          </div>
        </div>
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Pose</p>
          <div className="flex flex-wrap gap-1.5"><Chip>Standing</Chip><Chip>Seated</Chip><Chip on>Walking</Chip><Chip>Leaning</Chip></div>
        </div>
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Framing</p>
          <div className="flex flex-wrap gap-1.5"><Chip>Full length</Chip><Chip on>Medium</Chip><Chip>Detail</Chip></div>
        </div>
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Background</p>
          <div className="flex gap-1.5">
            {["#ece9e4", "#d9d4ca", "#b7c0c7", "#2b2b2b"].map((c, i) => (
              <span key={c} className={`h-5 w-5 rounded-full border border-[#E6E6E6] ${i === 1 ? "ring-2 ring-[#171717] ring-offset-1" : ""}`} style={{ background: c }} />
            ))}
          </div>
        </div>
        <div className="rounded-lg border border-[#E6E6E6] p-3 text-[12px]">
          <span className="text-[#686868]">Direction </span>Rainy London side street, 90s film look
        </div>
      </div>
    </Window>
  );
}

function DemoProduct() {
  return (
    <Window className="p-4 sm:p-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-[1fr_1.4fr]">
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Original</p>
          <div className="relative overflow-hidden rounded-lg">
            <Flat g={sweat} className="aspect-square w-full -rotate-3 scale-95 bg-[#d9d2c4]" />
          </div>
        </div>
        <div>
          <p className="mb-2 text-[11px] text-[#686868]">Studio product image</p>
          <Flat g={sweat} className="aspect-[4/3] w-full rounded-lg border border-[#E6E6E6] sm:aspect-auto sm:h-[calc(100%-1.6rem)]" />
        </div>
      </div>
      <p className="mb-2 mt-5 text-[11px] text-[#686868]">Details & framing</p>
      <div className="grid grid-cols-4 gap-2">
        {[1.8, 2.6, 1, 1.4].map((z, i) => (
          <div key={i} className="aspect-square overflow-hidden rounded-lg border border-[#E6E6E6]">
            <Flat g={sweat} className="h-full w-full" style={{ transform: `scale(${z})`, transformOrigin: ["50% 55%", "28% 30%", "50% 50%", "80% 60%"][i] }} />
          </div>
        ))}
      </div>
    </Window>
  );
}

const FEATURES = [
  { id: "on-model", h: "Every garment, on-model.", d: "Upload a garment photograph and turn it into realistic fashion photography with AI.", demo: <DemoOnModel /> },
  { id: "scale", h: "Your entire collection, ready to shoot.", d: "Create consistent fashion imagery across your collection without arranging individual photoshoots. Add each garment, then shoot it with the same model and direction.", demo: <DemoScale /> },
  { id: "editorial", h: "Editorial photoshoots.", d: "Choose your model, scene, pose and creative direction. Turn a single garment into an entire campaign.", demo: <DemoEditorial /> },
  { id: "product", h: "Product photography, simplified.", d: "Create consistent, professional product imagery for your online store.", demo: <DemoProduct /> },
];

/* ---------------- Page ---------------- */

export default function Landing() {
  return (
    <div className="scroll-smooth bg-white text-[#171717] antialiased [font-family:Inter,'Helvetica_Neue',Helvetica,Arial,sans-serif]">
      {/* Nav */}
      <header className={`sticky top-0 z-30 border-b border-[#E6E6E6] bg-white/95 backdrop-blur ${SHELL}`}>
        <nav className="flex h-16 items-center justify-between gap-6">
          <Link href="/" className="flex items-center gap-2 text-[17px] font-medium tracking-tight">
            <img src="/icon.svg" alt="" className="h-6 w-6" />
            Studio
          </Link>
          <div className="hidden items-center gap-7 text-[13px] text-[#686868] md:flex">
            <a href="#product" className="hover:text-[#171717]">Product</a>
            <a href="#how" className="hover:text-[#171717]">How it works</a>
            <a href="#models" className="hover:text-[#171717]">AI Models</a>
            <Link href="/credits" className="hover:text-[#171717]">Pricing</Link>
          </div>
          <div className="flex items-center gap-2">
            <Link href="/login" className="px-3 text-[13px] text-[#686868] hover:text-[#171717]">Log in</Link>
            <Link href="/signup" className={BTN}>Get started</Link>
          </div>
        </nav>
      </header>

      {/* Hero */}
      <section className={`${SHELL} pb-16 pt-14 lg:pb-20 lg:pt-20`}>
        <div className="grid items-center gap-10 lg:grid-cols-[0.85fr_1.15fr] lg:gap-16">
          <div>
            <h1 className="text-[40px] font-normal leading-[1.05] tracking-[-0.02em] sm:text-5xl xl:text-[58px]">
              Fashion photography, powered by AI.
            </h1>
            <p className="mt-5 max-w-md text-[16px] leading-relaxed text-[#686868]">
              Turn garment photos into on-model photography, product visuals and fashion campaigns.
            </p>
            <div className="mt-8 flex flex-wrap gap-2">
              <Link href="/signup" className={BTN}>Get started</Link>
              <Link href="/shoots/new" className={BTN2}>Explore studio</Link>
            </div>
            <p className="mt-4 text-[12px] text-[#686868]">20 free credits when you sign up.</p>
          </div>
          <Reveal>
            <div className="rounded-2xl bg-[#F2F1EF] p-3 sm:p-5">
              <div className="grid grid-cols-[1fr_1fr_1.5fr] items-end gap-2 sm:gap-4">
                <figure>
                  <Flat g={track} className="aspect-[3/4] w-full rounded-lg bg-white" />
                  <figcaption className="mt-2 text-[11px] text-[#686868]">1 · Garment photo</figcaption>
                </figure>
                <figure>
                  <Look g={GARMENTS[6]} i={4} className="aspect-[3/4] w-full rounded-lg grayscale" />
                  <figcaption className="mt-2 text-[11px] text-[#686868]">2 · AI model</figcaption>
                </figure>
                <figure>
                  <Look g={track} i={4} pose={2} className="aspect-[3/4] w-full rounded-lg" />
                  <figcaption className="mt-2 text-[11px] text-[#171717]">3 · Final on-model photo</figcaption>
                </figure>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      {/* Feature showcase */}
      <section id="product" className="scroll-mt-16 bg-[#F2F1EF]">
        {FEATURES.map((f, n) => (
          <div key={f.id} className={`${SHELL} py-12 lg:py-20 ${n ? "border-t border-black/[0.04]" : ""}`}>
            <div className="grid gap-8 lg:grid-cols-[1fr_2fr] lg:gap-16 xl:px-[4%]">
              <div className="lg:sticky lg:top-28 lg:self-start">
                <h2 className="text-[26px] font-normal leading-tight tracking-[-0.01em] lg:text-[30px]">{f.h}</h2>
                <p className="mt-3 max-w-sm text-[15px] leading-relaxed text-[#686868]">{f.d}</p>
              </div>
              <Reveal>{f.demo}</Reveal>
            </div>
          </div>
        ))}
      </section>

      {/* CTA */}
      <section className={`${SHELL} py-16 text-center lg:py-24`}>
        <h2 className="text-[30px] font-normal tracking-[-0.02em] sm:text-[40px]">Shoot your collection. Without a single shoot.</h2>
        <div className="mt-6 flex justify-center gap-2">
          <Link href="/signup" className={BTN}>Get started</Link>
          <Link href="/shoots/new" className={BTN2}>Explore studio</Link>
        </div>
      </section>

      {/* Model gallery */}
      <section id="models" className={`scroll-mt-16 bg-[#F2F1EF] ${SHELL} py-14 lg:py-20`}>
        <div className="grid items-center gap-8 lg:grid-cols-[1fr_2fr] lg:gap-16 xl:px-[4%]">
          <div>
            <h2 className="text-[26px] font-normal tracking-[-0.01em] lg:text-[30px]">Find your brand&apos;s face.</h2>
            <p className="mt-3 max-w-sm text-[15px] leading-relaxed text-[#686868]">
              Choose from diverse AI fashion models to match your brand&apos;s creative direction.
            </p>
            <Link href="/brand-models" className={`${BTN} mt-6`}>Explore AI models</Link>
          </div>
          <Reveal>
            <div className="grid grid-cols-4 gap-1.5 sm:grid-cols-6">
              {Array.from({ length: 18 }, (_, i) => (
                <Look key={i} g={GARMENTS[(i * 3) % 8]} i={i} pose={i % 3} className="aspect-[3/4] w-full rounded-md transition duration-300 hover:scale-[1.03]" />
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* Benefits */}
      <section className={`${SHELL} py-16 lg:py-24`}>
        <div className="text-center">
          <h2 className="mx-auto max-w-2xl text-[30px] font-normal tracking-[-0.02em] sm:text-[40px]">Your whole collection. On-model and on-brand.</h2>
        </div>
        <div className="mt-12 grid gap-10 md:grid-cols-3 md:gap-8 xl:px-[4%]">
          {[
            ["Create faster", "Generate fashion photography without traditional photoshoot timelines.", [jersey, jersey, jersey]],
            ["Stay on-brand", "Maintain a consistent creative direction throughout your collection.", [y2k, chore, band]],
            ["Create more", "Turn individual garments into multiple photography and advertising concepts.", [band, band, band]],
          ].map(([t, d, gs], k) => (
            <Reveal key={t as string}>
              <div className="grid grid-cols-3 gap-1.5">
                {(gs as typeof GARMENTS).map((g, j) => (
                  <Look key={j} g={g} i={k === 1 ? 5 : j + k * 2} pose={j} className="aspect-[3/4] w-full rounded-md" />
                ))}
              </div>
              <h3 className="mt-5 text-[18px] font-medium">{t as string}</h3>
              <p className="mt-2 text-[15px] leading-relaxed text-[#686868]">{d as string}</p>
            </Reveal>
          ))}
        </div>
      </section>

      {/* How to start */}
      <section id="how" className={`scroll-mt-16 bg-[#F2F1EF] ${SHELL} py-14 lg:py-20`}>
        <div className="text-center">
          <h2 className="text-[26px] font-normal tracking-[-0.01em] lg:text-[30px]">Create your next fashion campaign.</h2>
        </div>
        <div className="mt-10 grid gap-3 md:grid-cols-2">
          <Reveal className="flex flex-col overflow-hidden bg-white">
            <div className="grid grid-cols-4 bg-[#ece9e4]">
              {[denim, jersey, leather, sweat].map((g, i) => (
                <Look key={g.name} g={g} i={i * 2 + 1} pose={i} className="aspect-[3/5] w-full" />
              ))}
            </div>
            <div className="flex flex-1 flex-col items-center px-6 py-8 text-center">
              <h3 className="text-[20px] font-normal">Build your next collection campaign.</h3>
              <p className="mt-3 max-w-sm text-[14px] leading-relaxed text-[#686868]">Create cohesive fashion visuals for new collections, brand launches and advertising.</p>
              <Link href="/shoots/new" className={`${BTN} mt-6`}>Explore studio</Link>
            </div>
          </Reveal>
          <Reveal className="flex flex-col overflow-hidden bg-white">
            <div className="grid grid-cols-4 items-center gap-2 bg-[#f7f6f4] p-4">
              <Flat g={chore} className="aspect-[3/5] w-full rounded-md border border-[#E6E6E6]" />
              {[0, 1, 2].map((p) => (
                <Look key={p} g={chore} i={p + 3} pose={p} className="aspect-[3/5] w-full rounded-md" />
              ))}
            </div>
            <div className="flex flex-1 flex-col items-center px-6 py-8 text-center">
              <h3 className="text-[20px] font-normal">Upload your garments and see the results.</h3>
              <p className="mt-3 max-w-sm text-[14px] leading-relaxed text-[#686868]">Choose your models, backgrounds and creative direction to generate professional fashion images.</p>
              <Link href="/signup" className={`${BTN} mt-6`}>Get started</Link>
            </div>
          </Reveal>
        </div>
      </section>

      <footer className={`${SHELL} flex flex-wrap items-center justify-between gap-4 border-t border-[#E6E6E6] py-8 text-[12px] text-[#686868]`}>
        <span>© {new Date().getFullYear()} Studio — AI fashion photography</span>
        <div className="flex gap-5">
          <Link href="/login" className="hover:text-[#171717]">Log in</Link>
          <Link href="/signup" className="hover:text-[#171717]">Get started</Link>
        </div>
      </footer>
    </div>
  );
}
