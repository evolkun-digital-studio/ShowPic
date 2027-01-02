const SESSION = "/internal/admin/session";

/** The admin panel has its own login, which outlives a change of customer account in the same browser. Whoever logs in
 * as somebody else must not find the previous administrator's panel open, so that session ends here. An administrator
 * who logs in to the customer side with their own account keeps it. */
export async function endOtherAdmin(whoAmI: () => Promise<{ user_id: string }>, request: typeof fetch = fetch): Promise<void> {
  try {
    const answer = await request(SESSION, { cache: "no-store" });
    if (answer.status === 401) return; // no administrator is logged in here
    const admin = answer.ok ? ((await answer.json()) as { user_id?: string }) : null;
    const me = await whoAmI().catch(() => null);
    if (admin?.user_id && admin.user_id === me?.user_id) return;
    await request(SESSION, { method: "DELETE" }); // also when it is unclear whose it is
  } catch { /* offline: the customer login itself must still work */ }
}
