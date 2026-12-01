import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { COOKIE } from "@/server/config";
import { guard } from "@/server/guard";

// Every matched request passes here before any page or route handler (see server/guard.ts for the checks);
// pages without a session go to /login.
export function proxy(req: NextRequest) {
  const denied = guard(req);
  if (denied) return denied;
  const p = req.nextUrl.pathname;
  if (p.startsWith("/api/") || p === "/login" || req.cookies.has(COOKIE)) return NextResponse.next();
  // build the URL from Host: req.url would carry the 0.0.0.0 bind address
  return NextResponse.redirect(new URL("/login", `http://${req.headers.get("host")}`), 307);
}

// A proxy makes Next buffer the whole request body first, so the three large-body routes (upload, files/<path>,
// sync/archive/preview) are left out and call guard() themselves. Must stay a literal: Next reads it statically.
export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|api/challenges/[^/]+/upload$|api/challenges/[^/]+/files/.+$|api/sync/archive/preview$).*)"],
};
