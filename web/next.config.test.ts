import { describe, expect, test } from "vitest";
import nextConfig, { apiOrigin, buildCsp, securityHeaders } from "./next.config";

const PROD_CSP =
  "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' data:; connect-src 'self' https://*.amazonaws.com; worker-src 'self' blob:; object-src blob:; frame-src 'self' blob:; media-src 'self' blob:; manifest-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'";

const ENVS = [
  { isDev: false, apiUrl: undefined },
  { isDev: true, apiUrl: undefined },
  { isDev: false, apiUrl: "https://api.example.test/v1" },
];

describe("apiOrigin", () => {
  test("test_apiOrigin_sample_mode_values", () => {
    for (const v of [undefined, "", "   ", "/api"]) expect(apiOrigin(v)).toBeNull();
  });
  test("test_apiOrigin_absolute_urls", () => {
    expect(apiOrigin("https://api.example.test/v1/")).toBe("https://api.example.test");
    expect(apiOrigin("http://localhost:8000")).toBe("http://localhost:8000");
  });
  test("test_apiOrigin_rejects_bad_values", () => {
    for (const v of ["not a url", "ftp://files.example.test", "javascript:alert(1)"]) {
      expect(() => apiOrigin(v)).toThrow(
        "NEXT_PUBLIC_API_URL must be an absolute http(s) URL",
      );
    }
  });
});

describe("buildCsp", () => {
  test("test_buildCsp_production_exact", () => {
    const csp = buildCsp({ isDev: false, apiUrl: undefined });
    expect(csp).toBe(PROD_CSP);
    expect(csp).not.toContain("unsafe-eval");
    expect(csp).not.toContain("ws:");
  });
  test("test_buildCsp_dev", () => {
    const csp = buildCsp({ isDev: true, apiUrl: undefined });
    expect(csp).toContain("script-src 'self' 'unsafe-inline' 'unsafe-eval';");
    expect(csp).toContain("connect-src 'self' https://*.amazonaws.com ws: wss:");
  });
  test("test_buildCsp_with_api", () => {
    expect(buildCsp({ isDev: false, apiUrl: "https://api.example.test/v1" })).toContain(
      "connect-src 'self' https://api.example.test https://*.amazonaws.com;",
    );
  });
  test("test_buildCsp_single_line", () => {
    for (const env of ENVS) {
      const csp = buildCsp(env);
      expect(csp).not.toContain("\n");
      expect(csp).not.toContain(";;");
      expect(csp.endsWith(";")).toBe(false);
    }
  });
});

describe("securityHeaders", () => {
  test("test_securityHeaders_production", () => {
    expect(securityHeaders({ isDev: false, apiUrl: undefined })).toEqual([
      { key: "Content-Security-Policy", value: PROD_CSP },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "X-Frame-Options", value: "DENY" },
      {
        key: "Permissions-Policy",
        value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
      },
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      { key: "Strict-Transport-Security", value: "max-age=31536000" },
    ]);
  });
  test("test_securityHeaders_dev", () => {
    const h = securityHeaders({ isDev: true, apiUrl: undefined });
    expect(h).toHaveLength(6);
    expect(h.map((x) => x.key)).not.toContain("Strict-Transport-Security");
  });
});

describe("nextConfig", () => {
  test("test_nextConfig_keeps_existing_keys", () => {
    expect(nextConfig.cacheComponents).toBe(true);
    expect(nextConfig.partialPrefetching).toBe(true);
    expect(nextConfig.poweredByHeader).toBe(false);
    expect(nextConfig.turbopack?.rules?.["*.css"]).toEqual({
      loaders: ["@tailwindcss/turbopack"],
      as: "*.css",
    });
  });
  test("test_nextConfig_headers_route", async () => {
    const routes = await nextConfig.headers!();
    expect(routes).toHaveLength(1);
    expect(routes[0].source).toBe("/:path*");
    expect(routes[0].headers).toEqual(
      securityHeaders({ isDev: false, apiUrl: process.env.NEXT_PUBLIC_API_URL }),
    );
  });
});
