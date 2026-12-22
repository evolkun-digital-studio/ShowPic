import type { Values } from "./Forms";

export function buildParams(name: string, v: Values, upload: boolean): Record<string, unknown> | null {
  const look = {
    style: v.style ?? "auto",
    region: v.region ?? "any",
    skin_tone: v.skin_tone ?? "any",
    gender: v.gender ?? "any",
    age: v.age ?? "any",
    body_type: v.body_type ?? "any",
    hair: v.hair ?? "any",
    extras: v.extras?.split(",").filter(Boolean) ?? [],
    vary_model: v.vary_model === "yes",
  };
  const consent_confirmed = v.consent === "yes";
  const real_person = v.real !== "no";
  const photo = { consent_confirmed, real_person };
  if (upload && name !== "remove_background" && real_person && !consent_confirmed) return null;
  const isHex = (s: string) => /^#[a-f0-9]{6}$/i.test(s);
  switch (name) {
    case "ai_model_tryon": {
      const ref = v.prompt_mode === "reference";
      const references = ref
        ? ["model", "outfit", "pose"].filter((role) => v[role]).map((role) => ({ role, key: v[role] }))
        : [];
      if (
        !v.preset_id ||
        (ref && !references.length) ||
        (v.prompt_mode === "custom" && (v.custom_prompt ?? "").trim().length < 10)
      )
        return null;
      if (ref && v.model && (v.brand_model_id || (v.model_ref_mode === "same_person" && !consent_confirmed)))
        return null;
      return {
        preset_id: v.preset_id,
        brand_model_id: v.brand_model_id || null,
        prompt_mode: v.prompt_mode,
        look,
        custom_prompt: v.prompt_mode === "custom" ? v.custom_prompt : null,
        references,
        model_ref_mode: v.model_ref_mode,
        consent_confirmed,
        reference_note: ref ? v.reference_note : null,
      };
    }
    case "dress_tryon":
      return { length: v.length, occasion: v.occasion, look };
    case "change_pose":
      return v.mode === "reference"
        ? v.pose_reference_key
          ? { ...photo, pose_reference_key: v.pose_reference_key }
          : null
        : { ...photo, pose: v.pose };
    case "model_changer":
      if (v.mode === "brand") return v.brand_model_id ? { ...photo, brand_model_id: v.brand_model_id } : null;
      if (v.mode === "reference")
        return v.model_reference_key && (v.model_ref_mode !== "same_person" || consent_confirmed)
          ? { ...photo, model_reference_key: v.model_reference_key, model_ref_mode: v.model_ref_mode }
          : null;
      return { ...photo, look };
    case "photo_angle":
      return { ...photo, angle: v.angle };
    case "change_scene":
      if (v.mode === "custom")
        return v.custom_scene?.trim().length >= 10 ? { ...photo, custom_scene: v.custom_scene } : null;
      if (v.mode === "reference")
        return v.scene_reference_key ? { ...photo, scene_reference_key: v.scene_reference_key } : null;
      return { ...photo, scene: v.scene };
    case "colour_changer":
      return isHex(v.target_hex)
        ? { ...photo, item: v.item, target_hex: v.target_hex, colour_name: v.colour_name }
        : null;
    case "remove_background":
      return v.background === "solid_hex" && !isHex(v.solid_hex)
        ? null
        : {
            subject: v.subject,
            background: v.background,
            solid_hex: v.background === "solid_hex" ? v.solid_hex : null,
          };
    case "enhance_image":
      return {
        ...photo,
        upscale: v.upscale,
        denoise: v.denoise,
        sharpen: v.sharpen,
        fix_lighting: v.fix_lighting === "yes",
      };
    case "flatlay":
      return { surface: v.surface, arrangement: v.arrangement, props: v.props, shadow: v.shadow };
    case "scenario_shoot":
      // "" = Auto: the server picks from what the library has
      return v.gender && v.scenario_slug
        ? {
            gender: v.gender,
            scenario_slug: v.scenario_slug,
            time_of_day: v.time_of_day || null,
            camera_angle: v.camera_angle || null,
            framing: v.framing || null,
          }
        : null;
    default:
      return null;
  }
}
