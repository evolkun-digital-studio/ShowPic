"use client";

import { useQuery } from "@tanstack/react-query";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Bookmark, Camera, Check, Home, LogOut, Menu, Plus, Settings, Shirt, User, Workflow, X, type LucideIcon } from "lucide-react";
import { getCredits, getSiteImages, siteImageUrl } from "@/lib/studio-api";
import { SITE_IMAGES, type SiteImageId } from "@/config/site-images";
import { api, tokenStore } from "@/lib/api";
import { useLogout } from "@/lib/auth";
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
export function IconCircle({ icon: Icon, size = 36, iconSize, badge }: { icon: LucideIcon; size?: number; iconSize?: number; badge?: boolean }) {
  return (
    <span className={cx("icon-circle", badge && "icon-badge", "inline-flex shrink-0 items-center justify-center rounded-full bg-white on-white text-[#0B0B0D]")} style={{ width: size, height: size }}>
      <Icon size={iconSize ?? Math.round(size * 0.45)} strokeWidth={2} color="currentColor" aria-hidden />
    </span>
  );
}

/** Sidebar-style badge (light grey circle, dark icon; white when active/hovered). Icon stays at the sidebar's 0.45 ratio, stroke 2. */
export function IconBadge({ icon, size = 34 }: { icon: LucideIcon; size?: number }) {
  return <IconCircle icon={icon} size={size} badge />;
}

/** Phone-style tile: 52px icon circle with a label under it. */
export function ActionTile({ icon, label, href, onClick, badge }: { icon: LucideIcon; label: string; href?: string; onClick?: () => void; badge?: boolean }) {
  const inner = badge ? (
    <>
      <IconBadge icon={icon} size={52} />
      <span className="text-center text-[12.5px] !text-sp-sidebar-text transition-colors duration-150 group-hover:!text-[#0F1113]">{label}</span>
    </>
  ) : (
    <>
      <IconCircle icon={icon} size={52} iconSize={22} />
      <span className="text-center text-[12.5px] text-sp-text3">{label}</span>
    </>
  );
  const cls = badge
    ? "badge-host group flex min-h-[44px] flex-col items-center gap-2 rounded-[22px] p-2 transition-colors duration-150 hover:bg-[var(--tile-hover-bg)]"
    : "flex min-h-[44px] flex-col items-center gap-2 rounded-2xl p-2 hover:bg-sp-inset";
  return href ? <Link href={href} className={cls}>{inner}</Link> : <button type="button" onClick={onClick} className={cls}>{inner}</button>;
}

export function Card({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cx(cardCls, className)}>{children}</div>;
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

/** Shared light surface: same radius, padding, border and hover glow as the Home cards. */
export const cardCls = "flex flex-col gap-4 card-glow rounded-[24px] p-5 sm:p-[30px]";

/** Two-tone light heading: first part in text, second in text-3. */
export function TwoTone({ a, b, as: Tag = "h2", className }: { a: string; b: string; as?: "h1" | "h2"; className?: string }) {
  return (
    <Tag className={cx("text-[24px] font-normal", className)}>
      <span className="text-sp-onpage">{a}</span> <span className="text-sp-onpage2">{b}</span>
    </Tag>
  );
}

export const SectionHeading = TwoTone;

/** Page title + optional muted subtitle, styled like the Home section headings. */
export function PageTitle({ title, subtitle, action }: { title: string; subtitle?: string; action?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[30px] font-normal text-sp-onpage">{title}</h1>
        {subtitle && <p className="mt-1 text-[14px] text-sp-onpage2">{subtitle}</p>}
      </div>
      {action}
    </div>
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
        active ? "border-transparent bg-sp-sidebar-active" : "border-sp-border bg-white hover:bg-sp-sidebar-active",
      )}
    >
      {children}
    </button>
  );
}

/** Compact selectable chip (32px) shared by every tool's option groups. */
export const chipCls =
  "inline-flex h-8 items-center justify-center whitespace-nowrap rounded-full border px-3.5 py-1.5 text-[13px] font-medium transition-colors";
export function Chip({ active, onClick, children, disabled, className }: { active?: boolean; onClick?: () => void; children: React.ReactNode; disabled?: boolean; className?: string }) {
  return (
    <button
      type="button"
      aria-pressed={!!active}
      disabled={disabled}
      onClick={onClick}
      className={cx(
        chipCls,
        active ? "border-[#8CCB6E] bg-sp-sidebar-active text-sp-sidebar-active-text" : "border-[#E3E6EA] bg-white hover:bg-[#EEFFE6]",
        className,
      )}
    >
      {children}
    </button>
  );
}

export const btnPrimary =
  "btn-dark inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full px-6 py-3.5 text-sm font-semibold transition";
export const btnSecondary =
  "inline-flex min-h-[48px] items-center justify-center gap-2 rounded-full border border-sp-border bg-white px-6 text-sm font-semibold text-sp-primary transition hover:border-sp-secondary disabled:cursor-not-allowed disabled:opacity-40";
export const PillToggle = Pill;

export function PrimaryButton({ className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button {...props} className={cx(btnPrimary, className)} />;
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      <span className="flex-1">{message}</span>
      {onRetry && <button type="button" onClick={onRetry} className={btnSecondary}>Retry</button>}
    </div>
  );
}

const NAV: { label: string; href: string; icon: LucideIcon; match: (p: string) => boolean }[] = [
  { label: "Home", href: "/", icon: Home, match: (p) => p === "/" },
  { label: "Apparel", href: "/apparel", icon: Shirt, match: (p) => p.startsWith("/apparel") || p.startsWith("/garments") },
  { label: "AI models", href: "/models", icon: User, match: (p) => p.startsWith("/models") || p.startsWith("/brand-models") },
  { label: "Model shoot", href: "/model-shoot", icon: Camera, match: (p) => p.startsWith("/model-shoot") || p === "/shoot" || p.startsWith("/shoot/") || p.startsWith("/dashboard") || (p.startsWith("/shoots/") && !p.startsWith("/shoots/new")) },
  { label: "My looks", href: "/looks", icon: Bookmark, match: (p) => p.startsWith("/looks") },
  { label: "Studio canvas", href: "/shoots/new", icon: Workflow, match: (p) => p.startsWith("/shoots/new") },
];

function NavItem({ href, active, icon, children }: { href: string; active?: boolean; icon: LucideIcon; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cx("flex min-h-[44px] w-full items-center gap-3 rounded-full py-1 pl-1 pr-4 text-sm font-medium transition-colors", active ? "bg-sp-sidebar-active !text-sp-sidebar-active-text" : "text-sp-sidebar-text hover:bg-sp-sidebar-hover hover:!text-sp-sidebar-active-text")}
    >
      <IconBadge icon={icon} size={34} />
      {children}
    </Link>
  );
}

function NavList() {
  const path = usePathname();
  return (
      <div className="sidebar-nav flex flex-1 flex-col gap-1">
        {NAV.map((n) => <NavItem key={n.label} href={n.href} icon={n.icon} active={n.match(path)}>{n.label}</NavItem>)}
        <div className="mt-auto border-t border-sp-sidebar-divider pt-3">
          <NavItem href="/settings" icon={Settings} active={path.startsWith("/settings")}>Settings</NavItem>
        </div>
      </div>
  );
}

/** Desktop sidebar (md and up): floating dark panel, sticky, full height minus 16px margins. */
function Sidebar() {
  return (
    <nav
      aria-label="Main"
      className="sticky top-4 my-4 ml-4 mr-8 hidden h-[calc(100dvh-32px)] w-60 shrink-0 flex-col overflow-y-auto rounded-[24px] bg-sp-sidebar p-3 [box-shadow:var(--sidebar-shadow)] md:flex"
    >
      <Link href="/" className="block px-3 pb-6 pt-3 text-[22px] font-bold tracking-[2px] !text-sp-sidebar-active-text">ShowPic</Link>
      <NavList />
    </nav>
  );
}

/** Profile button with a small menu (Settings, Sign out). */
function ProfileMenu({ signedIn, name }: { signedIn: boolean; name: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const logout = useLogout();
  const path = usePathname();
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  if (!signedIn) {
    return <Link href="/login" aria-label="Sign in" className="flex h-11 w-11 items-center justify-center rounded-full"><IconCircle icon={User} size={40} /></Link>;
  }
  const item = "flex min-h-[44px] w-full items-center gap-3 rounded-full py-1 pl-1 pr-4 text-left text-sm font-medium text-sp-sidebar-text transition-colors hover:bg-sp-sidebar-hover hover:!text-sp-primary";
  return (
    <div ref={ref} className="relative">
      <button type="button" aria-label={`Account menu: ${name}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="flex h-11 w-11 items-center justify-center rounded-full">
        <IconCircle icon={User} size={40} />
      </button>
      {open && (
        <div role="menu" className="sp-panel absolute right-0 top-[calc(100%+8px)] z-40 w-56 rounded-[20px] border border-sp-border bg-sp-card p-2 [box-shadow:var(--sidebar-shadow)]">
          {name && <p className="truncate px-3 pb-2 pt-1 text-[12px] text-sp-secondary">{name}</p>}
          <Link role="menuitem" href="/settings" className={item}><IconBadge icon={Settings} size={34} /> Settings</Link>
          <button role="menuitem" type="button" onClick={logout} className={item}><IconBadge icon={LogOut} size={34} /> Sign out</button>
        </div>
      )}
    </div>
  );
}

/** Mobile navigation: menu button + slide-in drawer (the sidebar panel), below md. */
function MobileNav({ signedIn }: { signedIn: boolean }) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const path = usePathname();
  const logout = useLogout();
  useEffect(() => setOpen(false), [path]);
  useDrawer(open, close, panel, button);
  return (
    <>
      <button type="button" aria-label="Open menu" aria-expanded={open} onClick={() => setOpen(true)} className="flex h-11 w-11 items-center justify-center rounded-full md:hidden">
        <IconBadge icon={Menu} size={40} />
      </button>
      <div className={cx("fixed inset-0 z-50 md:hidden", !open && "pointer-events-none")} role="dialog" aria-modal="true" aria-label="Menu" aria-hidden={!open} inert={!open || undefined}>
        <button type="button" aria-label="Close menu" tabIndex={-1} onClick={() => setOpen(false)}
          className={cx("absolute inset-0 bg-[rgba(11,42,58,0.35)] transition-opacity duration-200", open ? "opacity-100" : "opacity-0")} />
        <nav
          aria-label="Main"
          // Tapping any link closes the drawer, even the current page's.
          onClick={(e) => { if ((e.target as HTMLElement).closest("a")) setOpen(false); }}
          className={cx(
            "absolute inset-y-0 left-0 flex w-[80vw] max-w-[300px] flex-col gap-4 overflow-y-auto rounded-r-[24px] bg-sp-sidebar p-4 [box-shadow:var(--sidebar-shadow)] transition-transform duration-200 ease-out",
            "pb-[max(1rem,env(safe-area-inset-bottom))] pt-[max(1rem,env(safe-area-inset-top))]",
            open ? "translate-x-0" : "-translate-x-full",
          )}
        >
          <div className="flex items-center justify-between">
            <span className="pl-2 text-[22px] font-bold tracking-[2px] text-sp-sidebar-active-text">ShowPic</span>
            <button type="button" aria-label="Close menu" onClick={() => setOpen(false)} className="flex h-11 w-11 items-center justify-center rounded-full">
              <IconBadge icon={X} size={40} />
            </button>
          </div>
          <NavList />
          {signedIn && (
            <div className="sidebar-nav">
              <button type="button" onClick={logout} className="flex min-h-[44px] w-full items-center gap-3 rounded-full py-1 pl-1 pr-4 text-left text-sm font-medium text-sp-sidebar-text transition-colors hover:bg-sp-sidebar-hover hover:!text-sp-primary">
                <IconBadge icon={LogOut} size={34} /> Sign out
              </button>
            </div>
          )}
        </nav>
      </div>
    </>
  );
}

export function StudioShell({ children, sidebar = true, breadcrumb, fit = false }: {
  children: React.ReactNode;
  sidebar?: boolean;
  /** Desktop (lg+): lock the shell to one viewport; children fill the rest of the height under the top bar. */
  fit?: boolean;
  breadcrumb?: { label: string; href?: string }[];
}) {
  const credits = useQuery({ queryKey: ["studio-credits"], queryFn: getCredits, refetchInterval: 15_000 });
  const me = useQuery({ queryKey: ["studio-me"], queryFn: () => (tokenStore.get() ? api.me() : null), retry: false });
  const name = me.data?.name || me.data?.email || "";
  const [scrolled, setScrolled] = useState(false);
  const scrollMarker = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const marker = scrollMarker.current;
    if (!marker) return;
    const observer = new IntersectionObserver(([entry]) => setScrolled(!entry.isIntersecting));
    observer.observe(marker);
    return () => observer.disconnect();
  }, []);
  return (
    <div className={cx("sp relative flex min-h-[100dvh] overflow-x-clip font-jakarta", fit && "lg:h-[100dvh] lg:overflow-hidden")}>
      <span ref={scrollMarker} aria-hidden className="pointer-events-none absolute top-1 h-px w-px" />
      {sidebar && <Sidebar />}
      <div className="flex min-w-0 flex-1 flex-col">
      <header
        className={cx(
          // Mobile: sticky 56px app bar that frosts once the page scrolls under it. md+: the original static header.
          "sticky top-0 z-30 flex h-14 items-center gap-x-2 px-4 pt-[env(safe-area-inset-top)] transition-[background-color,backdrop-filter] duration-200 [box-sizing:content-box]",
          "md:static md:h-auto md:min-h-16 md:flex-wrap md:gap-x-6 md:gap-y-2 md:bg-transparent md:px-6 md:py-3 md:pt-3 md:backdrop-blur-none",
          scrolled && "max-md:bg-[rgba(160,224,239,0.85)] max-md:backdrop-blur-[12px]",
        )}
      >
        <MobileNav signedIn={!!me.data} />
        <Link href="/" className={cx("text-[20px] font-bold tracking-[2px] text-sp-onpage md:text-[22px]", sidebar && "md:hidden")}>ShowPic</Link>
        <div className="ml-auto flex items-center gap-2 md:gap-3">
          {/* Mobile: compact chip; its "+" replaces the Get credits button. */}
          <span className="flex h-10 items-center rounded-full bg-[#0F1113] pl-3.5 text-[13px] font-semibold text-[#E8EAED] md:hidden">
            {credits.data ?? 0}
            <Link href={me.data ? "/credits" : "/login"} aria-label="Get credits" className="ml-1 flex h-11 w-10 items-center justify-center rounded-full">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-white text-[#0B0B0D]"><Plus size={14} strokeWidth={2.5} aria-hidden /></span>
            </Link>
          </span>
          <span className="hidden whitespace-nowrap rounded-full bg-[#0F1113] px-4 py-2.5 text-[13px] text-[#E8EAED] md:inline">{credits.data ?? 0} credits</span>
          <Link href={me.data ? "/credits" : "/login"} className="hidden min-h-[40px] items-center rounded-full bg-white px-5 text-[13px] font-semibold on-white text-[#0B0B0D] md:inline-flex">
            Get credits
          </Link>
          <ProfileMenu signedIn={!!me.data} name={name} />
        </div>
      </header>
      <main className={cx("min-w-0 flex-1 pb-[env(safe-area-inset-bottom)]", fit && "lg:flex lg:min-h-0 lg:flex-col")}>
        {breadcrumb && (
          <nav aria-label="Breadcrumb" className="px-4 pt-2 text-[13px] text-sp-onpage2 sm:px-8">
            <ol className="flex flex-wrap items-center gap-2">
              {breadcrumb.map((b, i) => (
                <li key={b.label} className="flex items-center gap-2">
                  {i > 0 && <span aria-hidden>/</span>}
                  {b.href ? <Link href={b.href} className="hover:text-sp-onpage hover:underline">{b.label}</Link> : <span aria-current="page" className="text-sp-onpage">{b.label}</span>}
                </li>
              ))}
            </ol>
          </nav>
        )}
        {children}
      </main>
      </div>
    </div>
  );
}
