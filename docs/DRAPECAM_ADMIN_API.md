# API: accounts, administration and security

Generated from the routes of the running application. Interactive description: `/docs` of the API.

- Errors: `{"error": {"code", "message", ...}}`. 401 = log in again, 403 = not allowed, 409 = changed meanwhile.
- **Recent code**: a code entered in the last ten minutes (`POST /v1/admin/auth/step-up`). Otherwise 403 `step_up_required`.
- Changes to people take a `reason` (3–500 characters). Permission and policy changes take `expected_revision`.
- Lists: `page`, `size` (up to 100), and answer `{items, total}`. Exports stop at 10,000 rows.
- The browser reaches admin endpoints through `/internal/admin/backend/...`, which adds the token from the cookie.

## Customer login and account

| Method | Path | Needs |
|---|---|---|
| POST | `/v1/auth/signup` | — |
| POST | `/v1/auth/login` | — |
| GET | `/v1/auth/me` | customer session |
| POST | `/v1/auth/2fa/verify` | — |
| POST | `/v1/auth/2fa/enroll` | — |
| POST | `/v1/auth/2fa/enroll/confirm` | — |
| POST | `/v1/auth/refresh` | — |
| POST | `/v1/auth/logout` | customer session |
| GET | `/v1/account/sessions` | customer session |
| DELETE | `/v1/account/sessions/{session_id}` | customer session |
| POST | `/v1/account/sessions/revoke-others` | customer session |
| GET | `/v1/account/2fa` | customer session |
| POST | `/v1/account/2fa/enroll` | customer session |
| POST | `/v1/account/2fa/confirm` | customer session |
| POST | `/v1/account/2fa/recovery-codes` | customer session |
| POST | `/v1/account/2fa/disable` | customer session |
| POST | `/v1/auth/password/forgot` | — |
| POST | `/v1/auth/password/reset` | — |
| GET | `/v1/auth/google/start` | — |
| POST | `/v1/auth/google/link` | customer session |
| GET | `/v1/auth/google/callback` | — |
| POST | `/v1/auth/google/session` | — |
| GET | `/v1/auth/page` | — |
| GET | `/v1/auth/page/image/{image_id}` | — |
| DELETE | `/v1/account` | customer session |

## Administrators, users and security

| Method | Path | Needs |
|---|---|---|
| POST | `/v1/admin/auth/login` | — |
| POST | `/v1/admin/auth/2fa/verify` | — |
| POST | `/v1/admin/auth/2fa/enroll` | — |
| POST | `/v1/admin/auth/2fa/enroll/confirm` | — |
| GET | `/v1/admin/auth/me` | any administrator |
| POST | `/v1/admin/auth/step-up` | any administrator |
| POST | `/v1/admin/auth/logout` | any administrator |
| GET | `/v1/admin/auth/sessions` | any administrator |
| POST | `/v1/admin/auth/sessions/revoke-others` | any administrator |
| POST | `/v1/admin/auth/recovery-codes` | any administrator |
| POST | `/v1/admin/auth/device` | any administrator |
| POST | `/v1/admin/auth/device/confirm` | any administrator |
| POST | `/v1/admin/auth/invitations/accept` | — |
| GET | `/v1/admin/admins/registry` | `admins.manage` |
| GET | `/v1/admin/admins` | `admins.manage` |
| GET | `/v1/admin/admins/invitations` | `admins.manage` |
| POST | `/v1/admin/admins/invitations` | `admins.manage` + recent code |
| DELETE | `/v1/admin/admins/invitations/{invitation_id}` | `admins.manage` + recent code |
| GET | `/v1/admin/admins/{admin_id}` | `admins.manage` |
| GET | `/v1/admin/admins/{admin_id}/history` | `admins.manage` |
| PUT | `/v1/admin/admins/{admin_id}/permissions` | `admins.manage` + recent code |
| POST | `/v1/admin/admins/{admin_id}/permissions/restore` | `admins.manage` + recent code |
| PUT | `/v1/admin/admins/{admin_id}/role` | `admins.manage` + recent code |
| POST | `/v1/admin/admins/{admin_id}/disable` | `admins.manage` + recent code |
| POST | `/v1/admin/admins/{admin_id}/enable` | `admins.manage` + recent code |
| POST | `/v1/admin/admins/{admin_id}/reset-2fa` | `admins.manage` + recent code |
| GET | `/v1/admin/security/events` | `security.view` |
| GET | `/v1/admin/security/events/{event_id}` | `security.view` |
| PATCH | `/v1/admin/security/events/{event_id}` | `security.review` |
| GET | `/v1/admin/sessions` | `sessions.view` |
| POST | `/v1/admin/sessions/{session_id}/revoke` | `sessions.revoke` |
| POST | `/v1/admin/users/{user_id}/sessions/revoke` | `sessions.revoke` + recent code |
| GET | `/v1/admin/blacklist` | `blacklist.view` |
| POST | `/v1/admin/blacklist` | `blacklist.manage` + recent code |
| POST | `/v1/admin/blacklist/{entry_id}/remove` | `blacklist.manage` + recent code |
| GET | `/v1/admin/audit-logs` | `audit_logs.view` |
| GET | `/v1/admin/audit-logs/actions` | `audit_logs.view` |
| GET | `/v1/admin/audit-logs/export` | `audit_logs.export` + recent code |
| GET | `/v1/admin/security/settings` | `security_settings.manage` |
| PUT | `/v1/admin/security/settings` | `security_settings.manage` + recent code |
| GET | `/v1/admin/users/metrics` | `users.view` |
| GET | `/v1/admin/users` | `users.view` |
| GET | `/v1/admin/users/export` | `users.export` + recent code |
| GET | `/v1/admin/users/{user_id}` | `users.view` |
| GET | `/v1/admin/users/{user_id}/{section}` | `users.view` |
| PUT | `/v1/admin/users/{user_id}/status` | `users.restrict`, `.suspend`, `.block` (+ recent code) or `.reactivate` |
| POST | `/v1/admin/users/{user_id}/credits` | `credits.adjust` + recent code |

## Content endpoints and their permission

These existed before; each now needs its own permission.

| Method | Path | Needs |
|---|---|---|
| GET | `/v1/admin/garment-classifications` | `garments.view` |
| POST | `/v1/admin/garment-classifications/{record_id}/review` | `garments.review` |
| GET | `/v1/admin/homepage/hero` | `homepage.view` |
| PUT | `/v1/admin/homepage/hero/{slot}` | `homepage.edit` |
| PUT | `/v1/admin/homepage/images/{slot}` | `homepage.edit` |
| DELETE | `/v1/admin/homepage/images/{slot}` | `homepage.edit` |
| GET | `/v1/admin/settings/self-learning` | `learning.view` |
| PATCH | `/v1/admin/settings/self-learning` | `learning.configure` |
| GET | `/v1/admin/settings/self-learning/insights` | `learning.view` |
| PATCH | `/v1/admin/settings/self-learning/weaknesses/{weakness_id}` | `learning.configure` |
| GET | `/v1/admin/appearance/auth-page` | `auth_page.view` |
| POST | `/v1/admin/appearance/auth-page/image` | `auth_page.edit` |
| GET | `/v1/admin/appearance/auth-page/image/{image_id}` | `auth_page.view` |
| PUT | `/v1/admin/appearance/auth-page/draft` | `auth_page.edit` |
| DELETE | `/v1/admin/appearance/auth-page/draft` | `auth_page.edit` |
| POST | `/v1/admin/appearance/auth-page/publish` | `auth_page.publish` |
| GET | `/v1/admin/appearance/subscription-popups` | `popups.view` |
| PUT | `/v1/admin/appearance/subscription-popups/draft` | `popups.edit` |
| DELETE | `/v1/admin/appearance/subscription-popups/draft` | `popups.edit` |
| POST | `/v1/admin/appearance/subscription-popups/publish` | `popups.publish` |
| POST | `/v1/admin/appearance/subscription-popups/image` | `popups.edit` |
| GET | `/v1/admin/appearance/subscription-popups/image/{image_id}` | `popups.view` |
| PATCH | `/v1/admin/appearance/subscription-popups/presets/{preset_id}` | `subscriptions.manage` |
| POST | `/v1/admin/appearance/subscription-popups/plan` | `subscriptions.manage` |
| GET | `/v1/admin/appearance/subscription-popups/analytics` | `popups.view` |
| GET | `/v1/admin/intelligence` | `intelligence.view` |
| GET | `/v1/admin/intelligence/settings` | `intelligence.view` |
| PATCH | `/v1/admin/intelligence/settings` | `intelligence.configure` |
| POST | `/v1/admin/intelligence/sources` | `intelligence.configure` |
| GET | `/v1/admin/intelligence/sources` | `intelligence.view` |
| GET | `/v1/admin/intelligence/sources/{source_id}/observations` | `intelligence.view` |
| PATCH | `/v1/admin/intelligence/sources/{source_id}` | `intelligence.configure` |
| POST | `/v1/admin/intelligence/sources/{source_id}/import` | `intelligence.operate` |
| POST | `/v1/admin/intelligence/sources/{source_id}/crawl` | `intelligence.operate` |
| GET | `/v1/admin/intelligence/crawl-runs` | `intelligence.view` |
| POST | `/v1/admin/intelligence/trends/recalculate` | `intelligence.operate` |
| GET | `/v1/admin/intelligence/trends` | `intelligence.view` |
| GET | `/v1/admin/intelligence/models` | `intelligence.view` |
| POST | `/v1/admin/intelligence/models/{version_id}/rollback` | `intelligence.operate` |
| GET | `/v1/admin/intelligence/quality-analytics` | `intelligence.view` |
| GET | `/v1/admin/intelligence/health` | `intelligence.view` |
| GET | `/v1/admin/intelligence/jobs` | `intelligence.view` |
| POST | `/v1/admin/intelligence/actions` | `intelligence.operate` |
| GET | `/v1/admin/intelligence/training-history` | `intelligence.view` |
| POST | `/v1/admin/datasets` | `datasets.create` |
| GET | `/v1/admin/datasets` | `datasets.view` |
| GET | `/v1/admin/style-library/{entry_id}/image` | `style_library.view` |
| GET | `/v1/admin/style-library` | `style_library.view` |
| GET | `/v1/admin/style-library/schema` | `style_library.view` |
| POST | `/v1/admin/style-library` | `style_library.create` |
| PUT | `/v1/admin/style-library/{entry_id}` | `style_library.edit` |
| PUT | `/v1/admin/style-library/{entry_id}/image` | `style_library.edit` |
| DELETE | `/v1/admin/style-library/{entry_id}` | `style_library.delete` |
| GET | `/v1/admin/model-identities` | `models.view` |
| POST | `/v1/admin/model-identities` | `models.create` |
| PUT | `/v1/admin/model-identities/order` | `models.edit` |
| GET | `/v1/admin/model-identities/{model_id}` | `models.view` |
| PATCH | `/v1/admin/model-identities/{model_id}` | `models.edit` |
| POST | `/v1/admin/model-identities/{model_id}/uploads` | `models.edit` |
| POST | `/v1/admin/model-identities/{model_id}/reprocess` | `models.edit` |
| POST | `/v1/admin/model-identities/{model_id}/draft` | `models.edit` |
| DELETE | `/v1/admin/model-identities/{model_id}/draft` | `models.edit` |
| PUT | `/v1/admin/model-identities/{model_id}/regions` | `models.edit` |
| POST | `/v1/admin/model-identities/{model_id}/approve` | `models.approve` |
| DELETE | `/v1/admin/model-identities/{model_id}/photos` | `models.delete` |
| GET | `/v1/admin/model-identities/{model_id}/assets/{asset_id}/image` | `models.view` |
| GET | `/v1/admin/blogs` | `blogs.view` |
| GET | `/v1/admin/blogs/media` | `blogs.view` |
| POST | `/v1/admin/blogs/media` | `blogs.edit` |
| GET | `/v1/admin/blogs/media/{media_id}` | `blogs.view` |
| PATCH | `/v1/admin/blogs/media/{media_id}` | `blogs.edit` |
| GET | `/v1/admin/blogs/{post_id}` | `blogs.view` |
| POST | `/v1/admin/blogs` | `blogs.create` |
| PUT | `/v1/admin/blogs/{post_id}` | `blogs.edit` |
| PATCH | `/v1/admin/blogs/{post_id}/schedule` | `blogs.publish` |
| PATCH | `/v1/admin/blogs/{post_id}/unschedule` | `blogs.publish` |
| POST | `/v1/admin/blogs/bulk` | `blogs.view` |
| PATCH | `/v1/admin/blogs/{post_id}/status/{action}` | `blogs.view` |
| DELETE | `/v1/admin/blogs/{post_id}` | `blogs.delete` |
| PATCH | `/v1/admin/blogs/{post_id}/restore` | `blogs.delete` |
| POST | `/v1/admin/blogs/{post_id}/duplicate` | `blogs.create` |
| PATCH | `/v1/admin/blogs/{post_id}/review` | `blogs.publish` |
| GET | `/v1/admin/blogs/{post_id}/revisions` | `blogs.view` |
| GET | `/v1/admin/blogs/{post_id}/revisions/{left_id}/compare/{right_id}` | `blogs.view` |
| POST | `/v1/admin/blogs/{post_id}/revisions/{revision_id}/restore` | `blogs.edit` |
| GET | `/v1/admin/blogs/configuration/settings` | `blogs.view` |
| PUT | `/v1/admin/blogs/configuration/settings` | `blogs.configure` |
| GET | `/v1/admin/blogs/catalog/{kind}` | `blogs.view` |
| POST | `/v1/admin/blogs/catalog/{kind}` | `blogs.configure` |
| PUT | `/v1/admin/blogs/catalog/{kind}/{term_id}` | `blogs.configure` |
| DELETE | `/v1/admin/blogs/catalog/{kind}/{term_id}` | `blogs.configure` |
| GET | `/v1/admin/blogs/configuration/redirects` | `blogs.view` |
| PUT | `/v1/admin/blogs/configuration/redirects` | `blogs.configure` |
| DELETE | `/v1/admin/blogs/configuration/redirects/{slug}` | `blogs.configure` |
