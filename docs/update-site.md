# 更新检查站点（Cloudflare Pages）

- 站点：<https://budian-updates.pages.dev/>
- 机读清单：<https://budian-updates.pages.dev/latest.json>
- 页面：展示当前版本、源码提交、更新日志与源码下载入口。
- 缓存：`_headers` 为 `latest.json` 设置 `no-store` 并允许跨域读取，为首页设置 `no-cache`，避免客户端读到旧版本。

## 更新发布流程

1. 发布新版本后，更新 `update-site/latest.json` 的 `version`、`released_at`、`commit` 与 `changelog`。
2. 同步 `update-site/index.html` 中展示的版本和日志。
3. 部署：

```sh
wrangler pages deploy update-site --project-name=budian-updates --branch=main
```

客户端每天读取一次 `latest.json`；`version` 或 `commit` 与本地不同即提示更新，确认后由维护进程按 `source.url` / `source.branch` 拉取代码。
