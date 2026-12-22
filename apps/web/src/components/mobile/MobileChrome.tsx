"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Bookmark, ChevronRight, Diamond, History, Home, LayoutGrid, LogOut, Menu, Settings, Shirt, User, Wand2, type LucideIcon } from "lucide-react";
import { useDrawer } from "@/components/useDrawer";
import { useLogout } from "@/lib/auth";
import { cx } from "@/components/studio/StudioShell";

export type MobileVariant = "tab" | "tool" | "home";

const TABS: { label: string; href: string; icon: LucideIcon; match: (p: string) => boolean }[] = [
  { label: "Home", href: "/", icon: Home, match: (p) => p === "/" },
  { label: "AI models", href: "/models", icon: User, match: (p) => p.startsWith("/models") || p.startsWith("/brand-models") },
  { label: "Tools", href: "/tools", icon: LayoutGrid, match: (p) => p.startsWith("/tools") },
  { label: "Studio", href: "/studio", icon: Wand2, match: (p) => p.startsWith("/studio") || p.startsWith("/model-shoot/scenario-shoot") },
];

/** "◆ 6 credits" pill → Get credits. */
export function CreditsPill({ credits, signedIn }: { credits: number; signedIn: boolean }) {
  return (
    <Link href={signedIn ? "/credits" : "/login"} aria-label={`${credits} credits. Get credits`}
      className="m-tap flex h-11 items-center">
      <span className="flex h-9 items-center gap-1.5 rounded-full bg-[rgba(15,17,19,0.82)] px-3.5 text-[13px] font-semibold text-white backdrop-blur-md">
        <Diamond size={13} className="fill-[var(--sidebar-active)] text-[var(--sidebar-active)]" aria-hidden />
        {credits} credits
      </span>
    </Link>
  );
}

export function RoundButton({ label, icon: Icon, onClick, href, btnRef }: { label: string; icon: LucideIcon; onClick?: () => void; href?: string; btnRef?: React.Ref<HTMLButtonElement> }) {
  const inner = (
    <span className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-sp-primary shadow-[0_2px_8px_rgba(11,42,58,0.12)] backdrop-blur-md">
      <Icon size={20} aria-hidden />
    </span>
  );
  const cls = "m-tap flex h-11 w-11 items-center justify-center rounded-full";
  return href
    ? <Link href={href} aria-label={label} className={cls}>{inner}</Link>
    : <button ref={btnRef} type="button" aria-label={label} onClick={onClick} className={cls}>{inner}</button>;
}

/** Fixed mobile header. Transparent over the Home hero until `solidAfter` px scrolled; tool pages get back + history. */
export function MobileHeader({ variant, credits, signedIn, name, historyHref, solidAfter = 8 }: {
  variant: MobileVariant;
  credits: number;
  signedIn: boolean;
  name: string;
  historyHref?: string;
  solidAfter?: number;
}) {
  const [solid, setSolid] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const router = useRouter();
  useEffect(() => {
    let raf = 0;
    const onScroll = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => setSolid(window.scrollY > solidAfter));
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => { window.removeEventListener("scroll", onScroll); cancelAnimationFrame(raf); };
  }, [solidAfter]);
  const menuBtn = useRef<HTMLButtonElement>(null);
  const back = () => {
    // Slide the page out, then go back (or Home when opened directly).
    const page = document.querySelector<HTMLElement>("[data-m-page]");
    const go = () => (window.history.length > 1 ? router.back() : router.push("/"));
    if (page && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      page.classList.add("m-page-out");
      setTimeout(go, 180);
    } else go();
  };
  return (
    <>
      <header
        className={cx(
          "fixed inset-x-0 top-0 z-40 flex h-14 items-center gap-2 px-3 pt-[env(safe-area-inset-top)] [box-sizing:content-box] transition-[background-color,box-shadow] duration-300 md:hidden",
          solid ? "bg-[rgba(232,249,255,0.85)] shadow-[0_1px_0_rgba(11,42,58,0.06)] backdrop-blur-[14px]" : "bg-transparent",
        )}
      >
        {variant === "tool" ? (
          <RoundButton label="Back" icon={ArrowLeft} onClick={back} />
        ) : (
          <RoundButton label="Open menu" icon={Menu} onClick={() => setDrawer(true)} btnRef={menuBtn} />
        )}
        {variant === "tab" && <Link href="/" className="text-[19px] font-bold tracking-[2px] text-sp-onpage">ShowPic</Link>}
        <div className="ml-auto flex items-center gap-1">
          <CreditsPill credits={credits} signedIn={signedIn} />
          {variant === "tool" && <RoundButton label="Recent results" icon={History} href={historyHref ?? "/looks"} />}
        </div>
      </header>
      {variant !== "tool" && <SideDrawer open={drawer} onClose={() => setDrawer(false)} trigger={menuBtn} credits={credits} signedIn={signedIn} name={name} />}
    </>
  );
}

/** Floating pill tab bar, 12px above the safe area. */
export function BottomNav() {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="fixed inset-x-4 bottom-[calc(12px+env(safe-area-inset-bottom))] z-40 md:hidden">
      <ul className="flex h-[60px] items-center justify-between rounded-full border border-white/60 bg-[rgba(255,255,255,0.82)] p-1.5 shadow-[0_10px_30px_rgba(11,42,58,0.18)] backdrop-blur-[16px]">
        {TABS.map((t) => {
          const active = t.match(path);
          return (
            <li key={t.label} className="h-full flex-1">
              <Link href={t.href} aria-current={active ? "page" : undefined}
                className={cx("m-tap flex h-full flex-col items-center justify-center gap-0.5 rounded-full text-[11px] font-medium transition-colors duration-200",
                  active ? "bg-sp-sidebar-active text-sp-primary" : "text-sp-secondary")}>
                <t.icon size={20} strokeWidth={active ? 2.2 : 1.8} aria-hidden />
                {t.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

const DRAWER_ROWS: { label: string; href: string; icon: LucideIcon }[] = [
  { label: "My looks", href: "/looks", icon: Bookmark },
  { label: "AI models library", href: "/brand-models", icon: User },
  { label: "Apparel", href: "/apparel", icon: Shirt },
  { label: "Settings", href: "/settings", icon: Settings },
];

/** Left drawer (~80% width): account, credits card, links, logout. Tap outside or swipe left to close. */
export function SideDrawer({ open, onClose, trigger, credits, signedIn, name }: {
  open: boolean; onClose: () => void; trigger: React.RefObject<HTMLElement | null>; credits: number; signedIn: boolean; name: string;
}) {
  const panel = useRef<HTMLElement>(null);
  const path = usePathname();
  const logout = useLogout();
  // onClose is a new function each render; keep the latest in a ref so effects don't re-fire.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const close = useCallback(() => onCloseRef.current(), []);
  useDrawer(open, close, panel, trigger);
  // Close on navigation only (not on every render).
  useEffect(() => { close(); }, [path, close]);
  const [dx, setDx] = useState(0);
  const start = useRef<{ x: number; y: number } | null>(null);
  return (
    <div className={cx("fixed inset-0 z-50 md:hidden", !open && "pointer-events-none")} role="dialog" aria-modal="true" aria-label="Menu" aria-hidden={!open} inert={!open || undefined}>
      <button type="button" aria-label="Close menu" tabIndex={-1} onClick={close}
        className={cx("absolute inset-0 bg-[rgba(11,42,58,0.4)] transition-opacity duration-300", open ? "opacity-100" : "opacity-0")} />
      <nav
        ref={panel}
        aria-label="Account"
        onPointerDown={(e) => { start.current = { x: e.clientX, y: e.clientY }; }}
        onPointerMove={(e) => {
          if (!start.current) return;
          const x = e.clientX - start.current.x;
          if (Math.abs(x) > Math.abs(e.clientY - start.current.y)) setDx(Math.min(0, x));
        }}
        onPointerUp={() => { if (dx < -70) close(); start.current = null; setDx(0); }}
        onPointerCancel={() => { start.current = null; setDx(0); }}
        className={cx(
          "sp-panel absolute inset-y-0 left-0 flex w-[80vw] max-w-[320px] flex-col gap-4 overflow-y-auto rounded-r-[24px] bg-[#F7FAFA] px-4 shadow-[0_12px_40px_rgba(11,42,58,0.25)] transition-transform duration-300 [transition-timing-function:cubic-bezier(.22,1,.36,1)]",
          "pb-[max(16px,env(safe-area-inset-bottom))] pt-[max(16px,env(safe-area-inset-top))]",
          open ? "translate-x-0" : "-translate-x-full",
        )}
        style={dx ? { transform: `translateX(${dx}px)`, transition: "none" } : undefined}
      >
        <Link href={signedIn ? "/settings" : "/login"} className="m-tap flex min-h-[48px] items-center gap-3 rounded-2xl px-1 text-[17px] font-semibold text-sp-primary">
          {signedIn ? (
            <>
              <span className="flex h-10 w-10 items-center justify-center rounded-full bg-sp-sidebar-active text-[15px] font-bold uppercase">{name.slice(0, 1) || "U"}</span>
              <span className="min-w-0 flex-1 truncate">{name}</span>
            </>
          ) : <span className="flex-1">Log in</span>}
          <ChevronRight size={18} aria-hidden className="text-sp-secondary" />
        </Link>

        <div className="relative overflow-hidden rounded-[20px] bg-[#0F1113] p-4 text-white">
          <div aria-hidden className="absolute -right-10 -top-10 h-32 w-32 rounded-full bg-[var(--sidebar-active)] opacity-30 blur-2xl" />
          <p className="text-[15px] font-bold tracking-[2px] text-[var(--sidebar-active)]">ShowPic</p>
          <p className="mt-1 flex items-center gap-1.5 text-[22px] font-semibold">
            <Diamond size={16} className="fill-[var(--sidebar-active)] text-[var(--sidebar-active)]" aria-hidden />{credits} credits
          </p>
          <Link href={signedIn ? "/credits" : "/login"} className="m-tap mt-3 flex h-11 items-center justify-center rounded-full bg-sp-sidebar-active text-[14px] font-semibold !text-[#0F1113]">Get credits</Link>
          <p className="mt-2 text-center text-[12px] text-white/70">Get 50% extra credits on your first pack</p>
        </div>

        <ul className="divide-y divide-[rgba(15,17,19,0.08)]">
          {DRAWER_ROWS.map((r) => (
            <li key={r.label}>
              <Link href={r.href} className="m-tap flex min-h-[52px] items-center gap-3 px-1 text-[15px] text-sp-primary">
                <r.icon size={20} className="text-sp-secondary" aria-hidden />
                <span className="flex-1">{r.label}</span>
                <ChevronRight size={18} className="text-sp-secondary" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
        {signedIn && (
          <button type="button" onClick={logout} className="m-tap mt-auto flex min-h-[48px] items-center gap-3 px-1 text-[15px] text-sp-secondary">
            <LogOut size={20} aria-hidden /> Log out
          </button>
        )}
      </nav>
    </div>
  );
}
