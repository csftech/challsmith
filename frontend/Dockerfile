FROM node:26.13.1-alpine3.24 AS build
WORKDIR /app
COPY package.json package-lock.json ./
# optional Nexus registry (build secret, see infra/compose.yaml); npm ignores a missing file
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run typecheck && npm test && npm run build

FROM node:26.13.1-alpine3.24 AS runtime
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
