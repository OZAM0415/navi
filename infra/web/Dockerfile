FROM node:22.20.0-bookworm-slim AS build
WORKDIR /app
COPY web/package.json web/package-lock.json web/
WORKDIR /app/web
RUN npm ci --no-fund
COPY web/ /app/web/
COPY contracts/api/openapi.v1.json contracts/api/openapi.topic.v1.json /app/contracts/api/
ARG VITE_ALLOW_DEMO=false
ENV VITE_ALLOW_DEMO=$VITE_ALLOW_DEMO
RUN npm run contracts && npm run build

FROM node:22.20.0-bookworm-slim
WORKDIR /app
COPY --from=build /app/web/dist /app/dist
COPY web/serve.mjs web/api-proxy.mjs /app/
USER node
ENV HOST=0.0.0.0 PORT=8080
CMD ["node", "serve.mjs"]
