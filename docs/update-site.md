# 更新检查站点与源码自动更新

- 站点：<https://budian-updates.pages.dev/>
- 机读清单：<https://budian-updates.pages.dev/latest.json>
- 部署文件：`update-site/latest.json`、`update-site/index.html`、`update-site/_headers`
- 缓存：`latest.json` 使用 `Cache-Control: no-store` 与 `Access-Control-Allow-Origin: *`，避免客户端读到旧版本。

## 清单契约

`latest.json` 必须包含固定仓库、完整提交、源码包地址和 `sha256`：

```json
{
  "version": "1.0.5-1217",
  "released_at": "2026-12-16T22:00:00+08:00",
  "changelog": [{"version": "1.0.5-1217", "date": "2026-12-17", "changes": ["…"]}],
  "source": {
    "type": "github-archive",
    "repo": "https://github.com/zerobudian/budian-harness",
    "url": "https://github.com/zerobudian/budian-harness/archive/<40位提交>.tar.gz",
    "branch": "main",
    "commit": "<40位提交>",
    "sha256": "<64位源码包校验值>"
  }
}
```

客户端固定接受 `https://github.com/zerobudian/budian-harness`，仓库、源码包地址或 `sha256` 不匹配都会被拒绝。

## 检查与更新行为

- **关于页**：`检查更新` 强制检查并展示新版本与更新日志，弹窗提供 `更新` / `跳过此版本`；`手动更新` 强制检查，有更新时直接启动维护进程。
- **启动自动检查**：页面启动后请求 `POST /api/update/check`（`force=false`）；后端距上次成功检查不足 1 小时则直接返回缓存状态，不重复联网、不重复弹窗。
- **跳过版本**：`POST /api/update/skip` 记录跳过版本；自动检查遇到同一版本不再弹窗，出现更高版本仍会提示；手动检查/更新不受跳过限制。
- **版本比较**：只有远端版本**严格高于**本地版本才会提示；本地版本更新或相同都不会提示。若 Git 中本地 HEAD 已包含清单提交，也会抑制提示。
- **防降级**：维护进程只允许 `fetch` 后快进到目标提交；本地提交领先、分叉、工作区有未提交修改、当前分支不一致或清单提交不在远端分支时直接取消。
- **防篡改**：源码包只从固定 GitHub 仓库的提交归档地址下载；先校验 `sha256`，再解压、校验包内 `APP_VERSION` 与后端 Python 语法，通过后才应用。`sha256` 不匹配即拒绝。
- **应用与重启**：解压并校验后的文件才是实际写入内容；写入后必须与目标提交树一致，随后停旧后端、启动新后端并轮询 `/api/health`。失败时回滚到更新前提交并恢复旧服务。
- **适用范围**：仅支持带 `.git` 的源码运行方式；桌面安装包更新暂未接入。

## 发布流程

1. 提交并推送新版本代码，得到发布提交：

```sh
git rev-parse HEAD
```

2. 计算该提交的 GitHub 源码包 sha256（网络需能访问 GitHub）：

```sh
curl -4 -fL --retry 3 \
  "https://github.com/zerobudian/budian-harness/archive/<发布提交>.tar.gz" \
  | sha256sum
```

   更新器只接受普通文件和目录，源码包中的符号链接会被拒绝。确认发布树没有符号链接：

```sh
git ls-files -s | awk '$1 == "120000" {print $4}'
```

3. 更新 `update-site/latest.json`：写入新 `version`、`released_at`、`changelog`，并把 `source.commit`、`source.url`、`source.sha256` 改为该发布提交及其校验值；同步 `update-site/index.html` 展示内容。
4. 部署：

```sh
wrangler pages deploy update-site --project-name=budian-updates --branch=main
```

5. 验证 `latest.json` 返回 200、无缓存、字段正确：

```sh
curl -sS https://budian-updates.pages.dev/latest.json
```
