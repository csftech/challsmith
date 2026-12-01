import "server-only";

import { cookies } from "next/headers";
import type { NextRequest } from "next/server";

import { COOKIE } from "@/server/config";
import { type Cap, capStream } from "@/utils/body-cap";

export { badPath, badSegment, passBack, unreachable } from "@/utils/http";

// The fixed fetch options for a call to the api: the session as a bearer token (guard() already
// answered 401 without one; the browser's Cookie is never forwarded), and, given the request, its
// Content-Type and its body streamed through unbuffered, through a byte cap when `cap` is given
// (cap.exceeded tells the handler a failed fetch was the cap, to answer 413).
export async function forwardInit(req?: NextRequest, cap?: Cap): Promise<RequestInit> {
  const headers: Record<string, string> = { Authorization: `Bearer ${(await cookies()).get(COOKIE)?.value}` };
  const type = req?.headers.get("content-type");
  if (type) headers["Content-Type"] = type;
  return {
    headers,
    redirect: "manual",
    cache: "no-store",
    ...(req?.body ? { body: cap ? req.body.pipeThrough(capStream(cap.maxBytes, cap)) : req.body, duplex: "half" } : {}),
  } as RequestInit;
}
