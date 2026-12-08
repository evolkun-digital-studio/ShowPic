import Link from "next/link";

const STEPS = [
  ["Upload one garment photo", "Front shot on any plain background. Add back and detail shots for logos and prints."],
  ["Confirm what we read", "Colours, pattern and must-keep details become hard rules for every image."],
  ["Keep what you like", "Each image is checked for colour accuracy. You only pay for the images you keep."],
];

export default function Landing() {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
        <span className="font-display text-xl">Studio</span>
        <div className="flex gap-3 text-sm">
          <Link href="/login" className="rounded-lg px-4 py-2 text-ink-soft hover:text-ink">
            Sign in
          </Link>
          <Link href="/signup" className="rounded-lg bg-ink px-4 py-2 font-medium text-white hover:bg-ink-soft">
            Start free
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6">
        <section className="py-24">
          <p className="mb-4 text-sm font-medium uppercase tracking-widest text-accent">AI photo studio for fashion brands</p>
          <h1 className="max-w-3xl font-display text-5xl leading-tight text-ink md:text-6xl">
            On-model photos from one garment shot. Every colour and detail kept.
          </h1>
          <p className="mt-6 max-w-xl text-lg text-ink-soft">
            Studio, lifestyle and flat-lay images for your shop in minutes. Accuracy-checked, and you pay only for
            the images you keep.
          </p>
          <Link href="/signup" className="mt-10 inline-block rounded-lg bg-ink px-6 py-3 font-medium text-white hover:bg-ink-soft">
            Get 20 free credits
          </Link>
        </section>
        <section className="grid gap-6 border-t border-line py-16 md:grid-cols-3">
          {STEPS.map(([t, d], i) => (
            <div key={t}>
              <span className="font-display text-3xl text-accent">0{i + 1}</span>
              <h2 className="mt-3 font-medium text-ink">{t}</h2>
              <p className="mt-2 text-sm text-ink-soft">{d}</p>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}
