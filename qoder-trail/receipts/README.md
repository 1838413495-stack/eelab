# 部署回执

`phase: deploy` 的条目必须在这里放一个真回执。这里只收**已经发生**的部署事实，不收部署计划——没有回执就写 deploy 条目，等于把留痕变成宣传。

## 命名

```
sites-<YYYYMMDD>.json      # Qoder Sites 发布，一天多次则追加 -2、-3
ci-<runId>.json            # 流水线产物（后端镜像、迁移完成等）
manual-<YYYYMMDD>.json     # 人工上线，须写明执行人与可复核入口
```

## 字段口径

```json
{
  "provider": "qoder-sites",
  "siteName": "<站点名>",
  "siteId": "<Sites 返回的站点 id>",
  "operationId": "<发布 operation id>",
  "previewUrl": "https://<站点地址>/",
  "publishedAt": "2026-11-14T12:00:00Z",
  "publishedBy": "<执行发布的 Qoder 账号>",
  "source": {
    "branch": "feat/<分支>",
    "commit": "<40 位 SHA>",
    "paths": ["site/web/"]
  },
  "checks": [
    { "target": "https://<站点地址>/", "expect": "HTTP 200 且 title 匹配" }
  ]
}
```

- `siteId` 与 `operationId` 是把回执对回 Qoder 侧记录的唯一凭据，缺一不可。
- `source.commit` 必须是仓库里可解析的完整 SHA，评审用 `git cat-file -t <sha>` 就能验。
- `checks[].expect` 写**观察得到的现象**（状态码、页面标题、接口返回字段），不写"部署成功"这种结论。
- 真实密钥、token、内部网关地址一律不进回执；URL 只留对外可见的那个。

## 对应的条目怎么写

```yaml
phase: deploy
outputs:
  - qoder-trail/receipts/sites-<YYYYMMDD>.json
verify:
  - cmd: curl -sSI https://<站点地址>/
    result: HTTP/2 200
  - cmd: git cat-file -t <source.commit 的 40 位 SHA>
    result: commit
```

规则 5 只检查"回执文件存在"，检查不了回执是否为真。真伪靠 `previewUrl` 当场可访、`operationId` 可在 Qoder 侧对上、`source.commit` 可在 git 里解析这三条交叉验证。
