import React from "react";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import {
  assertSafeOidcUrl,
  buildOidcAuthorizationUrl,
  buildSafeOidcLogoutUrl,
  computeCodeChallengeS256,
  exchangeOidcCallbackCode,
  type OidcConfig,
} from "./oidc";

function makeFakeJwt(claims: Record<string, unknown>): string {
  const header = btoa(JSON.stringify({ alg: "RS256", typ: "JWT" }))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
  const payload = btoa(JSON.stringify(claims))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
  return `${header}.${payload}.fakesig`;
}

describe("Frontend OIDC PKCE security", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("renders Organization SSO login without dev form when VITE_AUTH_MODE=oidc_pkce", () => {
    vi.stubEnv("VITE_AUTH_MODE", "oidc_pkce");
    vi.stubEnv("VITE_OIDC_AUTHORITY", "https://idp.example.com");
    vi.stubEnv("VITE_OIDC_CLIENT_ID", "inherit-spa-staging");

    render(React.createElement(App));
    expect(
      screen.getByRole("button", { name: /sign in with organization sso/i })
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/work email/i)).not.toBeInTheDocument();
  });

  it("generates S256 PKCE + state + nonce and blocks mismatched state, invalid nonce, replay, expiry, and unsafe URLs", async () => {
    const challenge = await computeCodeChallengeS256(
      "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    );
    expect(challenge).toBe("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");

    const cfg: OidcConfig = {
      authority: "https://idp.example.com",
      clientId: "inherit-spa-staging",
      redirectUri: "https://staging.inherit.example/auth/callback",
      scopes: "openid profile email",
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/.well-known/openid-configuration")) {
        return new Response(
          JSON.stringify({
            authorization_endpoint: "https://idp.example.com/authorize",
            token_endpoint: "https://idp.example.com/oauth/token",
            end_session_endpoint: "https://idp.example.com/v2/logout",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(
        JSON.stringify({
          access_token: "at-valid-123",
          id_token: makeFakeJwt({ nonce: sessionStorageNonceSnapshot }),
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    let sessionStorageNonceSnapshot = "";
    const authUrl = await buildOidcAuthorizationUrl(cfg, 1_000_000);
    const parsed = new URL(authUrl);
    const state = parsed.searchParams.get("state") || "";
    const nonce = parsed.searchParams.get("nonce") || "";
    expect(state.length).toBeGreaterThanOrEqual(16);
    expect(nonce.length).toBeGreaterThanOrEqual(16);
    expect(parsed.searchParams.get("code_challenge_method")).toBe("S256");

    // 1. Mismatched state fails and consumes pending PKCE transaction (defeating replay)
    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "code-1", state: "wrong-state" }),
        1_005_000
      )
    ).rejects.toThrow(/invalid oidc state/i);
    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "code-1", state }),
        1_006_000
      )
    ).rejects.toThrow(/invalid oidc state/i);

    // 2. Expired authorization attempt rejected
    const expiredAuthUrl = await buildOidcAuthorizationUrl(cfg, 1_000_000);
    const expiredState = new URL(expiredAuthUrl).searchParams.get("state") || "";
    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "code-2", state: expiredState }),
        1_700_000
      )
    ).rejects.toThrow(/expired oidc/i);

    // 3. Mismatched ID token nonce rejected
    const nonceAuthUrl = await buildOidcAuthorizationUrl(cfg, 2_000_000);
    const nonceState = new URL(nonceAuthUrl).searchParams.get("state") || "";
    sessionStorageNonceSnapshot = "wrong-nonce";
    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "code-3", state: nonceState }),
        2_005_000
      )
    ).rejects.toThrow(/nonce mismatch/i);

    // 4. Valid state + matching nonce succeeds once, and immediate replay fails
    const okAuthUrl = await buildOidcAuthorizationUrl(cfg, 3_000_000);
    const okParams = new URL(okAuthUrl).searchParams;
    const okState = okParams.get("state") || "";
    sessionStorageNonceSnapshot = okParams.get("nonce") || "";
    const token = await exchangeOidcCallbackCode(
      cfg,
      new URLSearchParams({ code: "code-4", state: okState }),
      3_005_000
    );
    expect(token).toBe("at-valid-123");
    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "code-4", state: okState }),
        3_006_000
      )
    ).rejects.toThrow(/invalid oidc state/i);

    // 5. Unsafe HTTP/javascript redirect URLs and cross-origin logout redirects rejected
    expect(() => assertSafeOidcUrl("javascript:alert(1)")).toThrow(/https/i);
    expect(() => assertSafeOidcUrl("http://evil.example/cb")).toThrow(/https/i);
    expect(() =>
      buildSafeOidcLogoutUrl(
        "https://idp.example.com/logout",
        "https://evil.example/",
        "https://staging.inherit.example"
      )
    ).toThrow(/cross-origin/i);
  });
});
