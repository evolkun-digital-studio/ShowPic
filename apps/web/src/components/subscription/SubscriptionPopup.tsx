"use client";

import { useIsFetching, useQueryClient, type Query } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { api } from "@/lib/api";
import { pictureSrc } from "@/lib/auth-page";
import { loginOf, session } from "@/lib/session";
import { POPUP_IMAGES, canClose, deviceFor, finishWatcher, pictureFor, present, type Device, type PopupData } from "@/lib/subscription-popup";
import { PopupCard, type PopupAction } from "./PopupCard";
import css from "./popup.module.css";

const QUIET_MS = 400; // the page counts as loaded once nothing has been fetched for this long
const LONGEST_WAIT_MS = 6000; // a slow picture or a polling page must not hold the popup back for good
const IMAGE_WAIT_MS = 3000;
const SEE_RESULT_MS = 2500; // the new images are seen before the reminder covers them
const SHOOT_QUERIES = ["shoot", "shoots", "studio-shoot"];
const EXIT_MS = 180;

const loaded = (src: string) => new Promise<void>((resolve) => {
  const image = new Image();
  image.onload = image.onerror = () => resolve();
  image.src = src;
  setTimeout(resolve, IMAGE_WAIT_MS);
});

// Lives as long as the loaded page, so moving between pages never asks again; a refresh or a new login does
let askedFor: string | null = null;

type Shown = { data: PopupData; shoot?: string };

/** Ask, load the picture, have the server count it, and only then show it. null = not now. */
async function prepare(shoot?: string): Promise<Shown | null> {
  const data = await api.popup(shoot);
  if (!data.show) return null;
  const device = deviceFor(window.innerWidth);
  const src = pictureSrc(pictureFor(data.images, device).image, POPUP_IMAGES);
  if (src) await loaded(src);
  // The server has the last word: with "once per login", a second tab or a refresh gets "no" here
  return (await api.popupEvent("impression", device, shoot)).recorded ? { data, shoot } : null;
}

/** Shows the popup after login, on whichever page that opens, and again with the credits left when a generation
 * finishes. The server decides who sees what and how often; if anything fails there
 * is simply no popup. */
export function SubscriptionPopup() {
  const client = useQueryClient();
  const busy = useIsFetching() > 0;
  const [settled, setSettled] = useState(false);
  const [open, setOpen] = useState<Shown | null>(null);
  const [finished, setFinished] = useState<string[]>([]);

  useEffect(() => {
    if (busy || settled) return;
    const timer = setTimeout(() => setSettled(true), QUIET_MS);
    return () => clearTimeout(timer);
  }, [busy, settled]);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(true), LONGEST_WAIT_MS);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    const token = loginOf(session.getToken());
    if (!settled || !token || askedFor === token) return;
    askedFor = token;
    prepare().then(setOpen).catch(() => {});
  }, [settled]);

  useEffect(() => {
    const check = finishWatcher();
    const look = (query: Query) => (SHOOT_QUERIES.includes(String(query.queryKey[0])) ? check(query.state.data) : []);
    client.getQueryCache().getAll().forEach(look);
    return client.getQueryCache().subscribe(({ query }) => {
      const ids = look(query);
      if (ids.length) setFinished((before) => [...before, ...ids]);
    });
  }, [client]);

  // Several finishing together need one reminder, about the last of them
  const latest = finished.at(-1);
  useEffect(() => {
    if (!latest || open) return;
    const timer = setInterval(() => {
      if (document.querySelector("dialog[open]")) return; // wait until they are done with what is open
      clearInterval(timer);
      setFinished([]);
      prepare(latest).then((next) => { if (next) setOpen(next); }).catch(() => {});
    }, SEE_RESULT_MS);
    return () => clearInterval(timer);
  }, [latest, open]);

  return open ? <PopupDialog key={open.shoot ?? "login"} data={open.data} shoot={open.shoot} onClosed={() => setOpen(null)} /> : null;
}

function PopupDialog({ data, shoot, onClosed }: { data: PopupData; shoot?: string; onClosed: () => void }) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const headingId = useId();
  const [device, setDevice] = useState<Device>(() => deviceFor(window.innerWidth));
  const [closing, setClosing] = useState(false);
  const done = useRef(false);
  const closable = canClose(data.display, !!present(data).secondary);

  useEffect(() => {
    const root = document.documentElement;
    const { overflow, paddingRight } = root.style;
    const bar = window.innerWidth - root.clientWidth; // keep the page from shifting when its scrollbar goes
    root.style.overflow = "hidden";
    if (bar > 0) root.style.paddingRight = `${bar}px`;
    const element = dialog.current;
    if (element && !element.open) element.showModal(); // native: the page behind is inert, focus returns on close
    heading.current?.focus();
    const resize = () => setDevice(deviceFor(window.innerWidth));
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("resize", resize);
      root.style.overflow = overflow;
      root.style.paddingRight = paddingRight;
    };
  }, []);

  function act(action: PopupAction) {
    if (done.current) return;
    done.current = true;
    const { primary, secondary, compare } = data.content;
    const href = action === "pro" ? primary.href : action === "trial" ? secondary.href : action === "compare" ? compare.href : "";
    // Comparing plans is interest in a paid plan, so it is counted with the Pro clicks
    void api.popupEvent(action === "compare" ? "pro" : action, device, shoot).catch(() => {});
    if (href && !href.startsWith("/")) return window.location.assign(href);
    setClosing(true);
    const wait = data.display.animation === "none" || matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : EXIT_MS;
    setTimeout(() => { dialog.current?.close(); if (href) router.push(href); }, wait);
  }

  function keys(event: KeyboardEvent) {
    if (event.key !== "Escape") return;
    event.preventDefault();
    if (closable) act("dismiss");
  }

  return (
    <dialog ref={dialog} aria-labelledby={headingId} onKeyDown={keys} onClose={onClosed}
      onCancel={(event) => { event.preventDefault(); if (closable) act("dismiss"); }}
      className={`${css.dialog} ${data.display.animation === "none" ? "" : closing ? css.closing : css[data.display.animation]}`}>
      <PopupCard data={data} device={device} heading={heading} headingId={headingId} onAction={act} />
    </dialog>
  );
}
