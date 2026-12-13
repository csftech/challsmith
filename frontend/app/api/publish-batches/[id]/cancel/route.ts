import type { NextRequest } from "next/server";

import { API_URL } from "@/server/config";
import { badPath, badSegment, forwardInit, passBack, unreachable } from "@/utils/bff";

type Ctx = { params: Promise<{ id: string }> };

export async function POST(req: NextRequest, { params }: Ctx) {
  const { id } = await params;
  if (badSegment(id)) return badPath();
  try {
    const up = await fetch(`${API_URL}/publish-batches/${encodeURIComponent(id)}/cancel`, { method: "POST", ...(await forwardInit(req)) });
    return passBack(up);
  } catch {
    return unreachable();
  }
}
