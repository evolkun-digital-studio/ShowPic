"""The permission registry and how a permission is decided.

To add an administration module: add a Module here and put `Depends(permit("module.action"))` on its endpoints. The
permission editor, the sidebar and the effective-permission API read this list; tests/test_security_permissions.py fails
if an /v1/admin endpoint declares no permission.

`default` is what an Admin gets without a personal override. Operational actions default to True. An action that hands
out money or bulk personal data defaults to False until a super admin grants it (docs/DRAPECAM_PERMISSION_REGISTRY.md).
"""

from collections.abc import Mapping
from dataclasses import dataclass

USER, ADMIN, SUPER_ADMIN = "user", "admin", "super_admin"
STAFF = (ADMIN, SUPER_ADMIN)


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    default: bool = True
    sensitive: bool = False  # the editor asks for a reason


@dataclass(frozen=True)
class Module:
    key: str
    label: str
    actions: tuple[Action, ...]
    protected: bool = False  # super admins only; can never be granted


def _m(key: str, label: str, *actions: tuple, protected: bool = False) -> Module:
    return Module(key, label, tuple(Action(f"{key}.{a[0]}", a[1], *a[2:]) for a in actions), protected)


MODULES: tuple[Module, ...] = (
    _m("dashboard", "Dashboard", ("view", "View")),
    _m("homepage", "Homepage images", ("view", "View"), ("edit", "Change images")),
    _m(
        "style_library", "Style library", ("view", "View"), ("create", "Create"), ("edit", "Edit"), ("delete", "Delete")
    ),
    _m(
        "models",
        "Model library",
        ("view", "View"),
        ("create", "Create"),
        ("edit", "Edit"),
        ("approve", "Approve"),
        ("delete", "Delete photos"),
    ),
    _m("garments", "Garment management", ("view", "View classifications"), ("review", "Review classifications")),
    _m(
        "blogs",
        "Blog management",
        ("view", "View"),
        ("create", "Create"),
        ("edit", "Edit"),
        ("publish", "Publish and schedule"),
        ("delete", "Delete and restore"),
        ("configure", "Categories, tags, authors and settings"),
    ),
    _m("auth_page", "Authentication page", ("view", "View"), ("edit", "Edit drafts"), ("publish", "Publish")),
    _m("popups", "Subscription popups", ("view", "View and results"), ("edit", "Edit drafts"), ("publish", "Publish")),
    _m("subscriptions", "Subscriptions", ("view", "View"), ("manage", "Change plans and prices", True, True)),
    _m("credits", "Credits", ("view", "View"), ("adjust", "Adjust balances", False, True)),
    _m("generations", "Image generations", ("view", "View")),
    _m("feedback", "User feedback", ("view", "View")),
    _m("learning", "AI learning", ("view", "View"), ("configure", "Configure")),
    _m(
        "intelligence",
        "Fashion intelligence",
        ("view", "View"),
        ("configure", "Configure"),
        ("operate", "Run sources and models"),
    ),
    _m("datasets", "Datasets", ("view", "View"), ("create", "Build")),
    _m(
        "users",
        "User management",
        ("view", "View"),
        ("restrict", "Restrict", True, True),
        ("suspend", "Suspend", True, True),
        ("block", "Block", True, True),
        ("reactivate", "Reactivate", True, True),
        ("export", "Export as CSV", False, True),
    ),
    _m("sessions", "Sessions", ("view", "View"), ("revoke", "Revoke", True, True)),
    _m("blacklist", "Email blacklist", ("view", "View"), ("manage", "Add and remove", True, True)),
    _m("security", "Security monitor", ("view", "View events"), ("review", "Review events", True, True)),
    _m("audit_logs", "Audit log", ("view", "View"), ("export", "Export as CSV", False, True)),
    _m("admins", "Administrators", ("manage", "Manage administrators and permissions", False, True), protected=True),
    _m(
        "security_settings",
        "Security settings",
        ("manage", "Change authentication policy", False, True),
        protected=True,
    ),
)

ACTIONS: dict[str, Action] = {a.key: a for m in MODULES for a in m.actions}
PROTECTED = frozenset(a.key for m in MODULES if m.protected for a in m.actions)
CONFIGURABLE = frozenset(ACTIONS) - PROTECTED
DEFAULTS = frozenset(k for k in CONFIGURABLE if ACTIONS[k].default)


def effective(role: str, overrides: Mapping[str, bool]) -> frozenset[str]:
    """Account status and 2FA are checked before this. Then: protected, revocation, grant, role default, deny.

    Overrides whose permission no longer exists (a removed module) or became protected have no effect.
    """
    if role == SUPER_ADMIN:
        return frozenset(ACTIONS)
    if role != ADMIN:
        return frozenset()
    return frozenset(k for k in CONFIGURABLE if overrides.get(k, k in DEFAULTS))


def registry() -> list[dict]:
    return [
        {
            "key": m.key,
            "label": m.label,
            "protected": m.protected,
            "actions": [
                {"key": a.key, "label": a.label, "default": a.key in DEFAULTS, "sensitive": a.sensitive}
                for a in m.actions
            ],
        }
        for m in MODULES
    ]
