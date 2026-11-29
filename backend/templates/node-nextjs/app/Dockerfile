FROM node:26-alpine
WORKDIR /app
COPY package.json package-lock.json ./
# Uses the company Nexus when the publish provides the secret, the official source otherwise.
RUN --mount=type=secret,id=npmrc,required=false,mode=0444 \
    NPM_CONFIG_USERCONFIG=/run/secrets/npmrc npm ci
COPY entrypoint.sh ./
COPY app app
RUN npm run build
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
CMD ["npm", "start"]
