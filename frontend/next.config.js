/** @type {import('next').NextConfig} */
const nextConfig = {
  /**
   * Standalone output mode bundles only the minimal server files needed to
   * run `node server.js` without the full node_modules tree. Required for
   * the multi-stage Docker build (see frontend/Dockerfile).
   *
   * Docs: https://nextjs.org/docs/pages/api-reference/next-config-js/output
   */
  output: "standalone",

  /**
   * Proxy all /api/* requests to the backend service.
   *
   * In Docker Compose the backend is reachable at http://backend:8000.
   * For local development outside Docker, falls back to http://localhost:8000.
   *
   * NEXT_PUBLIC_API_URL is set in docker-compose.yml; for local dev set it
   * in .env.local or rely on the localhost fallback.
   */
  async rewrites() {
    const apiUrl =
      process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    return [
      {
        source: "/api/:path*",
        destination: `${apiUrl}/api/:path*`,
      },
    ];
  },

  // Silence the "Missing 'description'" warning from Radix primitives
  // during build — they use aria attributes correctly at runtime.
  reactStrictMode: true,
};

module.exports = nextConfig;
