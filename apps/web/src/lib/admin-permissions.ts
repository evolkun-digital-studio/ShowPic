// Shapes of the administrator endpoints and the small calculations of the permission editor.
// No imports on purpose: tests/admin-access.test.ts runs this file directly with node --test.

export type AdminRow = {
  id: string; name: string | null; email: string; role: "admin" | "super_admin"; status: string; last_login_at: string | null; last_active_at: string | null;
  two_factor: boolean; active_sessions: number; created_at: string; permissions: number; granted: number; revoked: number;
};
export type AdminDetail = AdminRow & { revision: number; effective: string[] };
export type Invitation = { id: string; email: string; name: string | null; expires_at: string; expired: boolean };
export type Action = { key: string; label: string; default: boolean; sensitive: boolean };
export type Module = { key: string; label: string; protected: boolean; actions: Action[] };
export type Change = { id: string; action: string; by: string | null; reason: string | null; before: Record<string, unknown> | null; after: Record<string, unknown> | null; created_at: string };

/** Protected modules belong to super admins and cannot be given away. */
export const editable = (registry: Module[]): Module[] => registry.filter((module) => !module.protected);
export const defaults = (registry: Module[]): Set<string> => new Set(editable(registry).flatMap((module) => module.actions.filter((action) => action.default).map((action) => action.key)));
export const all = (registry: Module[]): Set<string> => new Set(editable(registry).flatMap((module) => module.actions.map((action) => action.key)));

export function changes(registry: Module[], before: Iterable<string>, after: Set<string>) {
  const had = new Set(before);
  const actions = editable(registry).flatMap((module) => module.actions);
  const granted = actions.filter(({ key }) => after.has(key) && !had.has(key));
  const revoked = actions.filter(({ key }) => !after.has(key) && had.has(key));
  return { granted, revoked, sensitive: [...granted, ...revoked].some((action) => action.sensitive) };
}

/** Modules and actions whose name contains every word. A matching module keeps all its actions. */
export function search(registry: Module[], text: string): Module[] {
  const terms = text.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (value: string) => terms.every((term) => value.toLowerCase().includes(term));
  return registry.flatMap((module) => {
    if (matches(module.label)) return [module];
    const actions = module.actions.filter((action) => matches(`${module.label} ${action.label} ${action.key}`));
    return actions.length ? [{ ...module, actions }] : [];
  });
}
