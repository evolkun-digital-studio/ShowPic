// What the login, sign-up and password forms ask for and say. No imports on purpose: tests/auth-form.test.ts runs
// this file directly with node --test.

export type AuthMode = "login" | "signup" | "forgot" | "reset";
export type AuthField = "brand_name" | "name" | "email" | "password";
export type AuthValues = Record<AuthField, string>;
export type FieldErrors = Partial<Record<AuthField, string>>;

export const AUTH_PATHS: Record<AuthMode, string> = {
  login: "/login", signup: "/signup", forgot: "/forgot-password", reset: "/reset-password",
};
export const modeOf = (path: string): AuthMode =>
  (Object.keys(AUTH_PATHS) as AuthMode[]).find((mode) => AUTH_PATHS[mode] === path) ?? "login";

/** Fields shown in each mode, in reading order. */
export const MODE_FIELDS: Record<AuthMode, AuthField[]> = {
  login: ["email", "password"],
  signup: ["brand_name", "name", "email", "password"],
  forgot: ["email"],
  reset: ["password"],
};

export function validateAuth(mode: AuthMode, values: AuthValues): FieldErrors {
  const errors: FieldErrors = {};
  const shown = MODE_FIELDS[mode];
  if (shown.includes("brand_name") && !values.brand_name.trim()) errors.brand_name = "Enter your brand name";
  if (shown.includes("email")) {
    const email = values.email.trim();
    if (!email) errors.email = "Enter your email address";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) errors.email = "Enter a valid email address, like name@brand.com";
  }
  if (shown.includes("password")) {
    if (!values.password) errors.password = mode === "login" ? "Enter your password" : "Choose a password";
    else if (mode !== "login" && values.password.length < 8) errors.password = "Use at least 8 characters";
  }
  return errors;
}

/** A server answer as a message beside its field, or for the whole form. */
export function explainError(error: unknown): { field?: AuthField; message: string } {
  const { code, status, message } = (error ?? {}) as { code?: string; status?: number; message?: string };
  if (code === "email_taken") return { field: "email", message: "This email already has an account. Log in instead." };
  if (code === "validation_error") return { message: "Some details were not accepted. Check them and try again." };
  if (code === "rate_limited") return { message: "Too many attempts. Wait a minute and try again." };
  if (status === undefined) return { message: "We could not reach the server. Check your connection and try again." };
  if (status >= 500 && code !== "password_reset_unavailable") return { message: "Something went wrong on our side. Please try again." };
  return { message: message || "Something went wrong. Please try again." };
}

const GOOGLE_ERRORS: Record<string, string> = {
  google_cancelled: "Google sign-in was cancelled.",
  google_email_exists: "This email already has a password account. Log in with your password.",
  google_unavailable: "Google sign-in is not available right now.",
};
/** ?error=… set by the Google callback; unknown values never reach the page. */
export const googleError = (code: string | undefined) =>
  code?.startsWith("google_") ? GOOGLE_ERRORS[code] ?? "Google sign-in did not work. Please try again." : undefined;
