export type Metrics = Record<"total" | "registered_today" | "registered_7_days" | "registered_30_days" | "active_daily" | "active_monthly" | "logged_in_24_hours" |
  "verified" | "unverified" | "status_active" | "status_restricted" | "status_suspended" | "status_blocked" | "two_factor" | "open_sessions" | "blacklisted" |
  "open_security_events" | "paid" | "trial", number>;
export type Status = "active" | "restricted" | "suspended" | "blocked";
/** null: the administrator has no permission for that column. */
export type UserRow = {
  id: string; name: string | null; email: string; role: "user" | "admin" | "super_admin"; status: Status; status_expires_at: string | null; created_at: string;
  last_login_at: string | null; last_active_at: string | null; email_verified: boolean; provider: "password" | "google"; plan: string | null; credits: number | null;
  two_factor: boolean; blacklisted: boolean; flags: number | null;
};
export type UserDetail = UserRow & {
  restricted_features: string[]; workspace_id: string | null; workspace_name: string | null; email_verified_at: string | null; trial_ends_at: string | null;
  generations?: { succeeded: number; failed: number; kept: number }; credits_used?: number; failed_logins_30_days?: number;
  sections: string[]; actions: ("restrict" | "suspend" | "block" | "reactivate")[]; can_blacklist: boolean; can_adjust_credits: boolean; can_revoke_sessions: boolean;
};
export const PLAN_NAMES: Record<string, string> = { free: "Free", trial: "Trial", trial_ended: "Trial ended", pro: "Pro" };
/** Keep in step with FEATURES in backend/app/security/accounts.py */
export const FEATURES: [string, string][] = [
  ["image_generation", "Image generation"], ["garment_uploads", "Garment uploads"], ["image_editing", "Image editing tools"],
  ["downloads", "Downloads"], ["credit_consumption", "Anything that spends credits"],
];
