# Permission registry

Source: `backend/app/security/permissions.py`. 55 permissions in 22 modules. The permission editor is
built from this list.

Order of evaluation: super admin → protected → personal revocation → personal grant → role default → refused.

"Default" is what an ordinary administrator has without an override. Three start switched off because they hand out
money or bulk data: `credits.adjust`, `users.export` and `audit_logs.export`. "Sensitive" is a label in the editor; whether
an endpoint asks for a fresh code is decided at the endpoint ([API](DRAPECAM_ADMIN_API.md)).

| Module | Permission | Meaning | Default | Sensitive |
|---|---|---|---|---|
| **Dashboard** | `dashboard.view` | View | yes |  |
| **Homepage images** | `homepage.view` | View | yes |  |
| **Homepage images** | `homepage.edit` | Change images | yes |  |
| **Style library** | `style_library.view` | View | yes |  |
| **Style library** | `style_library.create` | Create | yes |  |
| **Style library** | `style_library.edit` | Edit | yes |  |
| **Style library** | `style_library.delete` | Delete | yes |  |
| **Model library** | `models.view` | View | yes |  |
| **Model library** | `models.create` | Create | yes |  |
| **Model library** | `models.edit` | Edit | yes |  |
| **Model library** | `models.approve` | Approve | yes |  |
| **Model library** | `models.delete` | Delete photos | yes |  |
| **Garment management** | `garments.view` | View classifications | yes |  |
| **Garment management** | `garments.review` | Review classifications | yes |  |
| **Blog management** | `blogs.view` | View | yes |  |
| **Blog management** | `blogs.create` | Create | yes |  |
| **Blog management** | `blogs.edit` | Edit | yes |  |
| **Blog management** | `blogs.publish` | Publish and schedule | yes |  |
| **Blog management** | `blogs.delete` | Delete and restore | yes |  |
| **Blog management** | `blogs.configure` | Categories, tags, authors and settings | yes |  |
| **Authentication page** | `auth_page.view` | View | yes |  |
| **Authentication page** | `auth_page.edit` | Edit drafts | yes |  |
| **Authentication page** | `auth_page.publish` | Publish | yes |  |
| **Subscription popups** | `popups.view` | View and results | yes |  |
| **Subscription popups** | `popups.edit` | Edit drafts | yes |  |
| **Subscription popups** | `popups.publish` | Publish | yes |  |
| **Subscriptions** | `subscriptions.view` | View | yes |  |
| **Subscriptions** | `subscriptions.manage` | Change plans and prices | yes | yes |
| **Credits** | `credits.view` | View | yes |  |
| **Credits** | `credits.adjust` | Adjust balances | **no** | yes |
| **Image generations** | `generations.view` | View | yes |  |
| **User feedback** | `feedback.view` | View | yes |  |
| **AI learning** | `learning.view` | View | yes |  |
| **AI learning** | `learning.configure` | Configure | yes |  |
| **Fashion intelligence** | `intelligence.view` | View | yes |  |
| **Fashion intelligence** | `intelligence.configure` | Configure | yes |  |
| **Fashion intelligence** | `intelligence.operate` | Run sources and models | yes |  |
| **Datasets** | `datasets.view` | View | yes |  |
| **Datasets** | `datasets.create` | Build | yes |  |
| **User management** | `users.view` | View | yes |  |
| **User management** | `users.restrict` | Restrict | yes | yes |
| **User management** | `users.suspend` | Suspend | yes | yes |
| **User management** | `users.block` | Block | yes | yes |
| **User management** | `users.reactivate` | Reactivate | yes | yes |
| **User management** | `users.export` | Export as CSV | **no** | yes |
| **Sessions** | `sessions.view` | View | yes |  |
| **Sessions** | `sessions.revoke` | Revoke | yes | yes |
| **Email blacklist** | `blacklist.view` | View | yes |  |
| **Email blacklist** | `blacklist.manage` | Add and remove | yes | yes |
| **Security monitor** | `security.view` | View events | yes |  |
| **Security monitor** | `security.review` | Review events | yes | yes |
| **Audit log** | `audit_logs.view` | View | yes |  |
| **Audit log** | `audit_logs.export` | Export as CSV | **no** | yes |
| **Administrators** | `admins.manage` | Manage administrators and permissions | super admin only | yes |
| **Security settings** | `security_settings.manage` | Change authentication policy | super admin only | yes |

## Adding a module

1. Add `_m("reports", "Reports", ("view", "View"))` to `MODULES`.
2. Put `Depends(permit("reports.view"))` on the endpoints. `test_every_admin_endpoint_declares_a_permission` fails otherwise.
3. Add the page to `apps/web/src/lib/admin-access.ts` and the sidebar. `tests/admin-access.test.ts` fails otherwise.

Every administrator gets the new actions that have a default of yes; no migration is needed.
