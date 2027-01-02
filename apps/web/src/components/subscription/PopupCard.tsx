"use client";

import { Check, X } from "lucide-react";
import { useId, useLayoutEffect, useRef, type CSSProperties, type Ref } from "react";
import { AuthPicture } from "@/components/auth/AuthPicture";
import { POPUP_IMAGES, canClose, pictureFor, present, type Device, type PopupData } from "@/lib/subscription-popup";
import css from "./popup.module.css";

export type PopupAction = "pro" | "trial" | "dismiss" | "compare";

const TIGHTEST = 5;
/** Nothing in the popup scrolls. When its content is taller than the screen allows, the card is tightened one step at a
 * time until it fits; popup.module.css says what each data-fit step gives up, least important first. */
function fit(card: HTMLElement | null) {
  const content = card?.querySelector<HTMLElement>("[data-content]");
  if (!card || !content) return;
  for (let step = 0; step <= TIGHTEST; step++) {
    card.dataset.fit = String(step);
    if (content.scrollHeight <= content.clientHeight + 1) return;
  }
}

/** The popup on its dimmed stage. It fills its parent: the screen in the app, a scaled box in the admin preview. */
export function PopupCard({ data, device, base = POPUP_IMAGES, heading, headingId, onAction }: {
  data: PopupData; device: Device; base?: string; heading?: Ref<HTMLHeadingElement>; headingId?: string; onAction?: (action: PopupAction) => void;
}) {
  const fallbackId = useId();
  const view = present(data);
  const { display } = data;
  const picture = pictureFor(data.images, device);
  const card = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => fit(card.current)); // after every render: the texts may have changed
  useLayoutEffect(() => {
    const again = () => fit(card.current);
    const stage = new ResizeObserver(again);
    stage.observe(card.current!.parentElement!);
    void document.fonts.ready.then(again);
    return () => stage.disconnect();
  }, []);
  const facts = [view.credits, view.days].filter((f) => f?.title);

  return (
    <div className={css.stage} style={{ "--dim": display.overlay / 100 } as CSSProperties}>
      <div className={`${css.overlay} ${display.blur ? css.blur : ""}`} />
      <div ref={card} className={`${css.card} ${picture.image === "none" ? css.plain : ""}`}>
        {picture.image !== "none" && <div className={css.media}><AuthPicture key={picture.image} picture={picture} base={base} /></div>}
        <div className={css.body}>
          <div data-content className={css.content}>
            {view.label && <p className={css.label}>{view.label}</p>}
            <h2 ref={heading} id={headingId ?? fallbackId} tabIndex={-1} className={css.heading}>{view.heading}</h2>
            {view.description && <p className={css.text}>{view.description}</p>}
            {!!facts.length && (
              <div className={`${css.facts} ${facts.length > 1 ? css.pair : ""}`}>
                {facts.map((f) => <div key={f!.title} className={css.fact}><strong>{f!.title}</strong>{f!.text && <span>{f!.text}</span>}</div>)}
              </div>
            )}
            {view.progress && (
              <div className={css.progress}>
                {view.progress.used} of {view.progress.total} credits used
                <div className={css.track} role="progressbar" aria-label="Credits used" aria-valuemin={0} aria-valuemax={view.progress.total} aria-valuenow={view.progress.used}>
                  <i style={{ width: `${(view.progress.used / view.progress.total) * 100}%` }} />
                </div>
              </div>
            )}
            {view.plan && (
              <div className={css.plan}>
                <span className={css.planName}>{view.plan.name}</span>
                {view.plan.price && <p className={css.price}>{view.plan.price} {view.plan.billing_cycle && <small>{view.plan.billing_cycle}</small>}</p>}
                {!!view.plan.features.length && <FeatureList items={view.plan.features} />}
              </div>
            )}
            {view.featuresTitle && <p className={css.subhead}>{view.featuresTitle}</p>}
            {!!view.features.length && <FeatureList items={view.features} />}
          </div>
          <div className={css.actions}>
            {view.primary && <button type="button" className={`${css.primary} ${view.secondary ? "" : css.single}`} onClick={() => onAction?.("pro")}>{view.primary.label}</button>}
            {view.secondary && <button type="button" className={`${css.secondary} ${view.primary ? "" : css.single}`} onClick={() => onAction?.("trial")}>{view.secondary.label}</button>}
            {view.compare && <button type="button" className={css.compare} onClick={() => onAction?.("compare")}>{view.compare.label}</button>}
            {view.footnote && <p className={css.footnote}>{view.footnote}</p>}
          </div>
        </div>
        {canClose(display, !!view.secondary) && (
          <button type="button" aria-label="Close" className={css.close} onClick={() => onAction?.("dismiss")}><X size={20} aria-hidden /></button>
        )}
      </div>
    </div>
  );
}

function FeatureList({ items }: { items: string[] }) {
  return (
    <ul className={`${css.list} ${items.length > 4 ? css.long : ""}`}>
      {items.map((item, i) => <li key={i}><Check size={16} strokeWidth={2.25} aria-hidden />{item}</li>)}
    </ul>
  );
}
