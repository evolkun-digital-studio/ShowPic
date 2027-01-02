"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type InputHTMLAttributes, type MouseEvent, type ReactNode } from "react";
import { Eye, EyeOff } from "lucide-react";
import { ResponsiveAuthPicture } from "@/components/auth/AuthPicture";
import styles from "@/components/auth/auth.module.css";
import { CodeForm, Enrol, RecoveryCodes, type Look } from "@/components/security/TwoFactor";
import { Spinner } from "@/components/ui";
import { API_URL, api, type LoginResult } from "@/lib/api";
import {
  AUTH_PATHS, MODE_FIELDS, explainError, googleError, modeOf, validateAuth,
  type AuthField, type AuthMode, type AuthValues, type FieldErrors,
} from "@/lib/auth-form";
import { endOtherAdmin } from "@/lib/admin-handover";
import type { AuthPageConfig } from "@/lib/auth-page";
import { session } from "@/lib/session";
import { safeNext } from "@/lib/use-session";

const COPY: Record<AuthMode, { page: string; submit: string; busy: string }> = {
  login: { page: "Log in", submit: "Log in", busy: "Logging in…" },
  signup: { page: "Create an account", submit: "Create account", busy: "Creating your account…" },
  forgot: { page: "Forgot password", submit: "Email me a reset link", busy: "Sending…" },
  reset: { page: "Choose a new password", submit: "Save new password", busy: "Saving…" },
};

const LOOK: Look = { input: styles.input, primary: styles.primary, link: styles.link, error: styles.fieldError };
/** What follows a correct password when the account has, or needs, two-factor authentication. */
type SecondStep = { challenge: string; purpose: "verify" | "enroll" } | { codes: string[]; token: string };

type Notice = { tone: "info" | "error"; text: string };
export type AuthQuery = { next?: string; expired?: boolean; google?: boolean; error?: string };

function Field({ name, label, aside, error, hint, children, ...input }: InputHTMLAttributes<HTMLInputElement> & {
  name: AuthField; label: string; aside?: string; error?: string; hint?: string; children?: ReactNode;
}) {
  const id = `auth-${name}`;
  const note = error ?? hint;
  return (
    <div className={styles.field}>
      <label htmlFor={id} className={styles.label}>{label}{aside && <span>{aside}</span>}</label>
      <div className={styles.control}>
        <input id={id} name={name} className={styles.input} aria-invalid={!!error} aria-describedby={note ? `${id}-note` : undefined} {...input} />
        {children}
      </div>
      {note && <p id={`${id}-note`} className={error ? styles.fieldError : styles.hint}>{note}</p>}
    </div>
  );
}

function GoogleMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden>
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.7 1.2 9.2 3.6l6.9-6.9C35.9 2.4 30.5 0 24 0 14.6 0 6.5 5.4 2.6 13.2l8 6.2C12.4 13.7 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M47 24.6c0-1.6-.2-3.1-.4-4.6H24v9h12.9c-.6 3-2.2 5.5-4.8 7.2l7.7 6C44.4 38 47 31.9 47 24.6z" />
      <path fill="#FBBC05" d="M10.5 28.6A14.5 14.5 0 0 1 9.8 24c0-1.6.3-3.2.8-4.6l-8-6.2A24 24 0 0 0 0 24c0 3.9.9 7.5 2.6 10.8l7.9-6.2z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.7-6c-2.2 1.4-4.9 2.3-8.2 2.3-6.3 0-11.6-4.2-13.5-9.9l-8 6.2C6.5 42.6 14.6 48 24 48z" />
    </svg>
  );
}

/** Every signed-out page: one full-page layout whose form changes in place, so the photo and what was typed stay put. */
export function AuthForm({ config, query }: { config: AuthPageConfig; query: AuthQuery }) {
  const router = useRouter();
  const mode = modeOf(usePathname());
  const fields = MODE_FIELDS[mode];
  const [values, setValues] = useState<AuthValues>({ brand_name: "", name: "", email: "", password: "" });
  const [errors, setErrors] = useState<FieldErrors>({});
  const [visible, setVisible] = useState(false);
  const [loading, setLoading] = useState(false);
  const [finishing, setFinishing] = useState(!!query.google); // back from Google, collecting the session
  const [notice, setNotice] = useState<Notice | null>(() => {
    const failed = googleError(query.error);
    if (failed) return { tone: "error", text: failed };
    return query.expired ? { tone: "info", text: "Your session expired. Log in again to continue." } : null;
  });
  const [second, setSecond] = useState<SecondStep | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const busy = useRef(false); // set before React re-renders, so a double click sends one request
  const collected = useRef(false);
  const pictures = { ...config.picture, tablet: config.tablet, mobile: config.mobile };
  const resetOff = mode === "forgot" && !config.password_reset;

  const enter = async (token: string) => {
    session.signIn(token);
    await endOtherAdmin(api.me);
    router.replace(safeNext(query.next, "/dashboard"));
  };
  /** Into the workspace, or to the step that is still missing. True when this page is about to be left. */
  const proceed = (result: LoginResult): boolean => {
    if (result.access_token && result.recovery_codes) setSecond({ codes: result.recovery_codes, token: result.access_token });
    else if (result.access_token) { void enter(result.access_token); return true; }
    else if (result.challenge && result.two_factor) setSecond({ challenge: result.challenge, purpose: result.two_factor });
    return false;
  };
  const restart = () => {
    setSecond(null);
    setValues((current) => ({ ...current, password: "" }));
  };

  useEffect(() => {
    document.title = `${COPY[mode].page} — Drapecam`;
  }, [mode]);

  useEffect(() => {
    if (!query.google || collected.current) return;
    collected.current = true; // the handoff works once; Strict Mode runs effects twice
    api.googleSession().then((result) => { if (!proceed(result)) setFinishing(false); }).catch((error: unknown) => {
      setFinishing(false);
      setNotice({ tone: "error", text: explainError(error).message });
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on arrival
  }, []);

  const href = (to: AuthMode) => {
    const next = query.next ? `?${new URLSearchParams({ next: query.next })}` : "";
    return AUTH_PATHS[to] + next;
  };
  function show(to: AuthMode, message: Notice | null = null) {
    setErrors({});
    setNotice(message);
    setVisible(false);
    setValues((current) => ({ ...current, password: "" }));
    window.history.pushState(null, "", href(to));
  }
  const switchTo = (to: AuthMode) => ({
    href: href(to),
    onClick: (event: MouseEvent) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return; // a new tab, as asked
      event.preventDefault();
      if (!busy.current) show(to);
    },
  });

  const bind = (name: AuthField) => ({
    name,
    value: values[name],
    error: errors[name],
    onChange: (event: { target: { value: string } }) => {
      const { value } = event.target;
      setValues((current) => ({ ...current, [name]: value }));
      if (errors[name]) setErrors((current) => ({ ...current, [name]: undefined }));
    },
  });

  function reject(found: FieldErrors) {
    setErrors(found);
    const first = fields.find((name) => found[name]);
    if (first) form.current?.querySelector<HTMLInputElement>(`[name="${first}"]`)?.focus();
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy.current || resetOff) return;
    setNotice(null);
    const found = validateAuth(mode, values);
    if (Object.keys(found).length) return reject(found);

    busy.current = true;
    setLoading(true);
    const email = values.email.trim();
    const { password } = values;
    let leaving = false;
    try {
      if (mode === "forgot") {
        await api.forgotPassword(email);
        setNotice({ tone: "info", text: `If ${email} has an account, a reset link is on its way. It works for 30 minutes.` });
      } else if (mode === "reset") {
        const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
        if (!token) setNotice({ tone: "error", text: "This reset link is incomplete. Open the link from your email again, or request a new one." });
        else {
          await api.resetPassword({ token, password });
          show("login", { tone: "info", text: "Your password is saved. Log in with it to continue." });
        }
      } else {
        const result = mode === "signup"
          ? await api.signup({ email, password, brand_name: values.brand_name.trim(), name: values.name.trim() || undefined })
          : await api.login({ email, password });
        leaving = proceed(result); // stay busy until the next page replaces this one
      }
    } catch (error) {
      const { field, message } = explainError(error);
      if (field) reject({ [field]: message });
      else setNotice({ tone: "error", text: message });
    } finally {
      if (!leaving) {
        busy.current = false;
        setLoading(false);
      }
    }
  }

  const entry = mode === "login" || mode === "signup";
  const choosing = mode !== "login"; // the password is being chosen, not remembered
  const shows = (name: AuthField) => fields.includes(name);
  const fold = (open: boolean) => ({ className: styles.fold, "data-open": open, inert: !open });

  return (
    <main className={styles.page}>
      <ResponsiveAuthPicture pictures={pictures} />
      <div className={styles.panel}>
        <Link href="/welcome" className={styles.wordmark} aria-label="Drapecam home">Drapecam<span aria-hidden>.</span></Link>
        <div className={styles.body}>
          <div key={entry ? "entry" : mode} className={styles.swap}>
            {entry ? <>
              <h1 className={`${styles.title} ${styles.entryTitle} font-display`}>
                <span>{config.text.heading}</span>{config.text.highlight && <> <span>{config.text.highlight}</span></>}
              </h1>
              {config.text.description && <p className={`${styles.lead} ${styles.entryLead}`}>{config.text.description}</p>}
            </> : <>
              <h1 className={styles.title}>{COPY[mode].page}</h1>
              <p className={styles.lead}>{mode === "forgot" ? "Enter your email address and we will send you a link to choose a new one." : "You will use it the next time you log in."}</p>
            </>}
          </div>

          {second && (
            <section aria-label="Two-factor authentication" className={styles.form}>
              {"codes" in second ? <RecoveryCodes codes={second.codes} look={LOOK} done={() => enter(second.token)} />
                : second.purpose === "verify" ? (
                  <CodeForm look={LOOK} label="Log in" submit={async (code) => { proceed(await api.verifyLogin(second.challenge, code)); }}>
                    <p className={styles.hint}>Enter the code that your authenticator app shows for Drapecam.</p>
                  </CodeForm>
                ) : <>
                  <p className={styles.notice} data-tone="info">Your account needs two-factor authentication. Set it up once to continue.</p>
                  <Enrol look={LOOK} begin={() => api.enrollLogin(second.challenge)} confirm={async (code) => { proceed(await api.confirmEnrolledLogin(second.challenge, code)); }} />
                </>}
              {!("codes" in second) && <p><button type="button" className={styles.link} onClick={restart}>Start again</button></p>}
            </section>
          )}

          <form ref={form} hidden={!!second} onSubmit={onSubmit} noValidate aria-label={COPY[mode].page} aria-busy={loading || finishing} className={styles.form}>
            <div aria-live="polite">
              {resetOff && <p className={styles.notice} data-tone="info">Password reset by email is not available yet. Please contact the Drapecam team to get back in.</p>}
              {notice && <p key={notice.text} className={styles.notice} data-tone={notice.tone} role={notice.tone === "error" ? "alert" : undefined}>{notice.text}</p>}
            </div>
            <div {...fold(mode === "signup")}><div><div className={styles.pair}>
              <Field {...bind("brand_name")} label="Brand name" autoComplete="organization" required maxLength={200} />
              <Field {...bind("name")} label="Your name" aside="Optional" autoComplete="name" maxLength={200} />
            </div></div></div>
            <div {...fold(shows("email") && !resetOff)}><div>
              <Field {...bind("email")} label="Email address" type="email" inputMode="email" autoComplete="email" autoCapitalize="none" spellCheck={false} required />
            </div></div>
            <div {...fold(shows("password"))}><div>
              <Field {...bind("password")} label={mode === "reset" ? "New password" : "Password"} type={visible ? "text" : "password"} data-toggle
                autoComplete={choosing ? "new-password" : "current-password"} required maxLength={200} hint={choosing ? "At least 8 characters" : undefined}>
                <button type="button" className={styles.toggle} onClick={() => setVisible((value) => !value)} aria-label={visible ? "Hide password" : "Show password"}>
                  {visible ? <EyeOff size={19} strokeWidth={1.5} aria-hidden /> : <Eye size={19} strokeWidth={1.5} aria-hidden />}
                </button>
              </Field>
            </div></div>
            {!resetOff && (
              <button type="submit" className={styles.primary} disabled={loading || finishing}>
                {(loading || finishing) && <Spinner />}
                {finishing ? "Finishing Google sign-in…" : loading ? COPY[mode].busy : COPY[mode].submit}
              </button>
            )}
            {config.google && (
              <div {...fold(entry)}><div>
                <p className={styles.divider}>or</p>
                {/* A full page load on purpose: the API answers with a redirect to Google. */}
                <a href={`${API_URL}/v1/auth/google/start${query.next ? `?${new URLSearchParams({ next: query.next })}` : ""}`} className={styles.google}><GoogleMark />Continue with Google</a>
              </div></div>
            )}
          </form>

          <p className={styles.switch} hidden={!!second}>
            {mode === "login" && <>New to Drapecam? <a {...switchTo("signup")} className={styles.link}>Create an account</a></>}
            {mode === "signup" && <>Already have an account? <a {...switchTo("login")} className={styles.link}>Log in</a></>}
            {mode === "reset" && <>Link expired? <a {...switchTo("forgot")} className={styles.link}>Request a new one</a></>}
            {mode === "forgot" && <a {...switchTo("login")} className={styles.link}>Back to log in</a>}
          </p>
          {mode === "login" && !second && (
            <p className={styles.forgot}><a {...switchTo("forgot")} className={styles.link}>Forgot password?</a></p>
          )}
        </div>
      </div>
    </main>
  );
}
