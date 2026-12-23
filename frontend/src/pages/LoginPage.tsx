import { useState, type FormEvent } from "react";
import { z } from "zod";
import { ShieldCheck } from "lucide-react";
import { ThemeToggle } from "../components/ThemeToggle";
import { useAuth } from "../features/auth/AuthContext";

const loginSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  displayName: z.string().min(1, "Enter your display name."),
});

export function LoginPage() {
  const { authMode, oidcConfigured, devLogin, startOidcLogin } = useAuth();
  const [email, setEmail] = useState("lead@inherit.local");
  const [displayName, setDisplayName] = useState("Project Lead");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleOidcStart() {
    setError(null);
    setSubmitting(true);
    try {
      await startOidcLogin();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to initiate SSO.");
      setSubmitting(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const parsed = loginSchema.safeParse({ email, displayName });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "Invalid login input.");
      return;
    }
    setSubmitting(true);
    try {
      await devLogin(parsed.data.email, parsed.data.displayName);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="inherit-auth-backdrop relative flex min-h-screen items-center justify-center px-4 py-10">
      <div className="absolute right-5 top-5">
        <ThemeToggle />
      </div>
      <div className="w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-slate-900">
              INHERIT
            </h1>
            <p className="text-xs text-slate-500">
              Project Knowledge Continuity &amp; Handover
            </p>
          </div>
        </div>

        {authMode === "oidc_pkce" ? (
          <div className="space-y-4">
            <p className="text-sm leading-relaxed text-slate-600">
              Sign in with your organization&apos;s managed OIDC identity provider
              using Authorization Code + PKCE.
            </p>
            {!oidcConfigured && (
              <div
                role="alert"
                className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
              >
                Managed SSO is active (`oidc_pkce`), but OIDC client settings
                (`VITE_OIDC_AUTHORITY`, `VITE_OIDC_CLIENT_ID`) are not configured.
              </div>
            )}
            {error && (
              <div
                role="alert"
                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
              >
                {error}
              </div>
            )}
            <button
              type="button"
              disabled={submitting || !oidcConfigured}
              onClick={handleOidcStart}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? "Redirecting to SSO..." : "Sign in with Organization SSO"}
            </button>
          </div>
        ) : (
          <>
            <p className="mb-5 text-sm leading-relaxed text-slate-600">
              Sign in with a local development identity to manage organizations,
              evidence-backed project knowledge, and versioned team handovers.
            </p>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label
                  htmlFor="email"
                  className="mb-1 block text-xs font-medium text-slate-700"
                >
                  Work Email
                </label>
                <input
                  id="email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                  required
                />
              </div>

              <div>
                <label
                  htmlFor="displayName"
                  className="mb-1 block text-xs font-medium text-slate-700"
                >
                  Display Name
                </label>
                <input
                  id="displayName"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
                  required
                />
              </div>

              {error && (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
                >
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:opacity-50"
              >
                {submitting ? "Signing in..." : "Sign in (Dev Auth)"}
              </button>
            </form>
          </>
        )}
      </div>
    </main>
  );
}
