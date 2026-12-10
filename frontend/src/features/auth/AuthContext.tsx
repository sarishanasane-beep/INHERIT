import React, { createContext, useContext, useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";
import type { User } from "../../types/api";
import {
  buildOidcAuthorizationUrl,
  exchangeOidcCallbackCode,
  getAuthMode,
  getOidcConfig,
  type FrontendAuthMode,
} from "./oidc";

interface AuthState {
  authMode: FrontendAuthMode;
  oidcConfigured: boolean;
  token: string | null;
  user: User | null;
  devLogin: (email: string, displayName: string) => Promise<void>;
  startOidcLogin: () => Promise<void>;
  completeOidcCallback: (searchParams: URLSearchParams) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

const STORAGE_TOKEN_KEY = "inherit_auth_token";
const STORAGE_USER_KEY = "inherit_auth_user";
const LEGACY_TOKEN_KEY = "inherit_dev_token";
const LEGACY_USER_KEY = "inherit_dev_user";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const authMode = getAuthMode();
  const oidcConfig = getOidcConfig();
  const oidcConfigured = oidcConfig !== null;

  const [token, setToken] = useState<string | null>(
    () =>
      sessionStorage.getItem(STORAGE_TOKEN_KEY) ||
      sessionStorage.getItem(LEGACY_TOKEN_KEY)
  );
  const [user, setUser] = useState<User | null>(() => {
    const raw =
      sessionStorage.getItem(STORAGE_USER_KEY) ||
      sessionStorage.getItem(LEGACY_USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  });

  function persistSession(nextToken: string, nextUser: User) {
    sessionStorage.setItem(STORAGE_TOKEN_KEY, nextToken);
    sessionStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
    sessionStorage.setItem(LEGACY_TOKEN_KEY, nextToken);
    sessionStorage.setItem(LEGACY_USER_KEY, JSON.stringify(nextUser));
    setToken(nextToken);
    setUser(nextUser);
  }

  function logout() {
    sessionStorage.removeItem(STORAGE_TOKEN_KEY);
    sessionStorage.removeItem(STORAGE_USER_KEY);
    sessionStorage.removeItem(LEGACY_TOKEN_KEY);
    sessionStorage.removeItem(LEGACY_USER_KEY);
    for (let i = sessionStorage.length - 1; i >= 0; i -= 1) {
      const k = sessionStorage.key(i);
      if (k && k.startsWith("inherit_assistant_convo_")) {
        sessionStorage.removeItem(k);
      }
    }
    setToken(null);
    setUser(null);
  }

  useEffect(() => {
    const onUnauth = () => logout();
    window.addEventListener("inherit:unauthorized", onUnauth);
    return () => window.removeEventListener("inherit:unauthorized", onUnauth);
  }, []);

  async function devLogin(email: string, displayName: string) {
    if (authMode === "oidc_pkce") {
      throw new Error("Local development login is disabled in OIDC SSO mode.");
    }
    const res = await apiRequest<{
      access_token: string;
      user_id: string;
      email: string;
      display_name: string;
    }>("/auth/dev-login", {
      method: "POST",
      body: JSON.stringify({ email, display_name: displayName }),
    });
    const nextUser: User = {
      id: res.user_id,
      email: res.email,
      display_name: res.display_name,
    };
    persistSession(res.access_token, nextUser);
  }

  async function startOidcLogin() {
    if (!oidcConfig) {
      throw new Error(
        "OIDC SSO is not configured (VITE_OIDC_AUTHORITY and VITE_OIDC_CLIENT_ID required)."
      );
    }
    const authorizeUrl = await buildOidcAuthorizationUrl(oidcConfig);
    window.location.assign(authorizeUrl);
  }

  async function completeOidcCallback(searchParams: URLSearchParams) {
    if (!oidcConfig) {
      throw new Error("OIDC SSO configuration is missing.");
    }
    const accessToken = await exchangeOidcCallbackCode(oidcConfig, searchParams);
    const me = await apiRequest<User>("/auth/me", { token: accessToken });
    persistSession(accessToken, me);
  }

  return (
    <AuthContext.Provider
      value={{
        authMode,
        oidcConfigured,
        token,
        user,
        devLogin,
        startOidcLogin,
        completeOidcCallback,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
