# Drapecam MVP workspace audit and navigation

| Existing route | Connected behavior and findings | Proposed destination |
|---|---|---|
| `/` | CMS-backed examples and recommended tool cards. Existing uncommitted design edits. | Keep public entry source and route signed-in users to Home. |
| `/dashboard` | Lists workspace shoots and polls active jobs. | Home with recent garments, shoots, outputs and library references. |
| `/shoot` | Signed uploads, optional back view, analysis, optional detail confirmation, compatibility, credit hold and locked generation. Scene comes from the reference already. Explicit demo uses canned images. | Create Photoshoot in the shared layout. Remove the sample workflow and static model imagery from the picker. |
| `/looks`, `/looks/[id]` | Browser-local bookmarks and a separate review UI. The detail path can show canned sample results and defaults missing QA acceptance to true. | Move review to `/shoots/[id]`. Preserve access to saved looks from Photoshoots. |
| `/shoots/[id]` | Server-sent progress, keep, redo, finalize and authorized downloads. Historical look data and reference uploads are read-only. | Single review page with garment and locked reference context and explicit QA state. |
| `/model-shoot`, `/model-shoot/[tool]` | Registry-backed standalone jobs for AI try-on, dress try-on, model change, pose, angle, scene, color, background removal, enhancement and flat lay. | Show enhancement, color, background removal and flat lay as separate tools. Old appearance and scene tool URLs lead to locked creation or to the existing result when a shoot ID is supplied. The backend registry still handles its established contracts. |
| `/settings`, `/credits` | Account, workspace consent, sign out, credit balance and ledger; grant gated to dev. No checkout endpoint found. | Account and linked credit ledger. |
| `/login`, `/signup` | Token auth with path restoration and shared 401 handling. | Keep existing authentication. |
| `/welcome`, `/blog`, `/blog/[slug]` | Public marketing and CMS-backed articles. | Outside authenticated workspace. |
| `/admin`, `/admin/login`, `/admin/homepage`, `/admin/style-library`, `/admin/blog`, `/admin/blogs`, `/admin/blog/new`, `/admin/blog/[id]`, `/internal/admin/*` | Separate admin session, site image CMS, library management, blogs and admin proxy. | Preserve. |
| New `/garments` | Existing apparel list, image URLs and analysis status. No garment delete/archive endpoint. | Garment library with upload and reuse. |
| New `/gallery`, `/gallery/male`, `/gallery/female` | Existing authenticated library and private, downscaled previews. Backend values `man` and `woman` classify collections. Other values remain in All Models. | Model library and preselected reference handoff into creation. |
| New `/shoots` | Existing server shoots. | History organized by photoshoot. |

## Information architecture

The shared App Router layout keeps the sidebar mounted across Home, Garments, Photoshoots, Gallery, Create, Account, Credits and standalone tools. Gallery expands to All Models, Male Collection and Female Collection. Review belongs to its photoshoot. The mobile drawer presents the same destinations. The sidebar carries workspace identity and credit balance.

Drapecam uses warm white and parchment surfaces, near-black ink, and its existing orange accent in small details. Editorial serif headings sit over the existing Plus Jakarta Sans body. Full-frame contact sheets provide the photographic emphasis. Botika's contact-sheet layout, project preview links, and visible job status informed this direction. The named recording was unavailable and the authenticated site could not be opened. The repository has a different Botika marketing reference and contact sheet. [Botika onboarding guide](https://help.botika.com/en/article/onboarding-tutorial-1h3h85z/)

## Affected files

- `apps/web/src/app/(app)/` layout, loading, dashboard, new garments/gallery/shoots pages, and existing shoot, lookup, settings and tool routes moved into the group.
- `apps/web/src/components/AppShell.tsx`, `components/OutputCard.tsx`, `components/ProtectedImage.tsx`, and new reusable workspace components under `components/workspace/`.
- `apps/web/src/lib/` session routing defaults and focused workspace query/selection helpers. Existing locked payload and HTTP client remain the integration boundary.
- `apps/web/src/app/globals.css` or scoped workspace styles, `apps/web/src/app/page.tsx` for authenticated entry, and `apps/web/tests/` for regression coverage. Existing developer changes in the public entry and studio config will be retained.
- The backend required no changes.

## Implemented removals

| Removed from the workspace | Reason |
|---|---|
| Explicit demo shoot, canned results, hardcoded model names and static picker fallback art | Model choices now use the authorized library endpoint. Demo URLs identify the retired flow and browser-local demo bookmarks are excluded. |
| Guided wizard chrome and standalone Scene choices | Garment, optional garment details, reference and credit quote fit on one page. The reference already determines the scene, framing, pose and lighting. |
| Customer forms for legacy try-on, model changer, pose, angle and scene generation | These paths offered appearance or composition changes outside the reference-locked product flow. Previous jobs are still reviewable through their result links. |
| Second result-detail implementation and unqualified QA score | One review page uses the output status, backend acceptance and recorded mandatory checks. Historical outputs keep their existing authorization and show that verification is unknown when no report exists. |
| Signed image URLs displayed from stale browser bookmarks | Saved looks continue to live in the browser and link to current authorized result records. Older bookmark titles are hidden until the associated shoot is opened. |
| Checkout placeholder and duplicate balance polling | The credit ledger and its development grant are connected. The checkout copy had no matching backend capability. |

Creation defaults to one photo and still offers two. The price comes from the selected existing preset returned by the API. Existing per-reference preset associations are retained. Unmapped references use the existing studio default, with an eligible server preset as fallback. Missing or incompatible references cannot submit a generation request.

The reference card uses the server ID, display name, gender and preview URL. The repository contains nine entries classified as man and seven as woman. Other metadata values are represented in All Models. A 4:5 preview well contains the full original aspect ratio. TanStack Query caches private preview bytes on demand and object URLs are released when the view changes.

## Reusable frontend pieces

| Component | Responsibility |
|---|---|
| AppShell | Persistent navigation, account and balance, skip link and native mobile drawer. |
| WorkspaceHeading, WorkspaceSection | Shared headings, sections and contextual actions. |
| LoadingCards, EmptyState, WorkspaceError | Loading, empty and error feedback. |
| FramedImage, ReferenceImage, ModelCard | Contained image presentation and authenticated model previews. |
| GarmentUpload, GarmentDetail, GarmentCard | Front and back upload, analysis and confirmation, reusable across library and creation. |
| PhotoshootRow, RecentOutput, OutputCard, ImageLightbox | History, result status, protected previews, comparison, review and downloads. |

## Changed files

- Authenticated routes and stylesheet in [the app route group](../apps/web/src/app/(app)/), including new gallery, garments and photoshoot index routes. Shoot, saved looks, settings and tools moved into the group with their public paths retained.
- Components in [the workspace component directory](../apps/web/src/components/workspace/), plus AppShell, AuthForm, OutputCard and ProtectedImage.
- The public root redirect and shared preview rules in app/page.tsx and app/globals.css. The blog editor now snapshots preview HTML on open to clear its existing render-time ref lint error.
- Reference preset associations, removal of demo assets from the picker configuration, private preview client, saved-look client and workspace helpers in config/ and lib/.
- Regression tests in tests/locked-shoot.test.ts, tests/upload-transition.test.ts, tests/workspace.test.ts and tests/workspace.browser.mjs.
- Browser captures and their [screenshot index](../screenshots/drapecam/README.md).

## Verification scope

The browser suite intercepts requests on localhost and uses the application's existing library photos. The screenshot fixture uses existing reference photos to exercise result presentation. The fixture exercises requests and UI states without submitting a provider call or persisting records. Generation fidelity and an authenticated production workspace require a live smoke test.

Run the frontend checks from `apps/web` with the existing `npm test`, `npm run typecheck`, `npm run lint` and `npm run build` commands. For the separate browser suite, start the local build on port 3042 and run `node apps/web/tests/workspace.browser.mjs` from the repository root. Set `DRAPECAM_CHROME` for a different Chrome binary or `DRAPECAM_SCREENSHOTS` to capture screenshots.
