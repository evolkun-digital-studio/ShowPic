"use client";

import { useQuery } from "@tanstack/react-query";
import { Camera, ChevronDown, Coins, House, Images, Menu, Plus, Settings, Shirt, Wand2, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, type Me } from "@/lib/api";
import { activePath, collections } from "@/lib/workspace";

export function AppShell({ me, children }: { me: Me; children: React.ReactNode }) {
  const path = usePathname();
  const gallery = activePath(path, "/gallery");
  const [expanded, setExpanded] = useState<boolean | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits, refetchInterval: 20_000 });
  useEffect(() => {
    dialog.current?.close();
  }, [path]);
  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 768px)");
    function onResize() { if (desktop.matches) dialog.current?.close(); }
    desktop.addEventListener("change", onResize);
    return () => desktop.removeEventListener("change", onResize);
  }, []);

  function nav(id: string) {
    const open = expanded ?? gallery;
    return (
      <>
        <Link href="/dashboard" className="dc-wordmark">Drapecam<span>.</span></Link>
        <Link href="/shoot" className="dc-primary dc-create" aria-current={path === "/shoot" ? "page" : undefined}>
          <Plus size={18} aria-hidden /> Create Photoshoot
        </Link>
        <nav aria-label="Workspace" className="dc-nav">
          <Link href="/dashboard" aria-current={path === "/dashboard" ? "page" : undefined}><House size={18} aria-hidden /> Home</Link>
          <Link href="/garments" aria-current={activePath(path, "/garments") ? "page" : undefined}><Shirt size={18} aria-hidden /> Garments</Link>
          <Link href="/shoots" aria-current={activePath(path, "/shoots") || activePath(path, "/looks") ? "page" : undefined}><Camera size={18} aria-hidden /> Photoshoots</Link>
          <button type="button" data-active={gallery} aria-expanded={open} aria-controls={id} onClick={() => setExpanded(!open)}>
            <Images size={18} aria-hidden /> Gallery <ChevronDown size={16} aria-hidden className={open ? "ml-auto rotate-180" : "ml-auto"} />
          </button>
          <div id={id} hidden={!open} className="dc-collections">
            {collections.map(({ slug, label }) => {
              const href = slug ? "/gallery/" + slug : "/gallery";
              return <Link key={label} href={href} aria-current={path === href ? "page" : undefined}>{label}</Link>;
            })}
          </div>
          <Link href="/model-shoot" aria-current={activePath(path, "/model-shoot") ? "page" : undefined}><Wand2 size={18} aria-hidden /> Image tools</Link>
        </nav>
        <div className="dc-account">
          <Link href="/credits" className="dc-balance" aria-current={path === "/credits" ? "page" : undefined}>
            <Coins size={17} aria-hidden /><span>{credits.data && path !== "/credits" ? credits.data.balance + " credits" : "Credits"}</span>
          </Link>
          <Link href="/settings" className="dc-user" aria-current={path === "/settings" ? "page" : undefined}>
            <span className="dc-avatar" aria-hidden>{(me.name || me.email).slice(0, 1).toUpperCase()}</span>
            <span className="min-w-0 flex-1"><strong className="block truncate">{me.name || me.email}</strong><small className="block truncate">{me.workspace_name}</small></span>
            <Settings size={17} aria-hidden />
          </Link>
        </div>
      </>
    );
  }

  return (
    <div className="dc-shell">
      <a className="dc-skip" href="#workspace-content">Skip to content</a>
      <aside className="dc-sidebar">{nav("desktop-collections")}</aside>
      <div className="dc-workspace">
        <header className="dc-mobile-header">
          <button ref={trigger} type="button" aria-label="Open navigation" aria-haspopup="dialog" aria-controls="workspace-nav" className="dc-icon" onClick={() => dialog.current?.showModal()}><Menu size={22} aria-hidden /></button>
          <Link href="/dashboard" className="dc-wordmark">Drapecam<span>.</span></Link>
        </header>
        <main id="workspace-content" tabIndex={-1} className="dc-content">{children}</main>
      </div>
      <dialog id="workspace-nav" ref={dialog} className="dc-drawer" aria-label="Workspace navigation"
        onClick={(e) => { if (e.target === e.currentTarget || (e.target as HTMLElement).closest("a")) e.currentTarget.close(); }}
        onClose={() => { if (trigger.current?.getClientRects().length) trigger.current.focus(); }}>
        <div className="dc-drawer-content">
          <button type="button" aria-label="Close navigation" className="dc-icon dc-close" onClick={() => dialog.current?.close()}><X size={21} aria-hidden /></button>
          {nav("mobile-collections")}
        </div>
      </dialog>
    </div>
  );
}
