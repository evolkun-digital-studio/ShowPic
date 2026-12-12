# ShowPic: UI update prompt (paste into Claude Code / Codex)

The ShowPic home, `/shoot` and `/looks/[id]` screens are already built in this repo. Restyle them as described below. **Change only styling and layout. Keep all routes, data fetching, API calls and state logic as they are.** First read the current components and the theme config, then make the edits.

## 1. Remove unnecessary lines
The current UI has too many visible outlines. Remove all of these:
- the sidebar's right border, the top bar's bottom border, and any `<hr>` or divider lines between sections or in the sidebar;
- the bright grey outlines around cards, example panels, image thumbnails and tool chips;
- any border on images inside cards.

Cards are separated by **fill colour, not lines**. The only border left anywhere is a barely visible card edge: `1px solid #26272C` on the `#1A1B1E` card colour (it should be hard to see).

## 2. New tokens (update the theme; replace the old teal accent everywhere)
| Token | Value | Use |
|---|---|---|
| `bg` | `#0B0B0D` | page |
| `card` | `#1A1B1E` | all cards, panels, chips, credit pill |
| `card-edge` | `#26272C` | the only card border (1px) |
| `inset` | `#232428` | image placeholders and inputs inside cards |
| `control-border` | `#2E3035` | unselected pills, secondary buttons, select |
| `text` | `#E8EAED` | primary text |
| `text-2` | `#B9BCC4` | card body text |
| `text-3` | `#A9ADB6` | labels, muted half of headings |
| `primary` | `#FFFFFF` with text `#0B0B0D` | all main buttons, selected pills, icon circles |
| `check` | `#5E6168` | check-bullet circle |
| `apparel-bg` | `#F1EFEA` | behind garment packshots |

- **Radius:** big cards 24px, tool image cards 22px, image areas 14px. Buttons, pills and segmented controls are fully round (`999px`).
- **Buttons:** primary = white pill, dark text, weight 600, ~14px vertical padding; full width at the bottom of cards. Secondary = transparent pill with a `control-border` border.
- **Selected state** (pills, segmented control, tool list): white background with dark text. Unselected: transparent with a `control-border` border. Remove every teal colour.
- **Headings** are two-tone and light: weight 400, first part `text`, second part `text-3`. For example "How it" + "works", "Recommended" + "tools", "See the" + "results".

## 3. Cards: pricing-card style, with images
Every card follows this pattern (top to bottom): **icon row → image → title (20px/600) → one-line description (`text-2`) → small uppercase label → check list → spacer → full-width white pill button.**
- Padding 30px (22px for the "How it works" cards), gap 16px, `card` background, `card-edge` border, radius 24px.
- **Check list item:** a 16px circle in `check` with a 10px dark checkmark, then 14px text in `#D9DBE0`, 11px gap between items.
- **Feature card (first hero card):** text only. Background `radial-gradient(130% 75% at 50% 115%, #6A7BF0 0%, #34419E 38%, #17181C 72%)`, min-height 520px.
  - Big heading 38px/400, two lines: "From apparel" (white) / "to on-model shoot" (`#A9ADB6`).
  - Then: "Upload your clothes, pick an AI model, and see exactly how every piece looks when worn."
  - Pushed to the bottom: "3 simple steps" with 3 dots (first filled white, the others outlined), then the small line "Apparel → Model shoot → The look. No prompts, no photographer, no studio."
  - This card replaces the old big centered H1 at the top of the page.

## 4. Icons: white circle style (everywhere icons appear)
Make one reusable `IconCircle` component: a white circle (`#FFFFFF`) with a dark (`#0B0B0D`) stroke icon centered, stroke width 2. Use `lucide-react` (or the repo's existing icon set).
- **Sizes:** 34px in the sidebar, 36px in card icon rows, 40px for the top-bar profile and carousel arrows, 52px for action tiles (icon 22px).
- **Action tile** = a 52px circle with a 12–13px `text-3` label centered under it. Put the tiles in a `card` grid (like a phone icon grid).
- **Icon mapping:** Home → `Home`; Apparel → `Shirt`; AI models → `User`; Model shoot → `Camera`; My looks → `Bookmark`; Studio canvas → `Workflow`; Settings → `Settings`; Upload → `CloudUpload`; Download → `Download`; Share → `Share2`; Save → `Bookmark`; New model → `UserRoundPlus` (or `Users`); Back/Next → `ArrowLeft` / `ArrowRight`; Add → `Plus`; Close → `X`; Search → `Search`; Menu → `Menu`; Edit → `Pencil`; Delete → `Trash2`; Logout → `LogOut`.
- Icon-only buttons need an `aria-label`.

## 5. Shell changes
- **Top bar (no border):** "ShowPic" wordmark 22px/700; on the right, the "0 credits" pill (`card` background), a white "Get credits" pill button, and a 40px `IconCircle` profile button.
- **Sidebar (no border, no dividers):** each item is a 34px `IconCircle` plus its label. The active item gets a `card` pill background behind the whole row. Items, in this order: **Home, Apparel, AI models, Model shoot, My looks, Studio canvas**, then **Settings** after a 16px gap.
- **Remove "Fashion videos" and "Design tools"** from the sidebar, along with their routes and links if they only lead to placeholder pages.

## 6. Home page (`/`), in order
1. **Hero:** 3 equal cards in a responsive grid (min 300px each, 18px gap): the feature card; then **Quick Shoot** (icons Shirt + Camera; image row: apparel thumbnail 90×116 on `apparel-bg` → arrow → on-model image; "WHAT YOU GET:" Auto background clean-up / Pick from ready AI models / 4 shots per garment; button "Start shooting" → `/shoot`); then **Studio Canvas** (icons Workflow + Upload; collection preview image; "QUICK SHOOT PLUS:" Bulk upload apparel / Same model across every look / Custom scenes and poses; button "New canvas").
2. **How it works:** 3 cards. Each has an image (4:3), then a row with a 40px `IconCircle` (CloudUpload / Camera / Download) and "STEP n" in `text-3`, then the title (18px/600), then a description. The step 1 image sits on `apparel-bg`.
3. **Recommended tools:** 4 image cards (image 4:5 + 15px/600 title; AI model try-on → `/shoot`, Dress & gown try-on, Change pose, Change scene). Below them, one `card` holding a grid of action tiles: Model changer, Photo angle, Colour changer, Remove background, Enhance image, Flat-lay. These replace the old outlined text chips.
4. **See the results:** 2 panels only, **"Apparel → on model"** and **"Model shoot"**. Left column: title, text, and Back/Next as 40px `IconCircle` buttons. Right side: 3:4 images. On "Apparel → on model", keep the garment thumbnail inset bottom-left (56×68, `apparel-bg`, 2px `card` border). Move image captions **below** the image so they no longer overlap the inset thumbnail.
5. **Delete the "Video" section completely** (component, example data, video thumbnails, imports). We don't make video.

## 7. `/shoot`
- The tool list has no border. Each tool is a pill button: the active one gets a `card` background with white text, the inactive ones are `text-2` on transparent.
- The settings panel is one card (`card`, `card-edge`, radius 24, padding 26px 24px).
- Step numbers are 22px **white circles** with dark numbers.
- The upload zone uses an `inset` background with a dashed `#4A4D55` border and a `CloudUpload` `IconCircle`.
- Pills use the new selected and unselected styles. The selected model thumbnail gets a 2px white border.
- "Generate shoot · n credits" becomes a full-width white pill.
- Preview: the arrow and the result outline are white (no teal). "Regenerate" is a secondary pill; "Open the look →" is a white pill.

## 8. `/looks/[id]`
- The view switcher (Apparel / On model / Compare) is a pill-shaped segmented control on `card`; the active segment is white with dark text.
- Product, pose, angle and scene cards use the card style above. "Apply changes · 1 credit" is a white pill.
- **Replace the 2×2 text buttons with one card of 4 action tiles: Download, Share, Save, New model.** Remove "Make video" and "Send to store" from this screen.
- The selected shot thumbnail gets a 2px white outline; the others have no outline.

## 9. Done when
- No teal remains (search for `3FE3CF`, `123A36` and `1F5A53`), no visible divider lines remain, and nothing mentions or links to video.
- The build, lint and type-check pass, and the existing flow (upload → model → generate → look) still works.
- The layout holds at 1440px, 1024px and 390px wide; on mobile the hero cards and the sidebar stack.
- Finish with a list of the files you changed.
