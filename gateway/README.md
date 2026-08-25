# NAS 本地 API 网关

这个网关把真实的 OpenAI 兼容接口地址和 API Key 留在 NAS 容器的配置卷中。浏览器把渠道的 `Base URL` 设置为 `/api`，`API Key` 填写配置中的 `access_key`；网关验证访问密码后，再注入真实上游 Key。

部署步骤：

1. 将 `gateway/config.example.json` 复制为 `gateway/data/config.json`，填写 `base_url`、真实上游 `api_key` 和自定义 `access_key`。
2. 在无限画布配置中把渠道 `Base URL` 填为 `/api`，API Key 填为同一个 `access_key`，手动填写上游支持的模型名。
3. 首次部署或更新前执行 `docker compose pull`，再执行 `docker compose up -d`。本分支的前端和网关镜像均由 GitHub Actions 构建，NAS 不执行源码构建。

不要把 `gateway` 服务发布到 NAS 主机端口；Compose 已只在 Docker 内网暴露它。浏览器访问 NAS 时不要填 `127.0.0.1`，因为那会指向访问者自己的电脑。

`headers` 可放置上游要求的额外固定请求头。`allowed_origins` 只用于直接跨域访问网关；通过同源 `/api` 访问时会自动允许当前站点 Origin。若 NAS 外层反向代理没有转发 `X-Forwarded-Proto`，请把实际 HTTPS 域名加入 `allowed_origins`。

`access_key` 是给浏览器使用的网关访问密码，不要和上游 `api_key` 混用。建议使用长度较长的随机值；它会保存在浏览器本地配置中。真实上游 Key 只保存在 NAS 的 `gateway/data/config.json` 中。

Compose 默认拉取 `ghcr.io/nascloud/infinite-canvas:nas-gateway` 和 `ghcr.io/nascloud/infinite-canvas-gateway:nas-gateway`。如果 GHCR 镜像是私有的，先在 NAS 执行 `docker login ghcr.io`；也可以通过 `INFINITE_CANVAS_IMAGE` 和 `INFINITE_CANVAS_GATEWAY_IMAGE` 覆盖镜像地址。
