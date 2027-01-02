"use client";

import { useRef, type PointerEvent } from "react";
import { AuthPicture } from "@/components/auth/AuthPicture";
import { MAX_ZOOM, dragPicture, type Picture } from "@/lib/auth-page";

export const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp"];
/** Why a file cannot be uploaded, or null. */
export const imageProblem = (file: File) =>
  !IMAGE_TYPES.includes(file.type) ? "Use a JPEG, PNG or WebP image."
    : file.size > 20 * 1024 * 1024 ? "This image is larger than 20 MB. Choose a smaller one." : null;

/** One crop of the photo. Dragging it moves the focal point, which every screen shape shares. */
export function Frame({ picture, base, label, ratio, className, disabled, onChange }: {
  picture: Picture; base: string; label: string; ratio: string; className: string; disabled: boolean; onChange: (picture: Picture) => void;
}) {
  const drag = useRef<{ x: number; y: number; from: Picture } | null>(null);
  const empty = picture.image === "none";

  function move(event: PointerEvent<HTMLDivElement>) {
    const image = event.currentTarget.querySelector("img");
    if (!drag.current || !image?.naturalWidth) return;
    const { clientWidth: width, clientHeight: height } = event.currentTarget;
    onChange(dragPicture(drag.current.from, event.clientX - drag.current.x, event.clientY - drag.current.y,
      { width, height }, { width: image.naturalWidth, height: image.naturalHeight }));
  }
  const stop = () => { drag.current = null; };

  return (
    <figure className={className}>
      <div
        className={`relative w-full select-none overflow-hidden rounded-[16px] bg-[#FFD6DB] ${empty || disabled ? "" : "cursor-grab touch-none active:cursor-grabbing"}`}
        style={{ aspectRatio: ratio }}
        onPointerDown={(event) => {
          if (empty || disabled) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          drag.current = { x: event.clientX, y: event.clientY, from: picture };
        }}
        onPointerMove={move} onPointerUp={stop} onPointerCancel={stop}
      >
        <AuthPicture picture={picture} base={base} />
      </div>
      <figcaption className="mt-2 text-xs text-ink-soft">{label}</figcaption>
    </figure>
  );
}

export function Slider({ label, value, min, max, step, text, disabled, onChange }: {
  label: string; value: number; min: number; max: number; step: number; text: string; disabled: boolean; onChange: (value: number) => void;
}) {
  return (
    <label className="block text-sm">
      <span className="flex justify-between"><span>{label}</span><span className="tabular-nums text-ink-soft">{text}</span></span>
      <input type="range" min={min} max={max} step={step} value={value} disabled={disabled} aria-valuetext={text}
        onChange={(event) => onChange(Number(event.target.value))} className="mt-1 h-11 w-full accent-[#FF0049] disabled:opacity-40 lg:h-8" />
    </label>
  );
}

/** Focal point and zoom, for people who would rather not drag. */
export function PictureSliders({ picture, disabled, onChange }: { picture: Picture; disabled: boolean; onChange: (picture: Picture) => void }) {
  const off = disabled || picture.image === "none";
  return (
    <>
      <Slider label="Left to right" value={picture.focus_x} min={0} max={100} step={0.1} text={`${Math.round(picture.focus_x)}%`} disabled={off} onChange={(focus_x) => onChange({ ...picture, focus_x })} />
      <Slider label="Top to bottom" value={picture.focus_y} min={0} max={100} step={0.1} text={`${Math.round(picture.focus_y)}%`} disabled={off} onChange={(focus_y) => onChange({ ...picture, focus_y })} />
      <Slider label="Zoom" value={picture.zoom} min={1} max={MAX_ZOOM} step={0.01} text={`${picture.zoom.toFixed(2)}×`} disabled={off} onChange={(zoom) => onChange({ ...picture, zoom })} />
    </>
  );
}
