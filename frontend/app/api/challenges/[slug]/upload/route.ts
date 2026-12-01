import type { NextRequest } from "next/server";

import { API_URL } from "@/server/config";
import { guard } from "@/server/guard";
import { badPath, badSegment, forwardInit, passBack, unreachable } from "@/utils/bff";
import { type Cap, declaredTooLarge, tooLarge } from "@/utils/body-cap";

const MAX_BODY = 101 * 1024 * 1024; // backend zip limit 100 MiB + multipart headroom

type Ctx = { params: Promise<{ slug: string }> };

export async function POST(req: NextRequest, { params }: Ctx) {
  const denied = guard(req);
  if (denied) return denied;
  if (declaredTooLarge(req.headers.get("content-length"), MAX_BODY)) return tooLarge();
  const cap: Cap = { maxBytes: MAX_BODY };
  const { slug } = await params;
  if (badSegment(slug)) return badPath();
  try {
    const up = await fetch(`${API_URL}/challenges/${encodeURIComponent(slug)}/upload${req.nextUrl.search}`, { method: "POST", ...(await forwardInit(req, cap)) });
    return passBack(up);
  } catch {
    return cap.exceeded ? tooLarge() : unreachable();
  }
}
