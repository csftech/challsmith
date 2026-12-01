import type { NextRequest } from "next/server";

import { API_URL } from "@/server/config";
import { guard } from "@/server/guard";
import { forwardInit, passBack, unreachable } from "@/utils/bff";
import { type Cap, declaredTooLarge, tooLarge } from "@/utils/body-cap";

const MAX_BODY = 101 * 1024 * 1024; // backend MAX_UPLOAD 100 MiB + multipart headroom

export async function POST(req: NextRequest) {
  const denied = guard(req);
  if (denied) return denied;
  if (declaredTooLarge(req.headers.get("content-length"), MAX_BODY)) return tooLarge("archive_too_large");
  const cap: Cap = { maxBytes: MAX_BODY };
  try {
    const up = await fetch(`${API_URL}/sync/archive/preview`, { method: "POST", ...(await forwardInit(req, cap)) });
    return passBack(up);
  } catch {
    return cap.exceeded ? tooLarge("archive_too_large") : unreachable();
  }
}
