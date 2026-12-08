FROM node:20-alpine AS deps
WORKDIR /srv/app/vm-connect-hub
ENV CI=1
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

FROM node:20-alpine AS build
WORKDIR /srv/app/vm-connect-hub
ENV NODE_ENV=production
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
COPY --from=deps /srv/app/vm-connect-hub/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:20-alpine AS runtime
ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000
WORKDIR /srv/app/vm-connect-hub

COPY --from=build /srv/app/vm-connect-hub/package.json ./package.json
COPY --from=build /srv/app/vm-connect-hub/dist ./dist
COPY --from=build /srv/app/vm-connect-hub/node_modules ./node_modules
COPY --from=build /srv/app/vm-connect-hub/docker ./docker

EXPOSE 3000
CMD ["node", "./docker/frontend-server.mjs"]
