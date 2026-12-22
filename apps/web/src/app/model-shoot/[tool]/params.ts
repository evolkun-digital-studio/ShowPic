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
      const custom = v.prompt_mode === "custom";
      if (!v.preset_id || (custom && (v.custom_prompt ?? "").trim().length < 10)) return null;
      return {
        preset_id: v.preset_id,
        brand_model_id: v.brand_model_id || null,
        prompt_mode: custom ? "custom" : "realistic",
        look,
        custom_prompt: custom ? v.custom_prompt : null,
        consent_confirmed,
      };
    }
    case "dress_tryon":
      return { length: v.length, occasion: v.occasion, look };
    case "change_pose":
      // no pose: the backend picks one from the ShowPic style library
      return v.mode === "style_library" ? photo : { ...photo, pose: v.pose };
    case "model_changer":
      if (v.mode === "brand") return v.brand_model_id ? { ...photo, brand_model_id: v.brand_model_id } : null;
      return { ...photo, look };
    case "photo_angle":
      return { ...photo, angle: v.angle };
    case "change_scene":
      if (v.mode === "custom")
        return v.custom_scene?.trim().length >= 10 ? { ...photo, custom_scene: v.custom_scene } : null;
      if (v.mode === "style_library") return photo; // the backend picks a library location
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
