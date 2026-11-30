FROM node:22-alpine AS build
WORKDIR /app
# Reuse the existing softphone's pinned SIP.js and esbuild dependencies.
COPY webphone/package.json webphone/package-lock.json ./
RUN npm ci
COPY recording-webphone/src/ src/
RUN npm run build

FROM node:22-alpine
WORKDIR /app
RUN addgroup -g 10001 recorder && adduser -D -u 10001 -G recorder recorder
COPY --from=build /app/dist/ public/
COPY recording-webphone/server.mjs ./
USER recorder
EXPOSE 8081
CMD ["node", "server.mjs"]
