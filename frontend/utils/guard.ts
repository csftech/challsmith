// The request guard's decision, pure so node --test can load it (server/guard.ts feeds it a NextRequest).

export type GuardInput = { method: string; host: string | null; origin: string | null; path: string; session: boolean };

// CSRF guard for writes: Origin's host must equal the Host the browser addressed.
function sameOrigin(r: GuardInput): boolean {
  if (r.method === "GET" || r.method === "HEAD") return true;
  if (!r.origin) return false;
  try {
    return new URL(r.origin).host === r.host;
  } catch {
    return false;
  }
}

// Host first (DNS-rebinding guard, hosts lower-case), then for /api/* the Origin of writes and the session
// (login and logout need none). null: allowed; pages without a session are proxy.ts's to redirect.
export function deny(r: GuardInput, hosts: string[]): Response | null {
  if (r.host === null || !hosts.includes(r.host.toLowerCase())) return new Response("host not allowed", { status: 421 });
  if (!r.path.startsWith("/api/")) return null;
  if (!sameOrigin(r)) return Response.json({ detail: "bad origin" }, { status: 403 });
  if (r.path !== "/api/login" && r.path !== "/api/logout" && !r.session) {
    return Response.json({ detail: "not logged in" }, { status: 401 });
  }
  return null;
}
