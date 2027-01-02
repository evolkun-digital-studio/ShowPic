"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronsUpDown, LogOut, Settings, UserPlus } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, type Me } from "@/lib/api";
import { useLogout } from "@/lib/auth";
import { initials, memberSummary } from "@/lib/workspace";

/** Account button and its card. The card is a native popover: it opens in the browser's top layer, so neither the
 * sidebar's scrolling nor the modal mobile drawer can clip or cover it, and outside clicks and Esc close it. */
export function ProfileMenu({ me, id }: { me: Me; id: string }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const logout = useLogout();
  const credits = useQuery({ queryKey: ["credits"], queryFn: api.credits });
  const name = me.name || me.email;
  const close = () => card.current?.hidePopover();

  function place() {
    const rect = trigger.current?.getBoundingClientRect();
    card.current?.style.setProperty("--menu-x", (rect?.left ?? 0) + "px");
    card.current?.style.setProperty("--menu-y", (rect?.bottom ?? 0) + "px");
  }

  useEffect(() => {
    if (!open) return;
    function follow() {
      // The sidebar and the mobile drawer swap at the breakpoint; do not leave a card open without its button.
      if (trigger.current?.getClientRects().length) place();
      else card.current?.hidePopover();
    }
    window.addEventListener("resize", follow);
    window.addEventListener("scroll", follow, true);
    return () => {
      window.removeEventListener("resize", follow);
      window.removeEventListener("scroll", follow, true);
    };
  }, [open]);

  return (
    <>
      <button ref={trigger} type="button" className="dc-profile" popoverTarget={id} aria-label={"Account menu: " + name}
        aria-haspopup="dialog" aria-expanded={open} aria-controls={id}>
        <span className="dc-avatar" aria-hidden>{name.slice(0, 1).toUpperCase()}</span>
        <span className="min-w-0 flex-1 truncate">{name}</span>
        <ChevronsUpDown size={16} aria-hidden className="flex-none" />
      </button>
      <div ref={card} id={id} popover="auto" role="dialog" aria-label="Account menu" tabIndex={-1} className="dc-profile-card content-surface"
        onBeforeToggle={(e) => {
          if (e.newState !== "open") return;
          place();
          trigger.current?.focus(); // Safari does not focus a clicked button, and Esc returns focus to what had it
          void credits.refetch({ cancelRefetch: false }); // a running photoshoot can return credits at any time
        }}
        onToggle={(e) => setOpen(e.newState === "open")}>
        <div className="dc-profile-id">
          <span className="dc-avatar dc-avatar-lg" aria-hidden>{initials(name)}</span>
          <div className="min-w-0 flex-1">
            <p className="dc-profile-title truncate">{name}</p>
            <p className="dc-profile-muted truncate">{memberSummary(me.role, me.member_count)}</p>
          </div>
        </div>
        <div className="dc-profile-actions">
          <Link href="/settings" className="dc-secondary" onClick={close}><Settings size={16} aria-hidden /> Settings</Link>
          {/* There is no invite flow yet. */}
          <button type="button" className="dc-secondary" disabled title="Invites are not available yet"><UserPlus size={16} aria-hidden /> Invite</button>
        </div>
        <hr />
        <section aria-label="Credits" className="dc-profile-credits">
          {credits.isPending || (credits.isError && credits.isFetching) ? (
            <div role="status" aria-label="Loading credits" className="dc-profile-skeleton" />
          ) : credits.isError ? (
            <p role="alert" className="dc-profile-line dc-profile-muted">
              Couldn&apos;t load credits
              <button type="button" className="dc-profile-retry" onClick={() => { card.current?.focus(); void credits.refetch(); }}>Retry</button>
            </p>
          ) : (
            // The API has one balance and no regular / rollover split, so only the total can be shown.
            <p className="dc-profile-line">
              <span className="dc-profile-title">Credits</span>
              <span className="dc-profile-left">{credits.data.balance.toLocaleString("en-US")} left</span>
            </p>
          )}
          <Link href="/credits" className="dc-secondary" onClick={close}>View plans</Link>
        </section>
        <hr />
        <p className="dc-profile-email dc-profile-muted truncate" title={me.email}>{me.email}</p>
        <button type="button" className="dc-profile-logout" onClick={() => { close(); logout(); }}><LogOut size={16} aria-hidden /> Log out</button>
      </div>
    </>
  );
}
