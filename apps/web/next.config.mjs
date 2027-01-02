import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

// Same-origin API: the browser calls /api/..., and the Next.js server forwards it to the FastAPI container.
// Only port 3000 needs to be reachable, so the app works through tunnels, port forwarding and on other devices.
// With output "standalone" rewrites are resolved at BUILD time: pass API_INTERNAL_URL as a build arg.
// Host-run Next.js talks to the API through Docker's published port. The web image
// overrides this with http://api:8000 at build time (see Dockerfile/Compose).
const API_INTERNAL_URL = process.env.API_INTERNAL_URL || "http://localhost:8000";
const WEB_ROOT = dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Keep development and production builds from overwriting each other's server chunks.
  distDir: process.env.NODE_ENV === "development" ? ".next-dev" : ".next",
  // tsconfig.json also lists .next-dev/** for `next dev`; those types go stale when a route is deleted while no dev
  // server runs, so builds and `npm run typecheck` read only their own freshly generated .next/types.
  typescript: { tsconfigPath: process.env.NODE_ENV === "development" ? "tsconfig.json" : "tsconfig.typecheck.json" },
  output: "standalone",
  reactStrictMode: true,
  turbopack: { root: WEB_ROOT },
  images: { unoptimized: true }, // images are served by the API at /api/v1/files/{token}
  experimental: {
    // Proxied requests (live updates over SSE, large uploads) may stay open longer than the 30 s default
    proxyTimeout: 10 * 60 * 1000,
    // Proxied request bodies are cut at 10 MB by default, which stalls uploads. Keep this above the API's
    // MAX_UPLOAD_BYTES (20 MB) so the API, not the proxy, enforces the real limit with a clean 413.
    proxyClientMaxBodySize: "25mb",
  },
  poweredByHeader: false,
  async headers() {
    const headers = [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "Permissions-Policy", value: "camera=(self), microphone=(), geolocation=(), payment=()" },
      // Not a full CSP: Next.js inlines scripts, which needs nonces and dynamic rendering of every page
      { key: "Content-Security-Policy", value: "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self' https://accounts.google.com" },
      ...(process.env.NODE_ENV === "production" ? [{ key: "Strict-Transport-Security", value: "max-age=31536000" }] : []),
    ];
    const noFraming = [{ key: "X-Frame-Options", value: "DENY" }, { key: "Cache-Control", value: "no-store" }];
    return [{ source: "/:path*", headers }, { source: "/admin/:path*", headers: noFraming }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_INTERNAL_URL}/:path*` }];
  },
};
export default nextConfig;
