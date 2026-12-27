# Changelog

All notable changes to `cnki-search-dl-mcp` are documented in this file.

## [0.4.1] - 2026-12-27

### Fixed
- **Unified visual viewport + ancestor opacity check for captcha & risk detection (T1–T4)**:
  - Replaced Playwright `locator.is_visible()` (which ignores off-screen positioning and `opacity: 0`) with a single browser-side `_JS_IS_VISUALLY_ON_SCREEN` helper shared by `has_visible_tencent_captcha`, `has_visible_captcha_text`, `has_visible_rate_limit_text`, and `has_visible_permission_denied`.
  - Requires strict viewport intersection (`r.bottom > 0`, `r.top < vh`, excluding off-screen `top < -5000`) and non-zero computed opacity (`> 0.01`) across the element and all ancestors, eliminating false-positive `captcha_blocked` aborts caused by CNKI's preloaded off-screen slider template (`y ≈ -999985, opacity: 0`).
  - Removed overly broad bare `"安全验证"` from `VISIBLE_CAPTCHA_MARKERS`.
- **Guard `advanced-search` against Chinese multi-word space concatenation (T5, T17)**:
  - Overrode `UnifiedCnkiService.advanced_search()` to raise a clear `ValueError` when `subject` or `keywords` contains space-separated Chinese terms (which CNKI silently turns into irrelevant high-cited recall), and clarified `subject` (`SU=`) vs `keywords` (`KY=`) semantics in the MCP tool docstring and `skill/SKILL.md`.
- **Live incremental manifest & background download mode for 30s MCP client timeouts (T6, T14)**:
  - `write_download_manifest()` now atomically writes `state: "running"` (with `pid`, `started_at`, `updated_at`, `summary.processed`) at batch start and after every article, switching to `state: "completed"` on exit.
  - Added `background: bool = False` to `download-papers` so multi-paper batches can launch in background and return immediately (<1s) with `PID`, live `download_manifest.json`, and `download_run.log`.
- **Search cache TTL, optional headless mode, fail-fast lock check & multi-cache Playwright diagnosis (T7–T12, T15–T16)**:
  - Extended local `SearchResultCache` TTL from 10 minutes to 1 hour (`3600s`) and documented CNKI's `v=` token freshness window.
  - Added optional `--headless` / `CNKI_DL_HEADLESS=1` / `headless: bool = False` (no longer hardcoded `False`).
  - Added fail-fast `is_profile_in_use()` check in `DesktopAwareRuntime.start()` so profile lock contention reports an explicit error instead of hanging 30s into `-32001`.
  - Added `diagnose_playwright_browsers()` in `downloader.py` + `preflight.py` to report multi-cache Chromium revision mismatches and read-only legacy `cnki-dl` (`server.py`) instances.

## [0.4.0] - 2026-12-27

### Changed & Fixed
- **Stop entire batch immediately on first captcha / rate limit / auth block**:
  - In `downloader.py`, hitting the first `captcha_blocked`, `rate_limited`, or `auth_required` immediately aborts the remaining batch (recording unattempted URLs as `skipped_after_block` in `download_manifest.json` and `failed_urls.txt`).
  - Browser engine fallback now only triggers when an engine fails to launch/connect, never retrying blocked downloads across Playwright / Edge / Chrome.
  - Separated `rate_limited`, `permission_denied`, `no_download_button`, and `download_failed` from `captcha_blocked` so missing permissions or absent download buttons are never misclassified as captcha.
  - Changed `download_papers(open_in_desktop_on_block=...)` default to `False`; when explicitly enabled, desktop tab opening is capped at 5 tabs with a 0.5s interval.
- **Default hard download brakes & process-wide shared rate limiter**:
  - Enforced default single-batch hard limit (`500`, `CNKI_BATCH_LIMIT` / `--batch-limit`) and daily hard limit (`3000`, `CNKI_DAILY_LIMIT` / `--daily-limit`, keeping the soft warning at `100`), stopping immediately upon reaching either cap.
  - Added a thread-safe monotonic `GlobalRateLimiter` (`CNKI_RATE_LIMIT_RPS`, default `1.0` req/s) and patched upstream `cnki_mcp.core.ratelimit.RateLimiter` in memory so every call shares one process-wide limiter instead of instantiating a fresh no-op limiter each time.
- **Isolated from legacy `cnki-mcp`**:
  - Changed default profile home directory to `~/.cnki-search-dl-mcp` (still respecting `CNKI_MCP_HOME`) so it does not collide with legacy `~/.cnki-mcp/profiles/default`.
  - Scoped `preflight.py` (`check-status(fix=true)` / `doctor --fix`) strictly to `cnki-search-dl-mcp` instances and its own profile directory; legacy `cnki-mcp` servers and their child browsers are never terminated.
  - Updated `client_config.py` `merge_mcp_config()` to remove conflicting legacy `cnki-mcp` / `cnki-dl` entries so only one CNKI MCP entry remains in client configs.
  - Updated `skill/SKILL.md` so AI runs read-only `check-status()` on timeouts instead of auto-running `check-status(fix=true)`, and aligned all download/captcha/journal instructions with code behavior.
- **Strict journal lookup & year-qualified indexing tags**:
  - `check-journal-index` no longer guesses the first search result when no exact match exists; it returns `exact_match=False`, `match_label="非精确匹配"`, and `candidates` for user confirmation.
  - Indexing tags in `indexed_in` / `indexed_details` now carry explicit year/edition qualifiers extracted from CNKI's inclusion records (or explicitly mark `未标明年份` when only undated badges are shown), and avoid substring false positives from `中文社会科学引文索引` → `SCI`.

## [0.3.1] - 2026-12-27

### Fixed
- **Order-agnostic CNKI abstract URL validation**: Switched from rigid `kcms2/article/abstract\?v=` regex to `urlparse` + `parse_qs` so URLs with reordered query parameters (e.g. `?uniplatform=NZKPT&v=...`) are accepted while empty/missing `v` parameters are rejected.
- **URL deduplication**: Deduplicated input URLs (preserving order) in both `service.download_papers()` and `downloader.main()` to prevent duplicate PDFs and wasted quota.
- **Concurrent quota safety & strict validation**: Added cross-process lockfile (`O_CREAT | O_EXCL` with stale-lock recovery) and `os.fsync` to `quota.py`; rejected non-positive `--daily-limit` (`<= 0`) instead of silently treating it as unlimited; clamped negative `delay` values.
- **Unified profile lock checks**: Consolidated `downloader._profile_in_use()` and `preflight.is_lockfile_held()` into `paths.is_profile_in_use()` and removed dead/thin helpers (`get_mcp_profile`, `QuotaDecision.to_dict`).
- **Journal verification detection**: Added visible verification-text check (`has_visible_verification_text`) to `journal_index.py` so text-based rate-limit pages return structured `captcha` errors.
- **CDP startup & setup**: Skipped unnecessary local profile creation when `CNKI_CDP_URL` is set, added `--cdp-url` to `setup`, fixed TOML escaping via `json.dumps`, and added Linux `microsoft-edge` orphan detection in `preflight.py`.

## [0.3.0] - 2026-12-27

### Added
- **Structured CNKI download status classification**: Distinguished `success`, `auth_required` (`.icon-notlogged` and `fsso.cnki.net`/`login.cnki.net`/CARSI/SSO redirects), `captcha_blocked` (visible Tencent slider + visible verification text), `caj_only`, `invalid_page`, `daily_limit_reached`, and `error`.
- **Download manifest & one-step resume**: Automatically wrote `download_manifest.json` and (when failures exist) `failed_urls.txt` in the target output directory, cleaning stale `failed_urls.txt` upon full success.
- **Lightweight local daily download counter** (`quota.py`): Recorded daily download attempts in `<CNKI_MCP_HOME>/download_quota.json` with a conservative soft warning at 100 attempts (`CNKI_DAILY_WARN`), optional hard cap (`CNKI_DAILY_LIMIT` / `--daily-limit`), `--no-daily-limit` override, and live display in `doctor` / `check-status`.
- **Windows + Ubuntu CI matrix & wheel audit**: Expanded GitHub Actions CI to test `ubuntu-latest` + `windows-latest` × Python 3.11 / 3.12 and verify built wheels exclude `tests/`, `.cnki-mcp`, and `.bak` files.

## [0.2.2] - 2026-12-26

### Fixed
- **Windows anonymous pipe hang on download**: Passed `stdin=subprocess.DEVNULL` and redirected `downloader` output to a temporary log file so lingering browser helpers cannot hold open stdout/stderr pipes after exit.
- **Exact Playwright Chromium revision check**: Made `ensure_browser_path()` return `None` when the installed `ms-playwright` directory lacks the exact `chromium-<rev>` required by the installed Playwright package, jumping straight to desktop Edge/Chrome.
- **Direct CNKI journal search URL & auto-expand**: Switched `check-journal-index` to `https://navi.cnki.net/knavi/journals/search?q=...&field=TI|ISSN|CN` with NFKC name normalization and automatic click on `更多介绍` to capture `ISSN`, `CN`, and full indexing history.

## [0.2.1] - 2026-12-26

### Fixed
- **Upstream `CNKI_MCP_HOME` synchronization** (`paths.py`): Synced `cnki_mcp.core.config` path constants dynamically at runtime, fixing split-brain profile paths and GitHub Actions CI failures on fresh runners.
- **Download CLI argument-injection defense**: Validated all URLs in `service.download_papers()` and passed them via a temporary UTF-8 `--file` instead of raw positional args (also preventing Windows command-line overflow).
- **HTTP/SSE transport lifecycle**: Overrode `start_network()` to bypass headless `auth.ensure_login()` deadlock and automatically restored network browser leases after `download_papers(auto_release_lock=True)`.
- **Multi-engine failure accounting**: Preserved non-retryable failures (`permanent_failures`) across browser engine fallbacks so partial failures are never overwritten as full success.
- **Strict journal URL & badge tag matching**: Validated `navi.cnki.net/knavi/detail` via `urlparse` and restricted index-tag matching to badge/inclusion sections with ASCII word boundaries (eliminating `CSSCI` → `SCI`, `CASS` → `CAS`, and nav-bar false positives).
- **Hardened runtime, downloader, preflight & client config**: Added `get_page()` tab recovery, exception-safe `close()`, PDF `%PDF-` magic-byte check, `is_visible()` button check, POSIX `ps` scanning, accurate `doctor --fix` exit codes, and venv-first CLI detection.

## [0.2.0] - 2026-12-26

### Added
- **`check-journal-index` tool**: Query CNKI journal core indexing tags (北大核心 / CSSCI / CSCD / SCI / EI / AMI / Scopus) and composite/comprehensive impact factors.
- **Optional CDP attach mode** (`CNKI_CDP_URL` / `--cdp-url`): Reuse an already-open Chrome debugging session without closing the user's browser on exit.
- **Precise DOM checks & CAJ option**: Added `#tcaptcha_transform_dy` viewport visibility check, `.icon-notlogged` detection, `#pdfDown`/`#cajDown` selectors, and `file_format="pdf"|"caj"|"auto"`.
- **Bundled agent skill**: Added `skill/SKILL.md` for Claude Code / Cursor / Antigravity best-practice workflows.

## [0.1.0] - 2026-12-24

### Added
- Initial standalone unified MCP server & CLI (`cnki-search-dl-mcp`) combining CNKI search/metadata (`cnki-mcp`), anti-deadlock runtime login, automatic lock release, multi-browser PDF downloading, preflight diagnostics (`doctor`), and multi-client MCP registration (`setup`).
