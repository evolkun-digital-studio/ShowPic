"use client";
import type { ToolSpec } from "@/lib/api";
import { Chip } from "@/components/studio/StudioShell";

export type Values = Record<string, string>;
export type Fields = { spec: ToolSpec; v: Values; set: (k: string, value: string) => void };
const human = (s: string) =>
  s
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .replace(/^./, (c) => c.toUpperCase());

function Choice({ f, k, options, chips = false }: { f: Fields; k: string; options?: string[]; chips?: boolean }) {
  const prop = f.spec.params.properties[k];
  const choices = options ?? prop?.enum ?? prop?.anyOf?.[0].enum ?? [];
  if (chips)
    return (
      <fieldset>
        <legend>{human(k)}</legend>
        <div className="mt-1.5 flex flex-wrap gap-2">
          {choices.map((x) => (
              <Chip key={x} active={f.v[k] === x} onClick={() => f.set(k, x)}>
                {human(x)}
              </Chip>
          ))}
        </div>
      </fieldset>
    );
  return (
    <label>
      {human(k)}
      <select value={f.v[k] ?? ""} onChange={(e) => f.set(k, e.target.value)}>
        {choices.map((x) => (
          <option key={x} value={x}>
            {human(x)}
          </option>
        ))}
      </select>
    </label>
  );
}

function Toggle({ f, k, label }: { f: Fields; k: string; label: string }) {
  return (
    <label>
      <input type="checkbox" checked={f.v[k] === "yes"} onChange={(e) => f.set(k, e.target.checked ? "yes" : "no")} />{" "}
      {label}
    </label>
  );
}
function Hex({ f, k }: { f: Fields; k: string }) {
  return (
    <div className="flex items-center gap-2">
      <input
        type="color"
        aria-label="Colour picker"
        value={/^#[a-f0-9]{6}$/i.test(f.v[k]) ? f.v[k] : "#000000"}
        onChange={(e) => f.set(k, e.target.value)}
      />
      <input
        type="text"
        aria-label="Hex colour"
        value={f.v[k]}
        maxLength={7}
        onChange={(e) => f.set(k, e.target.value)}
      />
    </div>
  );
}
function Colour(f: Fields) {
  return (
    <>
      <Choice f={f} k="item" />
      <Hex f={f} k="target_hex" />
      <label>
        Colour name (optional)
        <input
          type="text"
          maxLength={60}
          value={f.v.colour_name ?? ""}
          onChange={(e) => f.set("colour_name", e.target.value)}
        />
      </label>
      <p>Only use for colourways you actually sell.</p>
    </>
  );
}
function Background(f: Fields) {
  return (
    <>
      <Choice f={f} k="subject" />
      <div className="grid grid-cols-2 gap-2">
        {["transparent", "white", "solid_hex", "soft_shadow_white"].map((x) => (
          <button
            key={x}
            type="button"
            aria-pressed={x === f.v.background}
            className="rounded-xl bg-sp-inset p-2 text-[13px] ring-[#0A0A0A] transition-colors hover:bg-[#E4E4E0] aria-pressed:ring-2"
            onClick={() => f.set("background", x)}
          >
            <span
              className="mb-1.5 block h-7 rounded-lg"
              style={{
                background:
                  x === "transparent"
                    ? "repeating-conic-gradient(#ddd 0 25%,white 0 50%) 0/12px 12px"
                    : x === "solid_hex"
                      ? f.v.solid_hex
                      : x === "white"
                        ? "white"
                        : "radial-gradient(#bbb,white 65%)",
              }}
            />
            {human(x)}
          </button>
        ))}
      </div>
      {f.v.background === "solid_hex" && <Hex f={f} k="solid_hex" />}
    </>
  );
}
function Enhance(f: Fields) {
  return (
    <>
      <Choice f={f} k="upscale" chips />
      <Choice f={f} k="denoise" />
      <Choice f={f} k="sharpen" />
      <Toggle f={f} k="fix_lighting" label="Fix lighting" />
      <small>Maximum output size is 4096 px on the long side.</small>
    </>
  );
}
function Flatlay(f: Fields) {
  return (
    <>
      {["surface", "arrangement", "props", "shadow"].map((k) => (
        <Choice key={k} k={k} f={f} />
      ))}
    </>
  );
}

export const forms: Record<string, (f: Fields) => React.ReactNode> = {
  colour_changer: Colour,
  remove_background: Background,
  enhance_image: Enhance,
  flatlay: Flatlay,
};
export const defaults: Values = {
  target_hex: "#aa3344",
  item: "product",
  subject: "product",
  background: "transparent",
  solid_hex: "#e6eee2",
  upscale: "2x",
  denoise: "off",
  sharpen: "off",
  surface: "white",
  arrangement: "laid_flat",
  props: "none",
  shadow: "soft",
};
