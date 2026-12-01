import "server-only";

import type { NextRequest } from "next/server";

import { COOKIE } from "@/server/config";
import { deny } from "@/utils/guard";

// DNS-rebinding guard: only these Host values may reach the app (comma-separated, env ALLOWED_HOSTS).
const HOSTS = (process.env.ALLOWED_HOSTS ?? "localhost:3000,127.0.0.1:3000")
  .split(",")
  .map((h) => h.trim().toLowerCase())
  .filter(Boolean);

// Host, then for /api/* the Origin of writes and the session: the denial to send, or null.
// proxy.ts runs it for every path it matches; the large-body routes it skips call it first themselves.
export const guard = (req: NextRequest): Response | null =>
  deny({
    method: req.method,
    host: req.headers.get("host"),
    origin: req.headers.get("origin"),
    path: req.nextUrl.pathname,
    session: Boolean(req.cookies.get(COOKIE)?.value),
  }, HOSTS);
