import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // the proxy buffers request bodies; cap them (Next truncates a larger one instead of rejecting it, so the api sees a cut body and answers 400/422, not 413) (upload/file/archive routes are outside the matcher)
  experimental: { proxyClientMaxBodySize: "1mb" },
  // no framing: a page on another port of the same site could otherwise drive drag-and-drop uploads
  async headers() {
    return [{
      source: "/(.*)",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
      ],
    }];
  },
};

export default createNextIntlPlugin()(config);
