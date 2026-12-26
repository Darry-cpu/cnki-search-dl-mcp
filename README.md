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
2. **精准状态分类，零误报**
   - 精准区分 `success`、`auth_required`（`.icon-notlogged` 未登录标记及 `fsso.cnki.net` / `login.cnki.net` / 高校 CARSI/SSO 认证跳转）、`captcha_blocked`（`#tcaptcha_transform_dy` 视口可见检测 + 可见验证文案）、`caj_only`（仅 CAJ 无 PDF）、`invalid_page`、`daily_limit_reached`；并对落地 PDF 做 `%PDF-` 文件头硬校验。
   - 每次下载自动生成 `download_manifest.json` 结构化清单；若有失败项自动生成 `failed_urls.txt`，支持直接 `--file failed_urls.txt` 一键断点续下。
   - 内置轻量本地日下载频次计数（默认仅在达 100 次时温和提醒，可选配置 `CNKI_DAILY_LIMIT` / `--daily-limit` 硬上限防止校园网出口触发知网风控）。
3. **自动释放档案锁 & 可选 CDP 直连现有 Chrome**
   - 默认模式：调用 `download-papers` 时自动先安全关闭检索浏览器释放 `~/.cnki-mcp/profiles/default` 档案锁，让下载器直接继承完整机构 Cookies。
   - **可选 CDP 模式**：设置 `CNKI_CDP_URL=http://127.0.0.1:9222`（或传 `--cdp-url`），直接复用你日常已开启校园 VPN / 已登录知网的 Chrome 窗口，零锁冲突且退出时不会关闭你的浏览器。
4. **多桌面浏览器自动回退（免下载 139 MB 内置 Chromium）**
   - 自动探测本机已安装的 Microsoft Edge / Google Chrome / Playwright Chromium。
   - 遇到知网安全验证或频控时自动按浏览器链分级切换重试；若仍受限，可自动调用本机日常桌面浏览器打开剩余链接供人工完成验证下载。
5. **一键客户端注册 & 随附 `SKILL.md`**
   - `cnki-search-dl-mcp setup --register-mcp` 自动识别并安全合并写入 Claude Desktop、Claude Code、Cursor、Windsurf、Antigravity、Gemini CLI、Cline、MiMoCode 等客户端配置（自动备份 `.bak`）。
   - 仓库自带轻量 [`skill/SKILL.md`](skill/SKILL.md)，可复制到 `.claude/skills/cnki-research/` 或对应 AI 客户端技能目录，让 AI 按最佳实践串行检索、查刊、下载与处理验证码。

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

在弹出的浏览器窗口中完成一次知网机构登录，登录态会持久化保存在 `~/.cnki-mcp/profiles/default`，后续无需重复登录。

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

# 3. 命令行批量下载（大批量推荐，避免客户端超时）
cnki-search-dl-mcp download --file urls.txt --out "./pdfs" --delay 4 --open-in-desktop

# 支持 PDF / CAJ / auto（优先 PDF，无则回退 CAJ）、CDP 直连及断点续下
cnki-search-dl-mcp download --file urls.txt --format auto --cdp-url http://127.0.0.1:9222
cnki-search-dl-mcp download --file "./pdfs/failed_urls.txt" --out "./pdfs"

# 可选单日硬上限（默认不限，仅达 100 次软提醒）
cnki-search-dl-mcp download --file urls.txt --daily-limit 50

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
| `CNKI_MCP_HOME` | `~/.cnki-mcp` | 知网浏览器档案根目录 |
| `CNKI_CDP_URL` | 未设置 | 可选：CDP 调试地址（如 `http://127.0.0.1:9222`），直连现有 Chrome 会话 |
| `CNKI_BROWSER_CHANNEL` | `auto` | 检索首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright`） |
| `CNKI_DL_BROWSER` | `auto` | 下载首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright` / `system`） |
| `CNKI_DL_OUT` | `~/Downloads/知网文献` | 默认 PDF/CAJ 下载保存目录 |
| `CNKI_DAILY_WARN` | `100` | 本地单日下载尝试软提醒阈值（仅提醒不拦截） |
| `CNKI_DAILY_LIMIT` | 未设置 | 可选：本地单日下载尝试硬上限（达到后返回 `daily_limit_reached` 并中止） |
| `PLAYWRIGHT_BROWSERS_PATH` | 自动探测 | Playwright Chromium 浏览器目录 |

---

## 常见问题排查

- **检索连续超时**：运行 `cnki-search-dl-mcp doctor --fix` 清理重复服务实例或孤儿浏览器进程。
- **下载提示未登录（`.icon-notlogged`）**：运行 `cnki-search-dl-mcp login` 完成机构登录，或通过 `CNKI_CDP_URL` 直连已登录的日常 Chrome。
- **下载提示仅提供 CAJ 格式**：部分早期文献在知网无 PDF 按钮，传入 `--format caj` 或 `file_format="auto"` 即可下载 CAJ。
- **命中腾讯滑块验证码**：默认开启 `open_in_desktop_on_block=true` 会自动交由桌面浏览器打开供人工完成拼图验证下载。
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
