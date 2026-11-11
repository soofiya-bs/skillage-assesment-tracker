// Talks to the Python API. The session lives in an HttpOnly cookie; every change (non-GET)
// sends the X-CSRF-Token header copied from the readable sk_csrf cookie.

export function cookie(name: string): string {
  const hit = document.cookie.split("; ").find((c) => c.startsWith(name + "="));
  return decodeURIComponent((hit || "").split("=").slice(1).join("="));
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Opts = { method?: "GET" | "POST" | "PUT" | "DELETE"; body?: unknown; quiet401?: boolean };

// The auth layer subscribes to this so an expired session sends the person back to sign-in.
let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const method = opts.method || "GET";
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (method !== "GET") headers["X-CSRF-Token"] = cookie("sk_csrf"); // proves the request came from this page
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !opts.quiet401 && !path.startsWith("/api/login")) {
    onUnauthorized();
    throw new ApiError("Please sign in again.", 401);
  }
  if (!res.ok) throw new ApiError((data && data.error) || "Request failed", res.status);
  return data as T;
}

export const post = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
export const put = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: "PUT", body });
export const del = <T = any>(path: string) => api<T>(path, { method: "DELETE" });

export function formData(form: HTMLFormElement): Record<string, any> {
  const o: Record<string, any> = {};
  new FormData(form).forEach((v, k) => {
    o[k] = v;
  });
  return o;
}
