import type { NextRequest } from "next/server";

import { API_URL } from "@/server/config";
import { guard } from "@/server/guard";
import { badPath, badSegment, forwardInit, passBack, unreachable } from "@/utils/bff";
import { type Cap, declaredTooLarge, tooLarge } from "@/utils/body-cap";

const MAX_PUT = 21 * 1024 * 1024; // backend per-file limit 20 MiB + 1 MiB

type Ctx = { params: Promise<{ slug: string; path: string[] }> };

export async function GET(req: NextRequest, { params }: Ctx) {
  const denied = guard(req);
  if (denied) return denied;
  const { slug, path } = await params;
  if (badSegment(slug, ...path)) return badPath();
  try {
    const up = await fetch(`${API_URL}/challenges/${encodeURIComponent(slug)}/files/${path.map(encodeURIComponent).join("/")}`, { method: "GET", ...(await forwardInit()) });
    return passBack(up);
  } catch {
    return unreachable();
  }
}

export async function PUT(req: NextRequest, { params }: Ctx) {
  const denied = guard(req);
  if (denied) return denied;
  if (declaredTooLarge(req.headers.get("content-length"), MAX_PUT)) return tooLarge();
  const cap: Cap = { maxBytes: MAX_PUT };
  const { slug, path } = await params;
  if (badSegment(slug, ...path)) return badPath();
  try {
    const up = await fetch(`${API_URL}/challenges/${encodeURIComponent(slug)}/files/${path.map(encodeURIComponent).join("/")}`, { method: "PUT", ...(await forwardInit(req, cap)) });
    return passBack(up);
  } catch {
    return cap.exceeded ? tooLarge() : unreachable();
  }
}

export async function DELETE(req: NextRequest, { params }: Ctx) {
  const denied = guard(req);
  if (denied) return denied;
  const { slug, path } = await params;
  if (badSegment(slug, ...path)) return badPath();
  try {
    const up = await fetch(`${API_URL}/challenges/${encodeURIComponent(slug)}/files/${path.map(encodeURIComponent).join("/")}`, { method: "DELETE", ...(await forwardInit()) });
    return passBack(up);
  } catch {
    return unreachable();
  }
}
