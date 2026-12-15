"use client";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Camera, Maximize, ZoomIn, Undo, Redo } from "lucide-react";
import { useState } from "react";
import { api, uploadFiles, type ToolSpec, type Preset } from "@/lib/api";
import { Chip } from "@/components/studio/StudioShell";

export type Values = Record<string, string>;
export type Fields = { spec: ToolSpec; v: Values; set: (k: string, value: string) => void; presets: Preset[] };
const human = (s: string) =>
  s
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .replace(/^./, (c) => c.toUpperCase());
const icons = [Camera, Undo, Redo, ArrowRight, ArrowLeft, ArrowUp, ArrowDown, ZoomIn, Maximize];

function Choice({ f, k, options, chips = false }: { f: Fields; k: string; options?: string[]; chips?: boolean }) {
  const prop = f.spec.params.properties[k];
  const choices = options ?? prop?.enum ?? prop?.anyOf?.[0].enum ?? [];
  if (chips)
    return (
      <fieldset>
        <legend>{human(k)}</legend>
        <div className="mt-1.5 flex flex-wrap gap-2">
          {choices.map((x, i) => {
            const Icon = icons[i];
            return (
              <Chip key={x} active={f.v[k] === x} onClick={() => f.set(k, x)}>
                {k === "angle" && Icon && <Icon size={14} className="mr-1.5" aria-hidden />}
                {human(x)}
              </Chip>
            );
          })}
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

function RefUpload({ f, k, title }: { f: Fields; k: string; title: string }) {
  const [status, msg] = useState("");
  return (
    <label>
      {title}
      <input
        key={f.v[k] ?? "empty"}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        disabled={status === "Uploading…"}
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (!file) return;
          f.set(k, "");
          msg("Uploading…");
          try {
            const [key] = await uploadFiles([file]);
            f.set(k, key);
            msg("Uploaded");
          } catch (err) {
            msg((err as Error).message);
          }
        }}
      />
      <small role="status">{status}</small>
      {f.v[k] && (
        <button
          className="ml-2 underline"
          type="button"
          onClick={() => {
            f.set(k, "");
            msg("");
          }}
        >
          Remove reference
        </button>
      )}
    </label>
  );
}

function Look({ f }: { f: Fields }) {
  const { data } = useQuery({ queryKey: ["look-options"], queryFn: api.lookOptions });
  if (!data) return null;
  return (
    <details>
      <summary className="cursor-pointer font-semibold">Model and look options</summary>
      {(["style", "region", "skin_tone", "gender", "age", "body_type", "hair"] as const)
        .filter((k) => k !== "style" || f.spec.name !== "model_changer")
        .map((k) => (
          <label key={k}>
            {human(k)}
            <select value={f.v[k] ?? (k === "style" ? "auto" : "any")} onChange={(e) => f.set(k, e.target.value)}>
              {data[k].map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
        ))}
      <div className="mt-2 flex flex-wrap gap-2">
        {data.extras.map((o) => {
          const a = f.v.extras?.split(",").filter(Boolean) ?? [];
          return (
            <Chip
              key={o.value}
              active={a.includes(o.value)}
              onClick={() =>
                f.set(
                  "extras",
                  (a.includes(o.value)
                    ? a.filter((x) => x !== o.value)
                    : [...a, o.value].slice(0, data.max_extras)
                  ).join(","),
                )
              }
            >
              {o.label}
            </Chip>
          );
        })}
      </div>
      {f.spec.name !== "model_changer" && <Toggle f={f} k="vary_model" label="Vary model across shots" />}
    </details>
  );
}
function Brand({ f }: { f: Fields }) {
  const models = useQuery({ queryKey: ["brand-models"], queryFn: api.brandModels });
  return (
    <label>
      Brand model
      <select value={f.v.brand_model_id ?? ""} onChange={(e) => f.set("brand_model_id", e.target.value)}>
        <option value="">Choose a model</option>
        {models.data?.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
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
function TryOn(f: Fields) {
  return (
    <>
      <label>
        Preset
        <select value={f.v.preset_id} onChange={(e) => f.set("preset_id", e.target.value)}>
          {f.presets.map((p) => (
            <option value={p.id} key={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <Choice f={f} k="prompt_mode" />
      <Brand f={f} />
      {f.v.prompt_mode === "custom" && (
        <label>
          Custom prompt
          <textarea
            maxLength={1000}
            value={f.v.custom_prompt ?? ""}
            onChange={(e) => f.set("custom_prompt", e.target.value)}
          />
        </label>
      )}
      {f.v.prompt_mode === "reference" ? (
        <>
          {["model", "outfit", "pose"].map((role) => (
            <RefUpload key={role} f={f} k={role} title={human(role) + " reference"} />
          ))}
          {f.v.model && <Choice f={f} k="model_ref_mode" />}
          <label>
            Reference note
            <textarea
              maxLength={300}
              value={f.v.reference_note ?? ""}
              onChange={(e) => f.set("reference_note", e.target.value)}
            />
          </label>
        </>
      ) : (
        <Look f={f} />
      )}
    </>
  );
}
function Dress(f: Fields) {
  return (
    <>
      <Choice f={f} k="length" />
      <Choice f={f} k="occasion" />
      <Look f={f} />
    </>
  );
}
function Pose(f: Fields) {
  return (
    <>
      <Choice f={f} k="mode" options={["preset", "reference"]} />
      {f.v.mode === "reference" ? (
        <RefUpload f={f} k="pose_reference_key" title="Pose reference" />
      ) : (
        <Choice f={f} k="pose" chips />
      )}
    </>
  );
}
function Model(f: Fields) {
  return (
    <>
      <Choice f={f} k="mode" options={["look", "brand", "reference"]} />
      {f.v.mode === "brand" ? (
        <Brand f={f} />
      ) : f.v.mode === "reference" ? (
        <>
          <RefUpload f={f} k="model_reference_key" title="Model reference" />
          <Choice f={f} k="model_ref_mode" />
        </>
      ) : (
        <Look f={f} />
      )}
    </>
  );
}
function Angle(f: Fields) {
  return <Choice f={f} k="angle" chips />;
}
function Scene(f: Fields) {
  return (
    <>
      <Choice f={f} k="mode" options={["preset", "custom", "reference"]} />
      {f.v.mode === "custom" ? (
        <label>
          Scene description (10–300 characters)
          <textarea
            maxLength={300}
            value={f.v.custom_scene ?? ""}
            onChange={(e) => f.set("custom_scene", e.target.value)}
          />
        </label>
      ) : f.v.mode === "reference" ? (
        <RefUpload f={f} k="scene_reference_key" title="Scene reference" />
      ) : (
        <Choice f={f} k="scene" />
      )}
    </>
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
            className="rounded-xl border border-[#E3E6EA] bg-white p-2 text-[13px] transition-colors hover:bg-[#EEFFE6] aria-pressed:border-[#8CCB6E] aria-pressed:bg-sp-sidebar-active"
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
  ai_model_tryon: TryOn,
  dress_tryon: Dress,
  change_pose: Pose,
  model_changer: Model,
  photo_angle: Angle,
  change_scene: Scene,
  colour_changer: Colour,
  remove_background: Background,
  enhance_image: Enhance,
  flatlay: Flatlay,
};
export const defaults: Values = {
  prompt_mode: "realistic",
  model_ref_mode: "inspiration",
  length: "maxi",
  occasion: "studio",
  pose: "standing_front",
  angle: "front",
  scene: "studio-white",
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
