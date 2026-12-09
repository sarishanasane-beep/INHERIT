/**
 * OIDC Authorization Code + PKCE (RFC 7636) client helpers for INHERIT SPA.
 *
 * Uses only public non-secret Vite configuration (`VITE_AUTH_MODE`,
 * `VITE_OIDC_AUTHORITY`, `VITE_OIDC_CLIENT_ID`, `VITE_OIDC_REDIRECT_URI`).
 * Never stores client secrets or private keys in browser bundles.
 */

export type FrontendAuthMode = "dev_jwt" | "oidc_pkce";

export interface OidcConfig {
  authority: string;
  clientId: string;
  redirectUri: string;
  scopes: string;
  audience?: string;
}

export interface OidcDiscoveryMetadata {
  authorization_endpoint: string;
  token_endpoint: string;
  end_session_endpoint?: string;
}

export interface OidcTokenResponse {
  access_token?: string;
  id_token?: string;
  token_type?: string;
  expires_in?: number;
}

const OIDC_STATE_KEY = "inherit_oidc_state";
const OIDC_VERIFIER_KEY = "inherit_oidc_code_verifier";

export function getAuthMode(): FrontendAuthMode {
  const mode = (import.meta.env.VITE_AUTH_MODE || "dev_jwt").trim();
  return mode === "oidc_pkce" ? "oidc_pkce" : "dev_jwt";
}

export function getOidcConfig(): OidcConfig | null {
  const authority = (import.meta.env.VITE_OIDC_AUTHORITY || "").trim().replace(/\/+$/, "");
  const clientId = (import.meta.env.VITE_OIDC_CLIENT_ID || "").trim();
  const redirectUri = (
    import.meta.env.VITE_OIDC_REDIRECT_URI ||
    (typeof window !== "undefined" ? `${window.location.origin}/auth/callback` : "")
  ).trim();
  const scopes = (import.meta.env.VITE_OIDC_SCOPES || "openid profile email").trim();
  const audience = (import.meta.env.VITE_OIDC_AUDIENCE || "").trim() || undefined;

  if (!authority || !clientId || !redirectUri) {
    return null;
  }
  return { authority, clientId, redirectUri, scopes, audience };
}

function toBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function generateRandomBase64Url(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return toBase64Url(bytes);
}

export async function computeCodeChallengeS256(codeVerifier: string): Promise<string> {
  const encoded = new TextEncoder().encode(codeVerifier);
  const digest = await crypto.subtle.digest("SHA-256", encoded);
  return toBase64Url(new Uint8Array(digest));
}

export async function discoverOidcMetadata(authority: string): Promise<OidcDiscoveryMetadata> {
  const url = `${authority.replace(/\/+$/, "")}/.well-known/openid-configuration`;
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`OIDC discovery failed (${resp.status}).`);
  }
  const data = (await resp.json()) as Partial<OidcDiscoveryMetadata>;
  if (!data.authorization_endpoint || !data.token_endpoint) {
    throw new Error("OIDC discovery document missing authorization or token endpoint.");
  }
  return {
    authorization_endpoint: data.authorization_endpoint,
    token_endpoint: data.token_endpoint,
    end_session_endpoint: data.end_session_endpoint,
  };
}

export async function buildOidcAuthorizationUrl(config: OidcConfig): Promise<string> {
  const metadata = await discoverOidcMetadata(config.authority);
  const state = generateRandomBase64Url(24);
  const codeVerifier = generateRandomBase64Url(48);
  const codeChallenge = await computeCodeChallengeS256(codeVerifier);

  sessionStorage.setItem(OIDC_STATE_KEY, state);
  sessionStorage.setItem(OIDC_VERIFIER_KEY, codeVerifier);

  const url = new URL(metadata.authorization_endpoint);
  url.searchParams.set("response_type", "code");
  url.searchParams.set("client_id", config.clientId);
  url.searchParams.set("redirect_uri", config.redirectUri);
  url.searchParams.set("scope", config.scopes);
  url.searchParams.set("state", state);
  url.searchParams.set("code_challenge", codeChallenge);
  url.searchParams.set("code_challenge_method", "S256");
  if (config.audience) {
    url.searchParams.set("audience", config.audience);
  }
  return url.toString();
}

export async function exchangeOidcCallbackCode(
  config: OidcConfig,
  searchParams: URLSearchParams
): Promise<string> {
  const errorParam = searchParams.get("error");
  if (errorParam) {
    const desc = searchParams.get("error_description") || errorParam;
    throw new Error(`SSO sign-in failed: ${desc}`);
  }

  const code = searchParams.get("code");
  const returnedState = searchParams.get("state");
  const expectedState = sessionStorage.getItem(OIDC_STATE_KEY);
  const codeVerifier = sessionStorage.getItem(OIDC_VERIFIER_KEY);

  sessionStorage.removeItem(OIDC_STATE_KEY);
  sessionStorage.removeItem(OIDC_VERIFIER_KEY);

  if (!code || !returnedState || !expectedState || returnedState !== expectedState) {
    throw new Error("Invalid OIDC state parameter; restart sign-in.");
  }
  if (!codeVerifier) {
    throw new Error("Missing PKCE code verifier; restart sign-in.");
  }

  const metadata = await discoverOidcMetadata(config.authority);
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: config.clientId,
    redirect_uri: config.redirectUri,
    code,
    code_verifier: codeVerifier,
  });

  const resp = await fetch(metadata.token_endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: body.toString(),
  });
  if (!resp.ok) {
    throw new Error(`OIDC token exchange failed (${resp.status}).`);
  }

  const tokenData = (await resp.json()) as OidcTokenResponse;
  const bearer = tokenData.access_token || tokenData.id_token;
  if (!bearer) {
    throw new Error("OIDC token endpoint did not return a bearer token.");
  }
  return bearer;
}
