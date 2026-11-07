# syntax=docker/dockerfile:1
# ==============================================================================
# Module 5 Operator Frontend: 3D God's Eye View & Control Interface
# Air-Gapped Production Multi-Stage Container
# ==============================================================================

# Stage 1: Build Frontend Assets
FROM node:20-alpine as builder

WORKDIR /build

# Copy dependency manifests
COPY package.json package-lock.json ./

# Install dependencies deterministically (mount corporate CA if present on inspected network)
RUN --mount=type=secret,id=corporate-ca,required=false \
    if [ -s /run/secrets/corporate-ca ]; then \
        apk add --no-cache ca-certificates && \
        cp /run/secrets/corporate-ca /usr/local/share/ca-certificates/corporate-ca.crt && \
        update-ca-certificates && \
        export NODE_EXTRA_CA_CERTS=/run/secrets/corporate-ca; \
    fi && \
    npm ci && \
    if [ -f /usr/local/share/ca-certificates/corporate-ca.crt ]; then \
        rm -f /usr/local/share/ca-certificates/corporate-ca.crt && update-ca-certificates; \
    fi

# Copy application source code
COPY . .

# Compile TypeScript and build production bundle with Vite
RUN npm run build

# Stage 2: Production Nginx Server
FROM nginx:1.27-alpine as production

# Copy custom Nginx configuration
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy compiled static assets from builder stage
COPY --from=builder /build/dist /usr/share/nginx/html

# Expose HTTP port
EXPOSE 80

# Health check against Nginx root
HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q --spider http://127.0.0.1:80/ || exit 1

CMD ["nginx", "-g", "daemon off;"]

