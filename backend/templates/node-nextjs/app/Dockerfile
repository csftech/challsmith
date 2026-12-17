FROM node:26-alpine
WORKDIR /app
COPY package.json package-lock.json ./
# Uses the company Nexus when the publish provides the secret, the official source otherwise.
# The tmpfs keeps npm's cache (about 85 MiB) and logs, which name the package source, out of the image.
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    --mount=type=tmpfs,target=/root/.npm \
    NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci
COPY entrypoint.sh ./
COPY app app
RUN --mount=type=tmpfs,target=/root/.npm npm run build
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
CMD ["npm", "start"]
