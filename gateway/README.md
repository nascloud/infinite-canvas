# NAS 本地 API 网关

这个网关把真实的 OpenAI 兼容接口地址和 API Key 留在 NAS 容器的配置卷中。浏览器只需要把渠道的 `Base URL` 设置为 `/api`，`API Key` 留空；前端请求由同一个 Nginx 站点转发到网关，再由网关注入真实 Key。

部署步骤：

1. 将 `gateway/config.example.json` 复制为 `gateway/data/config.json`，填写 `base_url` 和 `api_key`。
2. 在无限画布配置中把渠道 `Base URL` 填为 `/api`，API Key 留空，手动填写上游支持的模型名。
3. 在项目根目录执行 `docker compose up -d --build`。

不要把 `gateway` 服务发布到 NAS 主机端口；Compose 已只在 Docker 内网暴露它。浏览器访问 NAS 时不要填 `127.0.0.1`，因为那会指向访问者自己的电脑。

`headers` 可放置上游要求的额外固定请求头。`allowed_origins` 只用于直接跨域访问网关；通过同源 `/api` 访问时会自动允许当前站点 Origin。若 NAS 外层反向代理没有转发 `X-Forwarded-Proto`，请把实际 HTTPS 域名加入 `allowed_origins`。
