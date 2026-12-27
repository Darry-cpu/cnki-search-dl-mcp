---
name: cnki-research
description: 使用 cnki-search-dl-mcp 进行中国知网（CNKI）学术文献检索、期刊收录与影响因子查询、以及 PDF/CAJ 全文下载的标准操作规程。Use when 用户要求在知网检索论文、查询核心期刊级别/影响因子或批量下载知网文献全文。
---

# 知网检索与下载标准工作流（配合 `cnki-search-dl-mcp`）

## 核心操作纪律

1. **串行调用与全局限速**：知网浏览器工作队列为单线程，且内置进程内全局共享限速器（默认 1 次/秒）。每次只发起一个检索/查询类 MCP 工具调用，不要并发同时发多个检索请求。
2. **只读探路优先（绝不自动强杀进程）**：
   - 开始检索前，先调用一次 `get-info-by-detail`（传入一篇已知中文论文主标题）。
   - 若返回摘要正文，说明登录态有效，**直接进入检索，不要重复调用 `login`**。
   - 若提示 `please call login before using browser tools`，仅调用一次 `login`。
   - 若出现连续超时，**先调用只读 `check-status()`（`fix=false`）查看诊断报告并向用户说明情况，不要自动执行 `check-status(fix=true)`**；如需清理孤儿浏览器或重复的 `cnki-search-dl-mcp` 实例，先征得用户确认，或由用户自行在终端运行 `cnki-search-dl-mcp doctor --fix`（`--fix` 不会终止旧版 `cnki-mcp` 服务）。
3. **独立档案与单条目配置**：
   - `cnki-search-dl-mcp` 默认使用独立档案目录 `~/.cnki-search-dl-mcp/profiles/default`，不与旧版 `cnki-mcp` 的 `~/.cnki-mcp` 抢锁。
   - AI 客户端 MCP 配置中只保留 `cnki-search-dl` 一个条目，避免与旧版 `cnki-mcp`/`cnki-dl` 并存。
4. **高级检索参数规范（防静默失真）**：
   - 严格区分字段语义：`subject`（`SU=` 主题，覆盖篇名+关键词+摘要）是法学/社科检索首选；`keywords`（`KY=` 仅匹配作者标引关键词）口径极窄，**切勿替代 `subject`**。
   - **严禁在同一个中文检索字段（`subject` / `keywords`）里用空格拼接多个词**：底层会拼成字面短语导致知网静默召回无关高被引文献（服务端现已拦截报错）；多概念组合应分字段传入（如 `subject="行政犯"` + `abstract="轻罪"`）或改用 `easy-search`。
   - 按年份检索时，`year_from` 与 `year_to` 成对传入；筛选核心期刊可传 `source_types=["CSSCI", "北大核心"]`（或 `"CSCD"` / `"SCI"` / `"EI"`）。
   - 知网返回的 `v=` 摘要页 URL 具有时效性（约 10–30 分钟），拿到 URL 后应尽快下载；若过期返回 `invalid_page`，用题名调 `get-info-by-detail` 重新获取新鲜链接。
5. **查询期刊级别与影响因子（不许猜、看年份）**：
   - 需核验目标期刊是否为核心期刊或查看复合/综合影响因子时，调用 `check-journal-index(query="<精确刊名或ISSN>")`。
   - 若返回 `exact_match=false`（标注「非精确匹配」）及 `candidates` 候选列表，**绝不自行猜测第一条**，必须将候选列表展示给用户确认后再用精确刊名或对应详情页 URL 查询。
   - 汇报收录结果时，**必须保留标签附带的年份口径**（如 `北大核心（2023年版）`、`CSSCI（2023-2024）` 或 `未标明年份`），不把往届目录混同为最新目录。
6. **批量下载 PDF / CAJ（含双重硬刹车与超时处理）**：
   - 优先完成所有检索与筛选、收集好摘要页 URL 后尽快调用 `download-papers`。
   - 无需手动 `logout`：`download-papers` 默认会自动释放检索浏览器锁并复用机构 Cookies（若启用了 `CNKI_CDP_URL` 直连现有 Chrome，则完全无锁冲突）；若档案锁正被其他进程占用，服务端会立即报锁占用错误而非卡满 30 秒超时。
   - **防客户端 30 秒超时**：多篇批量下载时优先传 `background=true`（秒级返回 PID 与清单路径）或改用命令行 `cnki-search-dl-mcp download --file urls.txt --out "<目标目录>" --delay 4`。**若同步调用收到客户端 `-32001` 超时，绝不等于失败**——后台仍在继续下载，请先查看保存目录中的 `download_manifest.json`（`state="running"` 表示进行中，`"completed"` 表示已结束）与已落地 PDF，切勿立即重发整批。
   - 默认启用单批硬上限（500 篇）与单日硬上限（3000 次，达 100 次软提醒），默认有界面运行（可按需传 `headless=true` / `--headless`），默认**不自动弹出**桌面浏览器标签页（`open_in_desktop_on_block=false`）。
   - 验证码检测统一采用**视口相交 + 祖先 `opacity > 0.01`** 判据，已彻底排除知网离屏（`y≈-1000000`、`opacity:0`）预加载滑块模板误报。
   - 若文献仅提供 CAJ 格式而无 PDF，可按需传 `file_format="caj"` 或 `file_format="auto"`。
   - 每次下载会在保存目录实时增量更新 `download_manifest.json`（精准区分 `success`、`auth_required`、`captcha_blocked`、`rate_limited`、`permission_denied`、`no_download_button`、`caj_only`、`download_failed`、`invalid_page`、`batch_limit_reached`、`daily_limit_reached`、`skipped_after_block`）；结束后有未完成项时写出 `failed_urls.txt`，问题解决后可直接 `--file failed_urls.txt` 断点续下。
7. **撞验证码、频控或未登录处理（整批立即暂停）**：
   - 代码与规程严格一致：下载器在遇到**第一篇** `captcha_blocked`（腾讯滑块/可见安全验证）、`rate_limited`（访问过于频繁/受限）或 `auth_required`（`.icon-notlogged` 或跳转 `fsso.cnki.net`/CARSI 认证页）时，**立刻停止整批剩余下载**（剩余篇目标记为 `skipped_after_block` 并写入 `failed_urls.txt`），**绝不继续请求后续链接，也绝不切换其他浏览器反复重试，更不会自动批量弹窗**。
   - 收到上述状态后：**立即暂停**，向用户汇报已成功篇数、受阻原因与 `failed_urls.txt` 路径，请用户在浏览器完成验证或机构登录（或在终端运行 `cnki-search-dl-mcp login`）后再由用户决定续下，绝不高频重试。
   - 若单篇返回 `permission_denied`（权限不足/未订购）或 `no_download_button`（无对应下载按钮），按单篇无权/无全文向用户说明，不误判为验证码。
