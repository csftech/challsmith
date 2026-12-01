import type { NextRequest } from "next/server";

import { API_URL } from "@/server/config";
import { guard } from "@/server/guard";
import { badPath, badSegment, forwardInit, passBack, unreachable } from "@/utils/bff";

type Ctx = { params: Promise<{ slug: string }> };

export async function POST(req: NextRequest, { params }: Ctx) {
  const denied = guard(req);
  if (denied) return denied;
  const { slug } = await params;
  if (badSegment(slug)) return badPath();
  try {
    const up = await fetch(`${API_URL}/challenges/${encodeURIComponent(slug)}/upload${req.nextUrl.search}`, { method: "POST", ...(await forwardInit(req)) });
    return passBack(up);
  } catch {
    return unreachable();
  }
}
