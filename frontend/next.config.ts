import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // proxy.ts makes Next buffer request bodies; the default 10 MB would truncate large file uploads (backend: 100 MB zip)
  experimental: { proxyClientMaxBodySize: "110mb" },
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
