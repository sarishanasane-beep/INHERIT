import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../features/auth/AuthContext";

export function OidcCallbackPage() {
  const { completeOidcCallback } = useAuth();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    completeOidcCallback(searchParams)
      .then(() => {
        if (active) {
          navigate("/", { replace: true });
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "OIDC sign-in callback failed.");
        }
      });
    return () => {
      active = false;
    };
  }, [completeOidcCallback, navigate, searchParams]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-lg font-semibold text-slate-900">
          Completing Organization SSO Sign-In
        </h1>
        {error ? (
          <div className="mt-4 space-y-4">
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
            >
              {error}
            </div>
            <button
              type="button"
              onClick={() => navigate("/", { replace: true })}
              className="w-full rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
            >
              Return to Sign-In
            </button>
          </div>
        ) : (
          <p className="mt-2 text-sm text-slate-600">
            Exchanging PKCE authorization code and verifying workspace session...
          </p>
        )}
      </div>
    </main>
  );
}
