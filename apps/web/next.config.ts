import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // cacheComponents / partialPrefetching are off: the Cloudflare adapter (OpenNext 1.21) doesn't fully support
  // them yet (pages can hang). Nothing here uses "use cache"; route handlers that must stay dynamic call connection().
  // Dev only: let the dev server serve its HMR/JS to http://127.0.0.1:3000 as well as localhost.
  allowedDevOrigins: ["127.0.0.1"],
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
