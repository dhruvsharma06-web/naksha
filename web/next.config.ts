import type { NextConfig } from "next";

export interface SecurityEnv {
  /** true only when NODE_ENV === "development" */
  isDev: boolean;
  /** raw NEXT_PUBLIC_API_URL (may be undefined, "", whitespace, a path or a URL) */
  apiUrl: string | undefined;
}

/** S3 presigned upload hosts (virtual-hosted and path-style). */
export const UPLOAD_ORIGIN = "https://*.amazonaws.com";

/**
 * Origin of the live API for connect-src.
 * Unset, empty or a "/path" value gives null (sample mode or same origin).
 * Throws for anything that is not an absolute http(s) URL.
 */
export function apiOrigin(apiUrl: string | undefined): string | null {
  const v = (apiUrl ?? "").trim();
  if (v === "" || v.startsWith("/")) return null;
  const bad = () =>
    new Error(
      `NEXT_PUBLIC_API_URL must be an absolute http(s) URL or a path starting with '/', got: ${JSON.stringify(apiUrl)}`,
    );
  let url: URL;
  try {
    url = new URL(v);
  } catch {
    throw bad();
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") throw bad();
  return url.origin;
}

/** The Content-Security-Policy value, one line. See SECURITY.md. */
export function buildCsp(env: SecurityEnv): string {
  const api = apiOrigin(env.apiUrl);
  const connect = ["'self'", ...(api ? [api] : []), UPLOAD_ORIGIN, ...(env.isDev ? ["ws:", "wss:"] : [])];
  const directives: string[] = [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${env.isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self' data:",
    `connect-src ${connect.join(" ")}`,
    "worker-src 'self' blob:",
    "object-src blob:",
    "frame-src 'self' blob:",
    "media-src 'self' blob:",
    "manifest-src 'self'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];
  return directives.join("; ");
}

/** Headers for every route. */
export function securityHeaders(env: SecurityEnv): { key: string; value: string }[] {
  const list = [
    { key: "Content-Security-Policy", value: buildCsp(env) },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "X-Frame-Options", value: "DENY" },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
    },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  ];
  if (!env.isDev) {
    list.push({ key: "Strict-Transport-Security", value: "max-age=31536000" });
  }
  return list;
}

const nextConfig: NextConfig = {
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders({
          isDev: process.env.NODE_ENV === "development",
          apiUrl: process.env.NEXT_PUBLIC_API_URL,
        }),
      },
    ];
  },
};

export default nextConfig;
