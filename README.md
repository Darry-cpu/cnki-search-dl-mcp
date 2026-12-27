# cnki-search-dl-mcp

[![Python >=3.11](https://img.shields.io/badge/python-%3E%3D3.11-blue.svg)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

**知网（CNKI）检索 + 期刊收录/影响因子查询 + 多浏览器 PDF/CAJ 下载一体化独立 MCP 服务器与命令行工具**。

将知网文献检索（基于 [`cnki-mcp`](https://github.com/sepinetam/cnki-mcp)）、期刊核心收录与影响因子查询、多浏览器风控回退下载、可选 CDP 直连现有 Chrome、档案锁自动协调与健康体检打包为**单个开箱即用的 MCP 服务**，无需手工修改源码补丁、无需维护两个分开的 MCP 服务、无需在检索和下载之间手动 `logout`。

---

## 核心特性

1. **单服务一体化（11 个 MCP 工具）**
   - 检索与元数据：`easy-search`、`advanced-search`、`get-info-from-url`、`get-info-by-detail`、`list-journal`、`search-issn`、`check-journal-index`（查北大核心/CSSCI/CSCD/SCI/EI 收录与复合/综合影响因子）。
   - 会话控制：`login`、`logout`。
   - 全文下载与体检：`download-papers`（支持 `pdf` / `caj` / `auto`）、`check-status`。
2. **精准状态分类与撞码整批即停**
   - 精准区分 `success`、`auth_required`（`.icon-notlogged` 未登录标记及 `fsso.cnki.net` / `login.cnki.net` / 高校 CARSI/SSO 认证跳转）、`captcha_blocked`（`#tcaptcha_transform_dy` 视口可见检测 + 可见安全验证文案）、`rate_limited`（频控提示）、`permission_denied`（机构未订购/权限不足/付费跳转）、`no_download_button`（无对应下载按钮）、`caj_only`（仅 CAJ 无 PDF）、`download_failed`、`invalid_page`、`batch_limit_reached`、`daily_limit_reached`、`skipped_after_block`；并对落地 PDF 做 `%PDF-` 文件头硬校验。
   - **撞码/频控/未登录整批即停**：遇到第一篇 `captcha_blocked`、`rate_limited` 或 `auth_required` 立即停止整批剩余下载，绝不继续请求后续篇目或切换多浏览器反复重试；默认关闭自动弹出桌面标签页（`open_in_desktop_on_block=false`）。
   - **双重硬刹车 + 全局共享限速器**：默认单批硬上限 500 篇（`CNKI_BATCH_LIMIT` / `--batch-limit`）、单日硬上限 3000 次（`CNKI_DAILY_LIMIT` / `--daily-limit`，达 100 次软提醒），并修正上游限速器在进程内全局共享（默认 1 次/秒），避免超量触发账号风控。
   - 每次下载自动生成 `download_manifest.json` 结构化清单；若有未完成项自动生成 `failed_urls.txt`，支持直接 `--file failed_urls.txt` 一键断点续下。
3. **独立档案零冲突 & 可选 CDP 直连现有 Chrome**
   - 默认使用独立档案目录 `~/.cnki-search-dl-mcp/profiles/default`，不与旧版 `cnki-mcp`（`~/.cnki-mcp`）争抢档案锁；`doctor --fix` / `check-status(fix=true)` 仅清理 `cnki-search-dl-mcp` 自身多余实例，**不会终止旧版 `cnki-mcp` 服务**。
   - 调用 `download-papers` 时自动先安全关闭检索浏览器释放档案锁，让下载器直接继承完整机构 Cookies。
   - **可选 CDP 模式**：设置 `CNKI_CDP_URL=http://127.0.0.1:9222`（或传 `--cdp-url`），直接复用你日常已开启校园 VPN / 已登录知网的 Chrome 窗口，零锁冲突且退出时不会关闭你的浏览器。
4. **严格期刊查询与多浏览器启动回退**
   - `check-journal-index` 仅在精确匹配时直接返回详情；非精确匹配时返回明确标注「非精确匹配」的候选列表，不猜测第一条；收录标签均附带年份口径（或明确标注「未标明年份」）。
   - 自动探测本机已安装的 Microsoft Edge / Google Chrome / Playwright Chromium（免下载 139 MB 内置 Chromium），仅在当前引擎无法启动/连接时切换到下一个本地浏览器。
5. **一键客户端注册（单条目去冲突）& 随附 `SKILL.md`**
   - `cnki-search-dl-mcp setup --register-mcp` 自动识别并安全合并写入 Claude Desktop、Claude Code、Cursor、Windsurf、Antigravity、Gemini CLI、Cline、MiMoCode 等客户端配置（自动备份 `.bak`），并自动移除冲突的旧版 `cnki-mcp` / `cnki-dl` 条目，客户端中只保留一个知网入口。
   - 仓库自带轻量 [`skill/SKILL.md`](skill/SKILL.md)，可复制到 `.claude/skills/cnki-research/` 或对应 AI 客户端技能目录，让 AI 按与代码完全一致的安全策略串行检索、查刊、下载与处理验证码。

---

## 环境要求

- Python **>= 3.11**（推荐 3.12）
- 本机已安装 **Microsoft Edge** 或 **Google Chrome**（若无桌面 Chromium 浏览器，可运行 `playwright install chromium`）
- 拥有可访问中国知网全文下载权限的校园网 / 机构账号（VPN / CARSI / 校内 IP 等）

---

## 安装

### 方式 1：从源码 / GitHub 安装（推荐）

```bash
# 使用 pip
pip install git+https://github.com/Darry-cpu/cnki-search-dl-mcp.git

# 或本地克隆后安装
git clone https://github.com/Darry-cpu/cnki-search-dl-mcp.git
cd cnki-search-dl-mcp
pip install -e .
```

### 方式 2：使用 `uv` 隔离安装（免污染全局 Python）

```bash
uv tool install git+https://github.com/Darry-cpu/cnki-search-dl-mcp.git
```

> 如国内网络访问 PyPI 较慢，可追加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

---

## 快速上手

### 第 1 步：初始化并注册到 AI 客户端

```bash
# 自动探测并写入本机已安装的 AI 客户端 MCP 配置（写入前自动备份 .bak）
cnki-search-dl-mcp setup --register-mcp

# 或仅打印配置片段自行复制
cnki-search-dl-mcp setup --print-config
```

标准 MCP 配置示例（适用于 Claude Desktop / Claude Code / Cursor / Windsurf / Antigravity / Gemini CLI / Cline）：

```json
{
  "mcpServers": {
    "cnki-search-dl": {
      "command": "cnki-search-dl-mcp",
      "args": ["serve", "--transport", "stdio"],
      "env": {
        "PYTHONUTF8": "1"
      }
    }
  }
}
```

### 第 2 步：完成一次性学校/机构登录

```bash
cnki-search-dl-mcp login
```

在弹出的浏览器窗口中完成一次知网机构登录，登录态会持久化保存在 `~/.cnki-search-dl-mcp/profiles/default`，后续无需重复登录（独立于旧版 `~/.cnki-mcp`）。

> **可选 CDP 直连模式**：如果你希望直接复用自己平时开着调试端口的 Chrome（如 `chrome.exe --remote-debugging-port=9222`），只需在环境变量中增加 `"CNKI_CDP_URL": "http://127.0.0.1:9222"` 或启动时传 `--cdp-url http://127.0.0.1:9222`，即可免登录独立档案直接复用现有会话。

### 第 3 步（可选）：安装随附 Agent Skill

```bash
# 例如安装到 Claude Code / 通用 .agents/skills 目录
mkdir -p ~/.claude/skills/cnki-research
cp skill/SKILL.md ~/.claude/skills/cnki-research/SKILL.md
```

---

## 提供的 MCP 工具一览

| 工具名 | 分类 | 说明 |
|---|---|---|
| `login` | 会话 | 打开绑定持久化档案的可见浏览器（已绕过无头抢锁） |
| `logout` | 会话 | 关闭浏览器并释放档案锁（保留登录态 Cookies） |
| `easy-search` | 检索 | 知网一框式简单检索 |
| `advanced-search` | 检索 | 知网专业结构化检索（支持主题/篇名/作者/年份/CSSCI/北大核心/排序等） |
| `get-info-from-url` | 元数据 | 根据检索结果 URL 获取文章摘要与完整题录 |
| `get-info-by-detail` | 元数据 | 按篇名/作者/刊名等字段精确定位并获取详情 |
| `list-journal` | 期刊 | 按 ISSN、年份与期号列出整期目录 |
| `search-issn` | 期刊 | 按刊名查询标准刊名与 ISSN |
| `check-journal-index` | 期刊 | 查询期刊收录数据库（北大核心/CSSCI/CSCD/SCI/EI 等）与复合/综合影响因子 |
| `download-papers` | 下载 | 批量下载知网 PDF/CAJ（自动释放检索锁 + 精确验证码/未登录判定 + 多浏览器回退 + CDP 支持） |
| `check-status` | 体检 | 检查档案、Cookies、锁状态、浏览器通道与僵尸进程（支持 `fix=true` 清理） |

---

## 命令行（CLI）用法

除了作为 MCP 服务器，本工具也可直接当作命令行工具使用：

```bash
# 1. 启动 MCP 服务器（默认 stdio；也支持 --transport http|sse 与 --cdp-url）
cnki-search-dl-mcp serve --transport stdio
cnki-search-dl-mcp serve --cdp-url http://127.0.0.1:9222

# 2. 一次性机构登录
cnki-search-dl-mcp login

# 3. 命令行批量下载（大批量推荐，避免客户端超时；默认撞码即停、不自动弹窗）
cnki-search-dl-mcp download --file urls.txt --out "./pdfs" --delay 4

# 支持 PDF / CAJ / auto（优先 PDF，无则回退 CAJ）、CDP 直连及断点续下
cnki-search-dl-mcp download --file urls.txt --format auto --cdp-url http://127.0.0.1:9222
cnki-search-dl-mcp download --file "./pdfs/failed_urls.txt" --out "./pdfs"

# 自定义单批/单日硬上限（默认单批 500 篇、单日 3000 次、达 100 次软提醒）
cnki-search-dl-mcp download --file urls.txt --batch-limit 50 --daily-limit 200

# 查看本机探测到的 Playwright 与桌面浏览器
cnki-search-dl-mcp download --list-browsers

# 4. 体检与清理孤儿浏览器 / 多余实例 / 临时目录
cnki-search-dl-mcp doctor
cnki-search-dl-mcp doctor --fix
```

---

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CNKI_MCP_HOME` | `~/.cnki-search-dl-mcp` | 知网浏览器档案根目录（默认与旧版 `~/.cnki-mcp` 隔离） |
| `CNKI_CDP_URL` | 未设置 | 可选：CDP 调试地址（如 `http://127.0.0.1:9222`），直连现有 Chrome 会话 |
| `CNKI_BROWSER_CHANNEL` | `auto` | 检索首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright`） |
| `CNKI_DL_BROWSER` | `auto` | 下载首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright` / `system`） |
| `CNKI_DL_OUT` | `~/Downloads/知网文献` | 默认 PDF/CAJ 下载保存目录 |
| `CNKI_BATCH_LIMIT` | `500` | 单批下载硬上限（到达后返回 `batch_limit_reached` 并停止） |
| `CNKI_DAILY_LIMIT` | `3000` | 本地单日下载尝试硬上限（到达后返回 `daily_limit_reached` 并停止） |
| `CNKI_DAILY_WARN` | `100` | 本地单日下载尝试软提醒阈值（仅提醒不拦截） |
| `CNKI_RATE_LIMIT_RPS` | `1.0` | 全局共享限速器每秒最大请求数（默认 1 次/秒） |
| `PLAYWRIGHT_BROWSERS_PATH` | 自动探测 | Playwright Chromium 浏览器目录 |

---

## 常见问题排查

- **客户端返回 `-32001` 超时 ≠ 下载失败**：多数 MCP 客户端单次调用约 30 秒超时，但下载器后台会继续执行并逐篇实时更新目标目录的 `download_manifest.json`（`state: "running"` / `"completed"`）。多篇下载推荐传 `background=true` 或改用命令行；遇超时请先查清单与目录，切勿反复重发整批。
- **档案锁被占用**：新版已改为启动前即时检测并明确报错（不再静默卡满 30 秒超时）；请先运行只读 `cnki-search-dl-mcp doctor` 排查并确认后再清理。
- **Playwright 缓存版本错位**：若本机存在多份 `ms-playwright` 缓存（如默认路径只有 `chromium-1259` 而当前包需要 `chromium-1248` 在 `D:\ms-playwright`），`doctor` 会直接指出错位路径——设 `PLAYWRIGHT_BROWSERS_PATH` 指向匹配缓存或直接复用桌面 Edge/Chrome 即可，无需盲目按 Playwright 提示重下 139 MB 内核。
- **验证码真/假区分**：`#tcaptcha_transform_dy` 与验证文案均已统一使用**视口相交 + 祖先 `opacity > 0.01`** 判定，排除知网预加载在 `y≈-1000000, opacity:0` 的隐藏滑块模板。
- **`advanced-search` 字段语义**：`subject`（`SU=` 主题）覆盖篇名+关键词+摘要，`keywords`（`KY=`）仅匹配作者关键词；严禁在单个中文检索字段中用空格拼接多词（会静默召回无关高被引文献，服务端现已直接拦截报错）。
- **检索链接时效**：知网 `v=` 摘要页 URL 具有时效性（约 10–30 分钟），拿到 URL 后建议尽快下载；本地搜索缓存已延长至 1 小时。
- **无头模式（可选）**：默认有界面运行以降低知网风控触发率；如需无头模式可传 `--headless` / `headless=true` 或设 `CNKI_DL_HEADLESS=1`。
- **仅放行知网官方域名**：下载器内置域名白名单校验，仅处理 `kns.cnki.net` / `*.cnki.net` 下的摘要页链接。

---

## 开发与测试

```bash
pip install -e ".[dev]"
pytest -v
ruff check src tests
```

---

## 致谢与许可

- 知网检索底层引擎基于开源项目 [sepinetam/cnki-mcp](https://github.com/sepinetam/cnki-mcp)（GPL-3.0）。
- 腾讯滑块验证码可见性检测、未登录态/下载按钮 DOM 选择器与期刊收录查询思路参考了开源项目 [cookjohn/cnki-skills](https://github.com/cookjohn/cnki-skills)（MIT）。
- 知网可见验证文案判定、CARSI/SSO 认证跳转分类、下载清单与单日频次提醒护栏思路参考了开源项目 [deathcats4/instsci-workflow](https://github.com/deathcats4/instsci-workflow)（MIT）。
- 本项目遵循 [GNU General Public License v3.0 (GPL-3.0)](LICENSE) 协议开源。请仅在拥有合法机构/个人访问权限的前提下，遵守中国知网服务条款合理使用。
