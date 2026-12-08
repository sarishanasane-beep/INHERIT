const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export class ApiClientError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {}
): Promise<T> {
  const { token, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  if (!(rest.body instanceof FormData) && !reqHeaders.has("Content-Type")) {
    reqHeaders.set("Content-Type", "application/json");
  }
  if (token) {
    reqHeaders.set("Authorization", `Bearer ${token}`);
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: reqHeaders,
  });

  if (!resp.ok) {
    if (resp.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(new Event("inherit:unauthorized"));
    }
    let code = "http_error";
    let message = `Request failed (${resp.status})`;
    try {
      const payload = await resp.json();
      if (payload?.error) {
        code = payload.error.code || code;
        message = payload.error.message || message;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiClientError(resp.status, code, message);
  }

  return (await resp.json()) as T;
}
