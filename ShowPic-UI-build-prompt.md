# ShowPic — UI build prompt (paste into Claude Code / Codex)

You are working in our existing, half-built **ShowPic** web app (AI fashion photoshoot: users upload apparel, it is shot on AI models, and they see how the apparel looks on the model). Front end is **Next.js**; back end is **Python FastAPI** (PostgreSQL, Docker). Build the UI described below into this codebase.

## 0. Before writing any code
1. Explore the repo: Next.js version, App Router vs Pages Router, styling system (Tailwind / CSS Modules / styled-components / shadcn), existing layout, components, auth, API client, and env config.
2. **Reuse what exists.** Do not add a new styling library or UI kit if one is already in use. If nothing is set up, use Tailwind CSS.
3. Do not delete or rewrite working features. Where an existing page overlaps a screen below (e.g. an existing home or upload page), restyle/extend it instead of duplicating it.
4. Write a short plan (files to add/change) and then implement it.

## 1. Brand & design tokens
- Brand name: **ShowPic** (wordmark text in the top-left, bold, letter-spacing 2px, until we have a logo file).
- Dark UI. Put these in the theme (Tailwind config or CSS variables):

| Token | Value | Use |
|---|---|---|
| `bg` | `#0D0E10` | page background |
| `surface` | `#16181B` | cards, panels |
| `surface-2` | `#1D1F23` | image placeholders, inputs |
| `border` | `#23262B` (cards) / `#2A2D33` (controls) / `#1C1E22` (dividers) | |
| `text` | `#E8EAED` | primary text |
| `text-muted` | `#A3A9B2` | secondary text (passes 4.5:1 on bg) |
| `accent` | `#3FE3CF` | primary buttons, active state, step numbers |
| `accent-bg` | `#123A36` | selected pill / active nav background |
| `accent-border` | `#1F5A53` | active nav border |
| `apparel-bg` | `#F1EFEA` | light background behind garment packshots |
| `hero-warm` | `#1F1B16` | "Quick Shoot" hero card |
| `hero-teal` | `#0F2A28` | "Studio Canvas" hero card |

- Font: **Plus Jakarta Sans** (400/500/600/700/800) via `next/font/google`.
- Radius: cards 16–18px, images 10–14px, buttons 10–12px, pills fully rounded.
- Type: page H1 40px/700 (home) and 30px (tool/look); section H2 20px; card titles 17px; body 13–15px; labels 12px.
- Accent buttons: `bg-accent text-[#0D0E10] font-bold`. Secondary: transparent with a 1px `#2A2D33` border.
- Icons: use the repo's icon set, or `lucide-react` if none (Home, Shirt, User, Camera, LayoutGrid, Video, PenTool, Workflow, ArrowRight, Plus).
- No emoji, no gradient washes. Touch targets ≥ 44px. All clickable things are real `<button>` / `<Link>`; icon-only buttons have `aria-label`.

## 2. App shell (shared by all screens)
- **Top bar** (`border-b`): ShowPic wordmark (links to `/`), then on the right: "Get credits" button (star icon in accent), credit balance chip ("0 credits", from the API), and a 40×40 account avatar button with initials.
- **Left sidebar** (home only, ~240px, `border-r`):
  - Home (active state: accent text, `accent-bg`, `accent-border`)
  - Small uppercase label "Create"
  - 1 · Apparel → `/apparel`
  - 2 · AI models → `/models`
  - 3 · Model shoot → `/shoot`
  - 4 · My looks → `/looks`
  - Fashion videos + "NEW" badge (accent bg, dark text)
  - Design tools
  - divider, then Studio canvas
- Responsive: the sidebar and content are a wrapping flex row. Below ~768px the sidebar stacks above the content (or collapses into a drawer if the repo already has one). Never `position: sticky` + `100vh` on the sidebar.

## 3. Screen A — Home dashboard (`/`)
Content column, max-width 1120px, centered, 44px vertical gap between sections:
1. **H1** centered: "From apparel to on-model shoot, in minutes".
2. **Two hero cards** (responsive grid, min 320px each):
   - *Quick Shoot* (`hero-warm`): title, text "Upload one garment, pick a model, get a full on-model shoot. No prompts needed.", white button "Start shooting" → `/shoot`. On the right: small garment image → accent arrow → larger on-model image.
   - *Studio Canvas* (`hero-teal`): title, text "Chain tools together to shoot a whole collection: many garments, many models, many scenes.", accent button "+ New canvas". Right: canvas preview image.
3. **How it works**: 3 cards, each with an image (4:3), "STEP n" label in accent, title, one line:
   - Step 1 "Show the apparel": upload a flat-lay, hanger or packshot; we clean the background and detect the category. (image on `apparel-bg`)
   - Step 2 "Run the model shoot": choose an AI model, pose and scene.
   - Step 3 "See the look": compare garment vs. on-model, switch poses and angles, export for your store.
4. **Recommended tools**: 5 image cards (AI model try-on → `/shoot`, Dress & gown try-on, Change pose, Flat-lay generator, Change scene), then a row of 5 text-only tool buttons (Model changer, Photo angle changer, Clothes colour changer, Background removal, Image enhancer). Drive both from one config array.
5. **Examples**: 3 panels (`surface`, radius 18). Left column (200px): title + short text. Right: a row of 3:4 images that scrolls sideways (prev/next arrow buttons on desktop, swipe on mobile).
   - "Apparel → on model": each image has the **garment thumbnail inset bottom-left** (56×68, `apparel-bg`, 2px dark border).
   - "Model shoot": the same outfit in Studio / Street / Beach / Editorial.
   - "Video": video thumbnails with a small "Video" tag.
   - Example data comes from a JSON/config file for now (`/public/examples/...`), so it is easy to swap later.

## 4. Screen B — Try-on workspace (`/shoot`)
Layout: a wrapping flex row of three columns plus the preview.
1. **Tool list** (~210px): "← Home", then the tools as buttons: AI model try-on, Dress & gown try-on, Change pose, Model changer, Photo angle, Change scene. Active = accent text on `#1C2E2C`. Selecting a tool updates the panel title and preview title (route param or `?tool=`).
2. **Settings panel** (~340px), numbered steps (accent square with a dark number):
   - **1 Apparel**: dashed drop zone (150px tall, `border-dashed #3A3E45`): "+ Upload garment (flat-lay, hanger, packshot)". Drag-and-drop + click; preview the image after upload; jpg/png/webp, max size from config. Then "Category" pills: Dress, Top, Bottom, Set, Outerwear (single select).
   - **2 AI model**: grid of 8 model thumbnails (4 columns, 3:4), selected = 2px accent border; "+ Upload your own model photo" link. Load models from the API (fall back to local mock data).
   - **3 Scene & pose**: pills Studio, Street, Beach, Café, Runway; a labelled select "Number of shots" (2 / 4 / 8).
   - Full-width accent button "Generate shoot · {n} credits". Disabled until apparel + model are set. Shows a loading state while generating.
3. **Preview** (fills the rest):
   - *Empty state*: centered title (tool name), subtitle "Upload your apparel, pick an AI model and scene, and get a full on-model photoshoot.", then a row: **Apparel image + Model image → (accent arrow) Result image** (each 190×250, captions under; result has an accent outline). Use demo images from config.
   - *Generating*: skeleton cards for the requested number of shots, plus a progress message.
   - *Results*: header "Your shoot · {n} shots" with "Regenerate" (secondary) and "Open the look →" (accent, → `/looks/[id]`); grid of 3:4 result images (min 200px columns).

## 5. Screen C — Your look (`/looks/[id]`)
Container max-width 1320px.
1. Top bar gets a breadcrumb: Home / Model shoot / Your look.
2. Title row: small accent label "STEP 3 · THE LOOK", H1 "{product name} on {model} · {scene}". On the right a segmented control: **Apparel | On model | Compare** (default Compare; active = accent bg, dark text).
3. **Stage** (left, flexible):
   - Compare: two columns: apparel (on `apparel-bg`, `object-contain`) and on-model (accent outline), captions under.
   - On model / Apparel: a single large image (4:5, max-height 760px).
4. **Controls** (right, ~380px):
   - Garment card: thumbnail, product name, "Dress · SKU …", "Change apparel" link → `/shoot`.
   - Card with pill groups: Pose (Standing, Walking, Hand on hip, Seated), Camera angle (Front, 45°, Side, Back), Scene (Studio, Street, Beach, Café), then the accent button "Apply changes · 1 credit" (calls the edit/regenerate endpoint).
   - 2×2 secondary buttons: Download HD, Make video, Try another model, Send to store.
5. **All shots from this shoot**: grid of thumbnails (min 150px); clicking one sets it as the stage image; the selected one has an accent outline.

## 6. Data & API wiring
- Put all API calls in one client module (reuse the existing one if present). Base URL from env (`NEXT_PUBLIC_API_URL`).
- Expected endpoints. **Match whatever the FastAPI back end already has**; if any are missing, add typed stubs that return mock data and list them in a TODO at the end:
  - `POST /apparel` (upload) → `{id, url, category}`
  - `GET /models` → `[{id, name, thumbnailUrl}]`
  - `POST /shoots` `{apparelId, modelId, scene, pose?, shots, tool}` → `{shootId, status}`
  - `GET /shoots/{id}` → `{status, images:[{id,url,pose,angle,scene}]}` (poll, or use SSE/WebSocket if the back end has it)
  - `POST /looks/{imageId}/edit` `{pose, angle, scene}`
  - `GET /me/credits`
- Types in a shared `types.ts`. Handle loading, error (inline message + retry) and empty states on every screen.
- Use `next/image` for all images, with fixed aspect-ratio boxes so nothing jumps while loading.

## 7. Done when
- `/`, `/shoot`, `/looks/[id]` render with the tokens above, and the existing app still builds (`npm run build`, lint, type-check pass).
- The full flow works with mock data: upload apparel → pick model → generate → results → open the look → switch Apparel/On model/Compare → change pose/angle/scene.
- Layout holds at 1440px, 1024px and 390px wide (no horizontal page scroll; the sidebar and panels stack on mobile).
- Keyboard: every control can be reached with Tab and has a visible focus ring (accent, 2px).
- Finish with a short summary: files changed, endpoints still mocked, anything you couldn't match.
