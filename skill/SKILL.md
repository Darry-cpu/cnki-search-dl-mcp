---
name: cnki-research
description: 使用 cnki-search-dl-mcp 进行中国知网（CNKI）学术文献检索、期刊收录与影响因子查询、以及 PDF/CAJ 全文下载的标准操作规程。Use when 用户要求在知网检索论文、查询核心期刊级别/影响因子或批量下载知网文献全文。
---

# 知网检索与下载标准工作流（配合 `cnki-search-dl-mcp`）

## 核心操作纪律

1. **串行调用**：知网浏览器工作队列为单线程，每次只发起一个检索/查询类 MCP 工具调用，不要并发同时发多个检索请求。
2. **只读探路优先**：
   - 开始检索前，先调用一次 `get-info-by-detail`（传入一篇已知中文论文主标题）。
   - 若返回摘要正文，说明登录态有效，**直接进入检索，不要重复调用 `login`**。
   - 若提示 `please call login before using browser tools`，仅调用一次 `login`。
   - 若连续两次超时，调用 `check-status(fix=true)` 清理孤儿浏览器或重复实例。
3. **高级检索参数规范**：
   - 使用 `advanced-search` 时，**优先传 `subject`（主题）而非 `keywords`**；**不要在同一个字段里用空格拼多个词**（底层会拼成字面短语 `SU='词1 词2'`），多概念组合应分字段传入（如 `subject="行政犯"` + `abstract="轻罪"`）或改用 `easy-search`。
   - 按年份检索时，`year_from` 与 `year_to` 成对传入。
   - 筛选核心期刊可传 `source_types=["CSSCI", "北大核心"]`（或 `"CSCD"` / `"SCI"` / `"EI"`）。
4. **查询期刊级别与影响因子**：
   - 需核验目标期刊是否为核心期刊（CSSCI / 北大核心 / CSCD / SCI / EI）或查看复合/综合影响因子时，直接调用 `check-journal-index(query="<刊名或ISSN>")`。
5. **批量下载 PDF / CAJ**：
   - 优先完成所有检索与筛选、收集好摘要页 URL 后再一次性调用 `download-papers`。
   - 无需手动 `logout`：`download-papers` 默认会自动释放检索浏览器锁并复用机构 Cookies（若启用了 `CNKI_CDP_URL` 直连现有 Chrome，则完全无锁冲突）。
   - 若文献仅提供 CAJ 格式而无 PDF，可按需传 `file_format="caj"` 或 `file_format="auto"`。
   - 若单批超过 10 篇，建议改用命令行 `cnki-search-dl-mcp download --file urls.txt --out "<目标目录>" --delay 4 --open-in-desktop`，避免客户端单次工具超时。
   - 每次下载会在保存目录自动写出 `download_manifest.json`（含 `success`/`auth_required`/`captcha_blocked`/`caj_only`/`daily_limit_reached` 状态码）；若部分失败会生成 `failed_urls.txt`，用户解决登录或验证码后可直接 `--file failed_urls.txt` 断点续下。
6. **遇验证码与未登录处理**：
   - 若返回 `captcha_blocked`（腾讯滑块或可见安全验证）：**立即暂停**，提示用户在弹出的浏览器窗口中手动完成验证后再续下，绝不高频重试。
   - 若返回 `auth_required`（`.icon-notlogged` 或跳转 `fsso.cnki.net`/CARSI 认证页）：请用户在打开的浏览器窗口中完成学校/机构登录（或在终端运行 `cnki-search-dl-mcp login`）后重试。
