import React, { createContext, useContext, useEffect, useState } from "react";
import { apiRequest } from "../../lib/api";
import type { User } from "../../types/api";

interface AuthState {
  token: string | null;
  user: User | null;
  devLogin: (email: string, displayName: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

const STORAGE_TOKEN_KEY = "inherit_dev_token";
const STORAGE_USER_KEY = "inherit_dev_user";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    sessionStorage.getItem(STORAGE_TOKEN_KEY)
  );
  const [user, setUser] = useState<User | null>(() => {
    const raw = sessionStorage.getItem(STORAGE_USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  });

  function logout() {
    sessionStorage.removeItem(STORAGE_TOKEN_KEY);
    sessionStorage.removeItem(STORAGE_USER_KEY);
    setToken(null);
    setUser(null);
  }

  useEffect(() => {
    const onUnauth = () => logout();
    window.addEventListener("inherit:unauthorized", onUnauth);
    return () => window.removeEventListener("inherit:unauthorized", onUnauth);
  }, []);

  async function devLogin(email: string, displayName: string) {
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
    sessionStorage.setItem(STORAGE_TOKEN_KEY, res.access_token);
    sessionStorage.setItem(STORAGE_USER_KEY, JSON.stringify(nextUser));
    setToken(res.access_token);
    setUser(nextUser);
  }

  return (
    <AuthContext.Provider value={{ token, user, devLogin, logout }}>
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
