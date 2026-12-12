"use client";

import { useQuery } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Bookmark, Camera, Check, Home, Menu, Settings, Shirt, User, Workflow, X, type LucideIcon } from "lucide-react";
import { getCredits, getSiteImages, siteImageUrl } from "@/lib/studio-api";
import { SITE_IMAGES, type SiteImageId } from "@/config/site-images";
import { api, tokenStore } from "@/lib/api";
import { useDrawer } from "@/components/useDrawer";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

/** Fixed aspect-ratio image box so nothing jumps while loading. */
export function Img({ src, alt, ratio = "3/4", className, fit = "cover", sizes = "300px" }: {
  src: string; alt: string; ratio?: string; className?: string; fit?: "cover" | "contain"; sizes?: string;
}) {
  return (
    <div className={cx("relative overflow-hidden rounded-[14px] bg-sp-inset", className)} style={{ aspectRatio: ratio }}>
      <Image src={src} alt={alt} fill sizes={sizes} className={fit === "cover" ? "object-cover" : "object-contain"} />
    </div>
  );
}

/** Uploaded CMS image for a slot, or the slot's bundled fallback. */
export function useSiteImages() {
  return useQuery({ queryKey: ["site-images"], queryFn: getSiteImages, staleTime: 5 * 60_000 });
}

export function SiteImg({ slot, alt, ratio, ...rest }: { slot: SiteImageId; alt: string; ratio?: string; className?: string; fit?: "cover" | "contain"; sizes?: string }) {
  const versions = useSiteImages().data;
  const def = SITE_IMAGES[slot];
  const v = versions?.[slot];
  return <Img src={v ? siteImageUrl(slot, v) : def.fallback} alt={alt} ratio={ratio ?? def.ratio} {...rest} />;
}

/** White circle with a dark stroke icon. Decorative unless wrapped in a labelled button/link. */
export function IconCircle({ icon: Icon, size = 36, iconSize }: { icon: LucideIcon; size?: number; iconSize?: number }) {
  return (
    <span className="inline-flex shrink-0 items-center justify-center rounded-full bg-white on-white text-[#0B0B0D]" style={{ width: size, height: size }}>
      <Icon size={iconSize ?? Math.round(size * 0.45)} strokeWidth={2} color="#0B0B0D" aria-hidden />
    </span>
  );
}

/** Phone-style tile: 52px icon circle with a label under it. */
export function ActionTile({ icon, label, href, onClick }: { icon: LucideIcon; label: string; href?: string; onClick?: () => void }) {
  const inner = (
    <>
      <IconCircle icon={icon} size={52} iconSize={22} />
      <span className="text-center text-[12.5px] text-sp-text3">{label}</span>
    </>
  );
  const cls = "flex min-h-[44px] flex-col items-center gap-2 rounded-2xl p-2 hover:bg-sp-inset";
  return href ? <Link href={href} className={cls}>{inner}</Link> : <button type="button" onClick={onClick} className={cls}>{inner}</button>;
}

export function Card({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cx("flex flex-col gap-4 card-glow rounded-[24px] p-5 sm:p-[30px]", className)}>{children}</div>;
}

export function CheckList({ label, items }: { label: string; items: string[] }) {
  return (
    <div>
      <p className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-sp-text3">{label}</p>
      <ul className="flex flex-col gap-[11px]">
        {items.map((i) => (
          <li key={i} className="flex items-center gap-2.5 text-[14px] text-[#D9DBE0]">
            <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-sp-check on-white text-[#0B0B0D]">
              <Check size={10} strokeWidth={3} aria-hidden />
            </span>
            {i}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Two-tone light heading: first part in text, second in text-3. */
export function TwoTone({ a, b, as: Tag = "h2", className }: { a: string; b: string; as?: "h1" | "h2"; className?: string }) {
  return (
    <Tag className={cx("text-[24px] font-normal", className)}>
      <span className="text-sp-text">{a}</span> <span className="text-sp-text3">{b}</span>
    </Tag>
  );
}

export function Pill({ active, onClick, children }: { active?: boolean; onClick?: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cx(
        "min-h-[44px] rounded-full border px-4 text-[13px] font-medium transition",
        active ? "border-white bg-white on-white text-[#0B0B0D]" : "border-sp-control text-sp-text2 hover:text-sp-text",
      )}
    >
      {children}
    </button>
  );
}

export const btnPrimary =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full bg-white px-6 py-3.5 text-sm font-semibold on-white text-[#0B0B0D] transition hover:bg-[#E6E8EC] disabled:cursor-not-allowed disabled:opacity-40";
export const btnSecondary =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full border border-sp-control px-6 text-sm font-semibold text-sp-text transition hover:border-sp-text3";

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl bg-red-950/50 px-4 py-3 text-sm text-red-200">
      <span className="flex-1">{message}</span>
      {onRetry && <button type="button" onClick={onRetry} className={btnSecondary}>Retry</button>}
    </div>
  );
}

const NAV: { label: string; href: string; icon: LucideIcon; match: (p: string) => boolean }[] = [
  { label: "Home", href: "/", icon: Home, match: (p) => p === "/" },
  { label: "Apparel", href: "/apparel", icon: Shirt, match: (p) => p.startsWith("/apparel") },
  { label: "AI models", href: "/models", icon: User, match: (p) => p.startsWith("/models") },
  { label: "Model shoot", href: "/shoot", icon: Camera, match: (p) => p.startsWith("/shoot") },
  { label: "My looks", href: "/looks", icon: Bookmark, match: (p) => p.startsWith("/looks") },
  { label: "Studio canvas", href: "/shoots/new", icon: Workflow, match: (p) => p.startsWith("/shoots/new") },
];

function NavItem({ href, active, icon, children }: { href: string; active?: boolean; icon: LucideIcon; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cx("flex min-h-[44px] items-center gap-3 rounded-full py-1 pl-1 pr-4 text-sm font-medium", active ? "bg-sp-card text-sp-text" : "text-sp-text2 hover:text-sp-text")}
    >
      <IconCircle icon={icon} size={34} />
      {children}
    </Link>
  );
}

function NavList() {
  const path = usePathname();
  return (
      <div className="flex flex-col gap-1">
        {NAV.map((n) => <NavItem key={n.label} href={n.href} icon={n.icon} active={n.match(path)}>{n.label}</NavItem>)}
        <div className="mt-4">
          <NavItem href="/settings" icon={Settings} active={path.startsWith("/settings")}>Settings</NavItem>
        </div>
      </div>
  );
}

/** Desktop sidebar (md and up). */
function Sidebar() {
  return (
    <nav aria-label="Main" className="hidden w-60 shrink-0 p-4 md:block">
      <NavList />
    </nav>
  );
}

/** Mobile navigation: menu button + slide-in drawer, on every studio page. */
function MobileNav() {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const path = usePathname();
  useEffect(() => setOpen(false), [path]);
  useDrawer(open, close, panel, button);
  return (
    <>
      <button ref={button} type="button" aria-label="Open menu" aria-expanded={open} aria-controls="studio-menu" onClick={() => setOpen(true)} className="-m-0.5 rounded-full p-0.5 md:hidden">
        <IconCircle icon={Menu} size={40} />
      </button>
      {open && (
        <div id="studio-menu" className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button type="button" aria-label="Close menu" tabIndex={-1} onClick={close} className="absolute inset-0 bg-black/60" />
          <nav ref={panel} aria-label="Main" className="absolute inset-y-0 left-0 flex w-[min(300px,85vw)] flex-col gap-4 overflow-y-auto bg-sp-bg p-4 pb-[max(1rem,env(safe-area-inset-bottom))] pl-[max(1rem,env(safe-area-inset-left))] pt-[max(1rem,env(safe-area-inset-top))]">
            <div className="flex items-center justify-between">
              <span className="text-[22px] font-bold tracking-[2px]">ShowPic</span>
              <button type="button" aria-label="Close menu" onClick={close} className="-m-0.5 rounded-full p-0.5">
                <IconCircle icon={X} size={40} />
              </button>
            </div>
            <NavList />
          </nav>
        </div>
      )}
    </>
  );
}

export function StudioShell({ children, sidebar, breadcrumb }: {
  children: React.ReactNode;
  sidebar?: boolean;
  breadcrumb?: { label: string; href?: string }[];
}) {
  const credits = useQuery({ queryKey: ["studio-credits"], queryFn: getCredits, refetchInterval: 15_000 });
  const me = useQuery({ queryKey: ["studio-me"], queryFn: () => (tokenStore.get() ? api.me() : null), retry: false });
  const name = me.data?.name || me.data?.email || "";
  return (
    <div className="sp min-h-dvh overflow-x-clip pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] font-jakarta">
      <header className="flex min-h-16 flex-wrap items-center gap-x-3 gap-y-2 px-4 pb-3 pt-[max(0.75rem,env(safe-area-inset-top))] sm:gap-x-6 sm:px-6">
        <MobileNav />
        <Link href="/" className="inline-flex min-h-[44px] items-center text-[20px] font-bold tracking-[2px] text-sp-text sm:inline sm:min-h-0 sm:text-[22px]">ShowPic</Link>
        {breadcrumb && (
          <nav aria-label="Breadcrumb" className="order-last w-full text-[13px] text-sp-text3 sm:order-none sm:w-auto">
            <ol className="flex flex-wrap items-center gap-2">
              {breadcrumb.map((b, i) => (
                <li key={b.label} className="flex items-center gap-2">
                  {i > 0 && <span aria-hidden>/</span>}
                  {b.href ? <Link href={b.href} className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center hover:text-sp-text sm:inline sm:min-h-0 sm:min-w-0">{b.label}</Link> : <span aria-current="page" className="text-sp-text">{b.label}</span>}
                </li>
              ))}
            </ol>
          </nav>
        )}
        <div className="ml-auto flex items-center gap-2 sm:gap-3">
          <span className="whitespace-nowrap rounded-full bg-sp-card px-3 py-2.5 text-[13px] text-sp-text2 sm:px-4">{credits.data ?? 0} credits</span>
          <Link href={me.data ? "/credits" : "/login"} className="hidden min-h-[40px] items-center rounded-full bg-white px-5 text-[13px] font-semibold on-white text-[#0B0B0D] sm:inline-flex">
            Get credits
          </Link>
          <Link href={me.data ? "/settings" : "/login"} aria-label={me.data ? `Account settings: ${name}` : "Sign in"} className="-m-0.5 rounded-full p-0.5 sm:m-0 sm:p-0">
            <IconCircle icon={User} size={40} />
          </Link>
        </div>
      </header>
      <div className="flex flex-col md:flex-row">
        {sidebar && <Sidebar />}
        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
