# cnki-search-dl-mcp

[![Python >=3.11](https://img.shields.io/badge/python-%3E%3D3.11-blue.svg)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

**知网（CNKI）检索 + 多浏览器 PDF 下载一体化独立 MCP 服务器与命令行工具**。

将知网文献检索（基于 [`cnki-mcp`](https://github.com/sepinetam/cnki-mcp)）与多浏览器风控回退 PDF 下载、档案锁自动协调、健康体检打包为**单个开箱即用的 MCP 服务**，无需手工修改源码补丁、无需维护两个分开的 MCP 服务、无需在检索和下载之间手动 `logout`。

---

## 核心特性

1. **单服务一体化（检索 + 下载 + 体检）**
   - 内置全部检索与元数据工具：`easy-search`、`advanced-search`、`get-info-from-url`、`get-info-by-detail`、`list-journal`、`search-issn`、`login`、`logout`。
   - 内置全文下载与体检工具：`download-papers`、`check-status`。
2. **自动释放档案锁（零手动切换）**
   - 调用 `download-papers` 时，若检索浏览器正在占用 `~/.cnki-mcp/profiles/default` 单例锁，服务自动先安全关闭检索浏览器释放档案锁，让下载器直接继承完整机构登录 Cookies。
3. **运行时自动防自锁，无需手改 site-packages**
   - 在运行时自动绕过上游 `auth.ensure_login()` 的无头预检抢锁问题，消除反复 30 秒超时。
   - 首次启动自动初始化 `~/.cnki-mcp/profiles/default` 与 `config.json`。
4. **多桌面浏览器自动回退（免下载 139 MB 内置 Chromium）**
   - 自动探测本机已安装的 Microsoft Edge / Google Chrome / Playwright Chromium。
   - 遇到知网安全验证、滑块验证码或频控时，自动按浏览器链分级切换重试；若全部自动通道仍受限，可自动调用本机日常桌面浏览器打开剩余链接供人工完成验证下载。
5. **一键客户端注册 & 命令行批量下载**
   - `cnki-search-dl-mcp setup --register-mcp` 自动识别并安全合并写入 Claude Desktop、Claude Code、Cursor、Windsurf、Antigravity、Gemini CLI、Cline、MiMoCode 等客户端配置（自动备份 `.bak`）。
   - 大批量下载支持命令行 `cnki-search-dl-mcp download --file urls.txt`，不受 MCP 单次调用超时限制。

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

### 第 3 步：重启 AI 客户端即可在对话中使用

重启客户端后，即可直接向 AI 提问，例如：
- 「用知网检索近五年关于数据产权的 CSSCI 核心期刊论文」
- 「把刚才筛出的前 5 篇论文 PDF 下载到 `~/Downloads/知网文献/数据产权`」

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
| `download-papers` | 下载 | 批量下载知网 PDF（自动释放检索锁 + 多浏览器风控回退 + 桌面浏览器接管） |
| `check-status` | 体检 | 检查档案、Cookies、锁状态、浏览器通道与僵尸进程（支持 `fix=true` 清理） |

---

## 命令行（CLI）用法

除了作为 MCP 服务器，本工具也可直接当作命令行工具使用：

```bash
# 1. 启动 MCP 服务器（默认 stdio；也支持 --transport http|sse）
cnki-search-dl-mcp serve --transport stdio

# 2. 一次性机构登录
cnki-search-dl-mcp login

# 3. 命令行批量下载（大批量推荐，避免客户端超时）
cnki-search-dl-mcp download --file urls.txt --out "./pdfs" --delay 4 --open-in-desktop

# 查看本机探测到的 Playwright 与桌面浏览器
cnki-search-dl-mcp download --list-browsers

# 直接指定浏览器通道（auto / msedge / chrome / playwright / system）
cnki-search-dl-mcp download --file urls.txt --browser msedge --open-in-desktop

# 4. 体检与清理孤儿浏览器 / 多余实例 / 临时目录
cnki-search-dl-mcp doctor
cnki-search-dl-mcp doctor --fix
```

---

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CNKI_MCP_HOME` | `~/.cnki-mcp` | 知网浏览器档案根目录 |
| `CNKI_BROWSER_CHANNEL` | `auto` | 检索首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright`） |
| `CNKI_DL_BROWSER` | `auto` | 下载首选浏览器通道（`auto` / `msedge` / `chrome` / `playwright` / `system`） |
| `CNKI_DL_OUT` | `~/Downloads/知网文献` | 默认 PDF 下载保存目录 |
| `PLAYWRIGHT_BROWSERS_PATH` | 自动探测 | Playwright Chromium 浏览器目录 |

---

## 常见问题排查

- **检索连续超时**：运行 `cnki-search-dl-mcp doctor --fix` 清理重复服务实例或孤儿浏览器进程。
- **下载提示未触发 PDF 下载**：
  1. 确认已完成机构登录（`cnki-search-dl-mcp login`）；
  2. 部分早期文献在知网仅提供 CAJ 格式而无 PDF；
  3. 遭遇知网滑块/安全验证时，开启 `open_in_desktop_on_block=true`（默认开启）会自动交由桌面浏览器打开供人工完成验证下载。
- **仅放行知网官方域名**：下载器内置域名白名单校验，仅处理 `kns.cnki.net` / `*.cnki.net` 下的摘要页链接。

---

## 开发与测试

```bash
pip install -e ".[dev]"
pytest -v
```

---

## 致谢与许可

- 知网检索底层引擎基于开源项目 [sepinetam/cnki-mcp](https://github.com/sepinetam/cnki-mcp)（GPL-3.0）。
- 本项目同样遵循 [GNU General Public License v3.0 (GPL-3.0)](LICENSE) 协议开源。请仅在拥有合法机构/个人访问权限的前提下，遵守中国知网服务条款合理使用。
