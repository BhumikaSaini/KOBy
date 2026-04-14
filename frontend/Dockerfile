# ── KOBy Frontend Dockerfile ──────────────────────────────────────────────
#
# Multi-stage build: deps → builder → runner
# Build context: frontend/ directory.
#
# Usage (via docker-compose from project root):
#   docker compose up --build
#
# Usage (standalone, from project root):
#   docker build -f frontend/Dockerfile -t koby-frontend ./frontend
#   docker run -p 3000:3000 -e NEXT_PUBLIC_API_URL=http://localhost:8000 koby-frontend

# ── Stage 1: deps ─────────────────────────────────────────────────────────
# Install production + dev dependencies with a frozen lockfile (npm ci).
# This layer is cached as long as package*.json files do not change.
FROM node:20-alpine AS deps

WORKDIR /app

# Copy package manifests only — lets Docker cache node_modules independently
# of application source code.
COPY package.json package-lock.json* ./

# npm ci installs exact versions from the lockfile and is faster + safer
# than npm install in CI/Docker contexts.
RUN npm ci

# ── Stage 2: builder ──────────────────────────────────────────────────────
# Compile the Next.js application. The output is a standalone bundle that
# does not require the full node_modules tree at runtime.
FROM node:20-alpine AS builder

WORKDIR /app

# Bring in the installed node_modules from the deps stage.
COPY --from=deps /app/node_modules ./node_modules

# Copy all application source.
COPY . .

# NEXT_PUBLIC_API_URL must be known at build time because Next.js inlines
# NEXT_PUBLIC_* variables into the client bundle. The value supplied here
# is the docker-compose default (backend service name on the internal
# network). Override with --build-arg if needed.
ARG NEXT_PUBLIC_API_URL=http://backend:8000
ENV NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}

# Disable Next.js telemetry in CI/Docker builds.
ENV NEXT_TELEMETRY_DISABLED=1

# Produce an optimised production build.
# next.config.js must set `output: 'standalone'` for the runner stage to work.
RUN npm run build

# ── Stage 3: runner ───────────────────────────────────────────────────────
# Minimal runtime image. Copies only what is needed to serve the compiled app.
FROM node:20-alpine AS runner

WORKDIR /app

# Run as a non-root user for security.
RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs

# Copy the standalone Next.js output.
# .next/standalone contains a self-contained server with only the required
# node_modules subset (no devDependencies).
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs

EXPOSE 3000

# Environment variables at runtime.
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# NEXT_PUBLIC_API_URL is already baked into the client bundle at build time.
# It is re-exported here so server-side code in the standalone bundle can
# also reference it if needed.
ENV NEXT_PUBLIC_API_URL=http://backend:8000

# ── Health check ──────────────────────────────────────────────────────────
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD wget -qO- http://localhost:3000/ || exit 1

# ── Entrypoint ────────────────────────────────────────────────────────────
# next start uses the PORT env var set above.
CMD ["node", "server.js"]
