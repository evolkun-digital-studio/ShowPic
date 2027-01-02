import { AuthForm } from "@/components/AuthForm";
import { loadAuthPage } from "@/lib/auth-page";

export type AuthSearchParams = Promise<Record<string, string | string[] | undefined>>;

/** Shared by /login, /signup, /forgot-password and /reset-password. Rendered per request: the admin can change the photo. */
export async function AuthRoute({ searchParams }: { searchParams: AuthSearchParams }) {
  const [config, params] = await Promise.all([loadAuthPage(), searchParams]);
  const one = (name: string) => (typeof params[name] === "string" ? params[name] : undefined);
  return <AuthForm config={config} query={{ next: one("next"), expired: one("expired") === "1", google: one("google") === "1", error: one("error") }} />;
}
