FROM node:20.19.0-bookworm-slim AS base

ENV PNPM_HOME=/pnpm
ENV PATH=$PNPM_HOME:$PATH

RUN --mount=type=secret,id=local_ca,required=false \
    corepack disable \
    && if [ -f /run/secrets/local_ca ]; then \
        npm config set cafile /run/secrets/local_ca; \
    fi \
    && npm install --global --no-audit --no-fund pnpm@10.20.0 \
    && pnpm --version

WORKDIR /app

FROM base AS deps

COPY package.json pnpm-lock.yaml ./
RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        npm config set cafile /run/secrets/local_ca; \
    fi \
    && pnpm install

FROM deps AS builder

COPY . .
RUN pnpm build
RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        npm config set cafile /run/secrets/local_ca; \
    fi \
    && pnpm prune --prod

FROM base AS runner

ENV NODE_ENV=production
ENV PORT=3002
ENV HOSTNAME=0.0.0.0

COPY --from=builder --chown=node:node /app/public ./public
COPY --from=builder --chown=node:node /app/.next ./.next
COPY --from=builder --chown=node:node /app/node_modules ./node_modules
COPY --from=builder --chown=node:node /app/package.json ./package.json

USER node

EXPOSE 3002

CMD ["pnpm", "exec", "next", "start", "--hostname", "0.0.0.0", "--port", "3002"]
