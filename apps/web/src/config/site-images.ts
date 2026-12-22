// CMS image slots for the studio screens. Each slot shows the image uploaded in /admin/homepage, or its bundled
// fallback until one is uploaded. To add an image: add a slot here and use it via <SiteImg slot="..." />.
// The back end accepts any slot name (lowercase letters, digits, dashes), so no API change is needed.

const P = "/images/homepage";

export type SiteImageSlot = { label: string; group: string; ratio: string; fallback: string };

export const SITE_IMAGES = {
  // Home: hero cards
  "home-quick-garment": { group: "Home · hero cards", label: "Quick Shoot: garment packshot", ratio: "90/116", fallback: `${P}/product/denim-flat.webp` },
  "home-quick-result": { group: "Home · hero cards", label: "Quick Shoot: on-model result", ratio: "3/4", fallback: `${P}/product/denim-model.webp` },
  "home-canvas": { group: "Home · hero cards", label: "Studio Canvas: collection preview", ratio: "16/9", fallback: `${P}/models/track.webp` },
  // Home: how it works
  "home-step-1": { group: "Home · how it works", label: "Step 1: show the apparel (packshot)", ratio: "4/3", fallback: `${P}/product/workwear-flat.webp` },
  "home-step-2": { group: "Home · how it works", label: "Step 2: run the model shoot", ratio: "4/3", fallback: `${P}/models/jersey.webp` },
  "home-step-3": { group: "Home · how it works", label: "Step 3: see the look", ratio: "4/3", fallback: `${P}/product/workwear-model.webp` },
  // Home: recommended tools
  "tool-try-on": { group: "Home · recommended tools", label: "AI model try-on", ratio: "4/5", fallback: `${P}/product/denim-model.webp` },
  "tool-dress-try-on": { group: "Home · recommended tools", label: "Dress & gown try-on", ratio: "4/5", fallback: `${P}/models/leather.webp` },
  "tool-change-pose": { group: "Home · recommended tools", label: "Change pose", ratio: "4/5", fallback: `${P}/product/denim-pose.webp` },
  "tool-change-scene": { group: "Home · recommended tools", label: "Change scene", ratio: "4/5", fallback: `${P}/product/sweatshirt-studio.webp` },
  // Home: see the results — apparel → on model (photo + garment inset)
  "ex-apparel-1": { group: "Home · apparel → on model", label: "Example 1: on-model photo", ratio: "3/4", fallback: `${P}/product/denim-model.webp` },
  "ex-apparel-1-garment": { group: "Home · apparel → on model", label: "Example 1: garment inset", ratio: "56/68", fallback: `${P}/product/denim-flat.webp` },
  "ex-apparel-2": { group: "Home · apparel → on model", label: "Example 2: on-model photo", ratio: "3/4", fallback: `${P}/product/workwear-model.webp` },
  "ex-apparel-2-garment": { group: "Home · apparel → on model", label: "Example 2: garment inset", ratio: "56/68", fallback: `${P}/product/workwear-flat.webp` },
  "ex-apparel-3": { group: "Home · apparel → on model", label: "Example 3: on-model photo", ratio: "3/4", fallback: `${P}/product/sweatshirt-studio.webp` },
  "ex-apparel-3-garment": { group: "Home · apparel → on model", label: "Example 3: garment inset", ratio: "56/68", fallback: `${P}/product/sweatshirt-flat.webp` },
  "ex-apparel-4": { group: "Home · apparel → on model", label: "Example 4: on-model photo", ratio: "3/4", fallback: `${P}/product/denim-pose.webp` },
  "ex-apparel-4-garment": { group: "Home · apparel → on model", label: "Example 4: garment inset", ratio: "56/68", fallback: `${P}/product/denim-flat.webp` },
  "ex-apparel-5": { group: "Home · apparel → on model", label: "Example 5: on-model photo", ratio: "3/4", fallback: `${P}/product/workwear-pose.webp` },
  "ex-apparel-5-garment": { group: "Home · apparel → on model", label: "Example 5: garment inset", ratio: "56/68", fallback: `${P}/product/workwear-flat.webp` },
  // Home: see the results — model shoot
  "ex-shoot-1": { group: "Home · model shoot", label: "Studio", ratio: "3/4", fallback: `${P}/product/denim-model.webp` },
  "ex-shoot-2": { group: "Home · model shoot", label: "Street", ratio: "3/4", fallback: `${P}/models/denim.webp` },
  "ex-shoot-3": { group: "Home · model shoot", label: "Beach", ratio: "3/4", fallback: `${P}/models/heritage-denim.webp` },
  "ex-shoot-4": { group: "Home · model shoot", label: "Editorial", ratio: "3/4", fallback: `${P}/product/denim-pose.webp` },
  // Model shoot screen: empty-state demo
  "shoot-demo-apparel": { group: "Model shoot · empty state", label: "Demo apparel", ratio: "190/250", fallback: `${P}/product/denim-flat.webp` },
  "shoot-demo-model": { group: "Model shoot · empty state", label: "Demo model", ratio: "190/250", fallback: `${P}/models/denim.webp` },
  "shoot-demo-result": { group: "Model shoot · empty state", label: "Demo result", ratio: "190/250", fallback: `${P}/product/denim-model.webp` },
} satisfies Record<string, SiteImageSlot>;

export type SiteImageId = keyof typeof SITE_IMAGES;
