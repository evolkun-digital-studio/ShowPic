import type { Values } from "./Forms";

export function buildParams(name: string, v: Values, upload: boolean): Record<string, unknown> | null {
  const consent_confirmed = v.consent === "yes";
  const real_person = v.real !== "no";
  const photo = { consent_confirmed, real_person };
  if (upload && name !== "remove_background" && real_person && !consent_confirmed) return null;
  const isHex = (s: string) => /^#[a-f0-9]{6}$/i.test(s);
  switch (name) {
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
    default:
      return null;
  }
}
