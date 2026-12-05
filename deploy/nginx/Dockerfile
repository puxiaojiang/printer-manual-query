# 构建并托管 Vue3 管理后台；Nginx 反转 FastAPI。构建上下文 = 项目根目录。
FROM node:22-alpine AS web-build
WORKDIR /web
COPY admin-web/package.json admin-web/package-lock.json* admin-web/pnpm-lock.yaml* ./
# package-lock 可能不存在；npm install 兼容
RUN npm install --no-audit --no-fund
COPY admin-web/ ./
# 关键：后台部署在 Nginx 的 /admin/ 子路径，构建时 base 必须匹配，否则资源 404。
# 生产禁用演示数据回退，后端异常时显示错误而不是“演示数据”。
ARG VITE_BASE=/admin/
ARG VITE_USE_MOCK=false
ARG VITE_MOCK_FALLBACK=false
ENV VITE_BASE=$VITE_BASE
ENV VITE_USE_MOCK=$VITE_USE_MOCK
ENV VITE_MOCK_FALLBACK=$VITE_MOCK_FALLBACK
RUN npm run build

FROM nginx:1.27-alpine
LABEL org.opencontainers.image.title="manual-v2-admin-web"
COPY deploy/nginx/conf.d/default.conf /etc/nginx/conf.d/default.conf
COPY --from=web-build /web/dist /usr/share/nginx/html/admin
EXPOSE 80
