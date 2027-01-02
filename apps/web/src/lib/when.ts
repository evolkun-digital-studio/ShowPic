// The server stores UTC; people read their own time.
export const when = (value: string | null | undefined, empty = "never"): string =>
  value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : empty;

/** "2026-05-01T10:30" from <input type="datetime-local"> is local time; the server wants an instant. */
export const instant = (local: string): string | null => (local ? new Date(local).toISOString() : null);

/** "Chrome on Windows" is enough to recognise a device; the full string is not. */
export function deviceName(agent: string | null | undefined): string {
  if (!agent) return "Unknown device";
  const pick = (options: [RegExp, string][]) => options.find(([pattern]) => pattern.test(agent))?.[1];
  const browser = pick([[/Edg\//, "Edge"], [/OPR\//, "Opera"], [/Firefox\//, "Firefox"], [/Chrome\/|CriOS/, "Chrome"], [/Safari\//, "Safari"]]);
  const system = pick([[/iPhone|iPad/, "iOS"], [/Android/, "Android"], [/Windows/, "Windows"], [/Mac OS X/, "macOS"], [/Linux/, "Linux"]]);
  return browser && system ? `${browser} on ${system}` : browser ?? system ?? "Unknown device";
}
