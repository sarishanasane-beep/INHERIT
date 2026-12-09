import React from "react";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import {
  computeCodeChallengeS256,
  exchangeOidcCallbackCode,
  type OidcConfig,
} from "./oidc";

describe("Frontend OIDC PKCE scaffold", () => {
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

  it("computes valid RFC 7636 S256 challenge and rejects mismatched OIDC callback state", async () => {
    const challenge = await computeCodeChallengeS256("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk");
    expect(challenge).toBe("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");

    const cfg: OidcConfig = {
      authority: "https://idp.example.com",
      clientId: "inherit-spa-staging",
      redirectUri: "https://staging.inherit.example/auth/callback",
      scopes: "openid profile email",
    };

    sessionStorage.setItem("inherit_oidc_state", "expected-state");
    sessionStorage.setItem("inherit_oidc_code_verifier", "verifier-123");

    await expect(
      exchangeOidcCallbackCode(
        cfg,
        new URLSearchParams({ code: "auth-code", state: "wrong-state" })
      )
    ).rejects.toThrow(/invalid oidc state/i);
  });
});
