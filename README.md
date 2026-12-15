# panel-metrics

本地优先的账号数据工作台：在同一套控制台里采集账号与作品/笔记快照，观察互动趋势、粉丝变化、异常、新作与爆发，并生成日报/周报。顶部一键切换平台，电脑端提供完整控制台，公开 PWA 提供抖音只读快照与离线应用壳。

## 功能

- 统一工作台：顶部在抖音 / 小红书之间一键切换，共用总览、分析、信号、报告、设置导航和同一套页面壳
- 抖音账号搜索添加、分组标签、暂停/恢复、删除与单账号采集
- 最新作品点赞、评论、分享、收藏的追加快照；播放量入库但不展示、不估算
- 粉丝精确值与千位兜底隔离，不跨来源计算增量
- 抖音总览按 1 小时 / 24 小时汇总全部账号的点赞、评论、分享、收藏与粉丝增量
- 抖音账号详情展示互动与粉丝增量趋势，默认小时增量 + 柱形图，粉丝增长默认近 24 小时，支持累计/增量、折线/柱形与时间跨度切换，并可下钻到每条在库作品
- 抖音分时趋势、异常信号、账号矩阵与详情、账号横向对比
- 抖音账号档案、作品与粉丝历史、CSV 导出、日报/周报 Markdown
- 抖音 GitHub Actions 云端采集、state 分支同步、seed 账号同步
- 小红书总览：账号粉丝、获赞与收藏、已采/总笔记汇总，支持按状态筛选和昵称/小红书号搜索；点击账号打开详情抽屉，查看账号指标、粉丝/获赞趋势以及笔记的赞/收藏/评论/分享与快照次数
- 小红书账号采集：输入主页链接/用户 ID，抓取账号资料与主页前三条笔记（可调）并补齐详情，持久化标题、作者、发布时间、正文、图片/视频、标签与点赞/收藏/评论/分享快照；封面经同源代理显示
- 飞书或通用 JSON Webhook 告警，支持级别筛选与冷却去重
- Vue 3 PWA：自绘 SVG 图表、Hash 路由、相对路径、静态数据按需加载、Service Worker 离线壳；长历史曲线超过 360 点自动等宽聚合（增量求和、累计取末值），柱形图不会随历史无限膨胀

## 环境与启动

要求：Python 3.10+、Node.js 22 LTS、Google Chrome。

```powershell
cd <项目目录>
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..

python app.py login
python app.py
```

打开 <http://127.0.0.1:8897>。

桌面快捷方式可运行 `start_panel.ps1`。如果前端产物不存在，启动器会使用已安装的 Node/npm 自动构建；服务已运行时会直接打开，不会重复启动。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File <项目目录>\start_panel.ps1
```

`data/cookie.txt` 保存抖音登录 Cookie，`data/panel_metrics.db` 保存业务数据，二者都不进入 Git。采集和登录默认共用 `data/browser_profile`；登录态异常时先关闭服务，再运行 `python app.py login`。

## 架构

```text
panel-metrics/
├── app.py                       # 唯一 Python 入口（转发到 panel_metrics.cli）
├── panel_metrics/
│   ├── config.py                # 配置读写、路径解析、Cookie 摘要、Chrome UA
│   ├── timeutil.py              # 时区与时间解析（CST/ISO/Unix）
│   ├── redact.py                # 日志脱敏（令牌、Cookie）
│   ├── db.py                    # SQLite schema、批量查询与写入（Database 类）
│   ├── collect/                 # 采集：解析、输入解析、浏览器、HTTP 直连、调度
│   │   ├── parsing.py           #   抖音接口负载解析与作品挑选（top_n + 宽限期）
│   │   ├── xhs_parsing.py       #   小红书主页卡片/详情归一化、数量与时间解析
│   │   ├── xhs_profile.py       #   小红书主页初始状态、账号资料与账号输入解析
│   │   ├── xhs.py               #   小红书主页 HTML、xhshow 签名、Cookie、限流、详情
│   │   ├── inputs.py            #   分享短链 / 主页链接 / sec_uid 解析
│   │   ├── browser.py           #   Playwright 采集、会话注入、交互式登录
│   │   ├── direct.py            #   a_bogus 签名的 HTTP 直连采集
│   │   └── runner.py            #   采集模式编排（auto/http/browser）
│   ├── insights/                # 分析：指标、分时、异常、排行、亮点、报告、健康
│   ├── jobs/                    # 采集管理器（单飞锁、进度）与后台调度
│   │   └── xhs_manager.py       #   小红书账号批次、隔离、日志与快照持久化
│   ├── hooks/                   # 集成：GitHub Actions、state 同步、seed、告警
│   ├── server/                  # 标准库 HTTP 服务：路由表、统一信封、静态资源
│   │   ├── routes/__init__.py   #   路由集中注册（正则匹配 + 参数提取）
│   │   ├── routes/xhs.py        #   小红书 API 与封面同源代理
│   │   └── responses.py         #   { ok, data } / { ok, error } 统一信封
│   └── cli.py                   # serve/login/collect/add/list/xhs-*
├── frontend/
│   ├── src/api/client.js        # 信封解包的本机 API 客户端
│   ├── src/stores/              # Pinia：数据面板（data）与交互状态（ui）
│   ├── src/router.js            # Hash 路由与懒加载页面
│   ├── src/pages/               # 总览（抖音/小红书）、分析、信号、报告、设置
│   ├── src/components/          # 应用壳、侧栏、顶栏、图表、弹窗与通用控件
│   ├── src/lib/format.js        # 数字 / 时间 / 状态的统一格式化
│   ├── src/styles/              # 设计令牌（tokens）与基础样式（base）
│   └── public/
│       ├── static-api.js        # 公开只读静态适配层（统一信封）
│       ├── manifest.webmanifest # PWA 清单
│       └── icon*.png/svg        # 应用图标
├── tools/
│   ├── export_mobile_state.py   # 导出 mobile.json + 按需趋势 JSON
│   ├── build_pwa_site.py        # 组装 dist/pwa-site 公开站点
│   └── github_actions_prepare.py# Actions 环境准备（seed 同步、Chromium 探测）
├── seed/accounts.json           # 云端初始账号清单
├── tests/                       # Python 单元测试
└── .github/workflows/           # 云端采集（collect.yml）与 PWA 发布（pwa.yml）
```

前端使用 Vue 3、Vite、Vue Router、Pinia，不依赖图表库，图表为自绘 SVG。开发时 API 请求经 Vite 代理直发本机 `/api`；公开模式由 `static-api.js` 拦截请求并从 `data/*.json` 供数，返回与本机一致的统一信封。

### 交互与视觉

界面为白色「账号数据面板」数据控制台：左侧固定导航栏 + 顶部状态条、玻璃拟态面板、等宽表格数字、薄荷绿主色。所有页面组件样式随组件走（scoped styles），设计变量集中在 `src/styles/tokens.css`。抖音和小红书共用同一套导航、标题、筛选条、统计行与表格，由顶部平台开关切换，不另设平台专属主题或独立入口。

| 路由 | 用途 |
|---|---|
| `/` | 抖音总览：1h/24h 全指标增量与全部账号明细 |
| `/xhs` | 小红书总览：账号汇总、状态筛选、账号表、账号详情抽屉与笔记下钻；与抖音共用顶部平台开关和页面壳 |
| `/analysis/:id?` | 分析工作区：分时趋势、可排序账号矩阵、账号详情抽屉（互动全指标曲线、粉丝增长曲线、折线/柱形与累计/增量切换、作品下钻、采集操作） |
| `/signals` | 信号中心：严重度卡片、异常收件箱、直达作品/账号 |
| `/reports` | 观测报告：日报/周报阅读、复制与 Markdown 下载 |
| `/settings` | 系统设置：采集运行、会话数据、云端 GitHub、告警通道 |

旧的 `/trends`、`/compare`、`/accounts` 入口会重定向到 `/analysis`，旧账号链接会落到对应账号详情。公开只读模式只有抖音视图，平台开关隐藏，`/xhs` 与 `/settings` 自动回到总览。

## 核心数据口径

- `top_n` 是总览与账号卡片的展示/统计范围，不是数据库只保留三条作品；账号详情会列出该账号全部在库作品，逐条曲线下钻不限于 `top_n`。被挤出的旧作保留配置的统计宽限，历史快照不删除。
- 快照追加写入，不覆盖历史；单次作品最多保留最新 300 条快照，写入后自动裁剪。
- 不可见播放量不能当作真实零，也不用于互动率。
- 粉丝趋势只累计同一数据源的精确值（`douyin_web`）；来源切换与异常跳变单独生成信号，跨口径不计增量。
- 「30日互动粉丝」和「粉丝指数」只在抖音 App 个人主页的粉丝页展示，公开网页接口不返回；按截图录入 `config/app_metrics.json`，总览与账号抽屉展示最新值与历史，不并入自动粉丝增量。
- 截图可批量录入：把粉丝页截图放进 `data/app_screenshots/`，`python app.py app-metric-import data/app_screenshots` 会调用 `mediakit-cli image image-ocr` 认出昵称与两个数字，按昵称匹配本地账号后写入；`--dry-run` 只预览，`--account` 用于指定账号。
- 窗口增量以开始前最后一条快照为基线；排行负增量截零，大盘趋势保留回退。
- 总览的 1h/24h 与账号/作品曲线都按小时桶聚合；账号互动合计 = 点赞 + 评论 + 分享 + 收藏，粉丝单独计量。
- 小红书按账号汇总粉丝、获赞与收藏、已采笔记和账号总笔记；笔记互动 = 点赞 + 收藏 + 评论 + 分享，均来自 `xhs_web`，与抖音数据分平台存储和展示，不合并总量。
- 小红书账号快照与笔记快照分别保留；单篇笔记最多保留最新 300 条快照，账号资料随每次采集更新。
- 面板作品 `latest/previous` 用窗口函数一次批量取；分时趋势只扫描窗口内快照，并为每条账号/作品补一条窗口前基线，不再全表回放历史。
- 新作指近 72 小时首次收录；爆发按账号自身作品中位数比较，达到 1.5 倍且新增至少 10 次互动。
- HTTP 采集保留 a_bogus 签名、参数顺序、真实 Chrome UA；风控错误不自动重试。

## 采集模式

| 值 | 行为 |
|---|---|
| `auto` | HTTP 直连优先，初始化或单账号失败时回退浏览器主页采集 |
| `http` | 只走 HTTP 直连，不打开主页 |
| `browser` | 使用 Playwright 与 Chrome profile 采集 |

HTTP 模式启动时仍读取一次浏览器会话与指纹，再生成与浏览器一致的请求（依赖 `gmssl`）。粉丝优先使用 `profile/other` 精确值；空响应时可使用千位兜底，但已有精确快照的账号不再写入兜底值。

## 小红书观察与采集

电脑端顶部切到「小红书」后进入与抖音同构的总览：账号数、粉丝合计、获赞与收藏、已采/总笔记和快照统计；账号表支持状态筛选、昵称/小红书号搜索。点击账号打开右侧详情抽屉，展示粉丝/关注/获赞与收藏/笔记数、粉丝与获赞的账号快照趋势，以及该账号最近 20 条在库笔记卡片；可对单账号采集、暂停/恢复、导出 CSV 或打开主页。顶部「更多操作」也会按当前平台切换导出与采集目标。账号添加目前通过 CLI `xhs-add` 或 `POST /api/xhs/accounts`，总览内不提供新增表单。

采集按账号维度执行：输入账号主页链接或 24 位用户 ID，抓取账号资料和主页前 N 条笔记（默认 3 条），再逐条补齐详情。

- Cookie 优先读 `data/xhs_cookie.txt`，不存在时回退 `~/.xhs_cookie`；支持 `a=b; c=d`、`Cookie:` 头和浏览器 Copy as cURL 三种格式。
- 账号资料和首页笔记卡片来自主页 HTML 的 `__INITIAL_STATE__`。主页 SSR 不需要签名，且已经包含昵称、头像、粉丝/关注/获赞与收藏、笔记数和第一页笔记；比签名 `user_posted` 接口稳定。
- 主页 HTTP 默认走 `urllib`；设置 `xhs_transport=curl_cffi` 后改用 Chrome TLS 指纹传输，只影响主页请求，解析和详情签名不变。
- 笔记详情走签名 `feed` 接口；需要 `python -m pip install xhshow`（已写入 `requirements.txt`）。详情失败只标记 `detail_ok=false`，不丢弃主页卡片，也不让整个账号失败。
- 笔记封面优先取 CDN 的 webp/JPG 预览图，经 `/api/xhs/cover?url=...` 同源代理输出，规避防盗链和 HEIC 在 Chrome/Windows 下无法显示的问题；代理只允许 `xhscdn.com` 及其子域。
- 主页取的是账号自己的笔记顺序（置顶笔记保持在小红书展示的位置），默认取前 3 条；可用 `--limit` 调整。
- 请求全局串行，默认间隔 0.8 秒 + 0～0.4 秒抖动；网络/5xx 最多重试 2 次，HTTP 461、`code=300031`、`code=-100` 等风控/登录错误不重试。
- 结果按 `runs(platform='xhs')` 批次写入 `xhs_accounts / xhs_account_snapshots / xhs_notes / xhs_note_snapshots`；笔记按 `note_id` 去重并归属 `account_id`，互动指标追加快照并保留最新 300 条。
- 早期关键词版本的 `xhs_queries / xhs_note_hits` 仅保留兼容，不再写入或作为入口。
- 日志写到 `data/logs/xhs_collect.log`，只记录账号、笔记 ID、条数和错误码，不记录 Cookie 或 `xsec_token` 原值。

```powershell
python app.py xhs-add https://www.xiaohongshu.com/user/profile/5f1c2a3b4c5d6e7f8091a2b3
python app.py xhs-add 5f1c2a3b4c5d6e7f8091a2b3
python app.py xhs-list
python app.py xhs-collect                       # 每个账号前 3 条 + 详情
python app.py xhs-collect --account-id 1 --limit 3
python app.py xhs-collect --no-detail           # 只抓主页卡片，最省请求
python app.py xhs-notes --account-id 1 --limit 3
```

## 公开只读 PWA

公开站点使用 `frontend/dist` 的应用壳与 `data/mobile.json` 核心快照（schema 2：`overview/insights(1/24)/compare/highlights/reports/followers/snapshots`）；粉丝、作品历史与账号全部在库作品分别从 `data/mobile-followers/`、`data/mobile-snapshots/`、`data/mobile-videos/{account_id}.json` 按需读取，首屏不再内嵌全量作品数组。公开 CSV 也读取按需作品文件，导出仍包含全部在库作品。

```powershell
python tools/export_mobile_state.py
python tools/build_pwa_site.py
```

产物位于 `dist/pwa-site/`。构建脚本会：

1. 使用 Node/npm 构建 Vue 前端；
2. 写入静态模式 `runtime-config.js`（`PANEL_MODE = 'static'`）；
3. 复制核心快照与按需趋势；
4. 校验相对路径、必需文件（含 `static-api.js`）和疑似 GitHub 令牌。

CI 已单独构建前端时使用 `python tools/build_pwa_site.py --skip-build`。`.github/workflows/pwa.yml` 在云端采集完成或前端/导出代码变化后组装并发布到独立仓 `panel-metrics-web` 的 `gh-pages`，需要 Secret `PWA_TOKEN`。

公开模式只提供抖音只读视图：顶部平台开关隐藏，`#/xhs` 自动回到总览；不能添加/修改账号、触发采集或发送告警（写操作统一返回「公开只读版不支持此操作」），设置页自动重定向到总览。应用壳可离线打开，但新数据仍需联网获取；安装需要 localhost 或 HTTPS。

## GitHub Actions

`.github/workflows/collect.yml` 通过 `workflow_dispatch` 执行 `python app.py collect`，从 `state` 分支恢复 SQLite，采集后更新数据库与公开快照；数据库和快照随 `state` 分支保存，日志保留在 Actions run 页面，不再上传大体积 artifact。

- 私有仓库 Secret `DOUYIN_COOKIE` 保存完整 Cookie，必须包含 `sessionid=`。
- PAT 优先从 `PANEL_METRICS_GITHUB_PAT` 读取，兼容 `GITHUB_PAT`，也可放在 `data/github_pat`。
- 页面只返回配置状态，不返回令牌、Cookie 或 Webhook 值。
- 本机可从 state 分支拉取远端数据库；默认只有远端更新时才覆盖，覆盖前备份，并保留本地分组、标签和启停状态。
- 小红书账号同样受保护：state 同步覆盖数据库后，会从本地备份恢复 `xhs_accounts`、`xhs_notes` 及其快照，避免云端旧库把本地小红书数据清空。
- 当前 `collect.yml` 只执行抖音采集；小红书账号需在本机采集，云端单写模式下不要依赖 Actions 更新小红书数据。
- 本机切到云端单写（停止本机采集）后，建议 `scheduler_enabled=false`、`collect_enabled=false`、`state_sync_on_start=true`：启动时强制以云端 state 为准（仍会拒绝覆盖远端没有的本地账号），并每 `interval_minutes` 自动拉取一次，避免本机页面停在启动时的旧数据。
- `collect_enabled=false` 时账号集合只读（新增/删除返回 409），分组、标签、启停仍可在本机维护并在启动同步后保留；需要增删账号时，临时把 `collect_enabled` 改为 `true`，完成 seed 同步后再关闭。

## 常用配置

配置位于 `data/config.json`，首次启动自动生成。

| 键 | 默认 | 说明 |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `8897` | 监听地址与端口 |
| `db_path` | `data/panel_metrics.db` | SQLite 路径 |
| `cookie_file` | `data/cookie.txt` | Cookie 文件 |
| `browser_profile` | `data/browser_profile` | 持久化 Chrome profile |
| `app_metrics_file` | `config/app_metrics.json` | App 端 30日互动粉丝/粉丝指数截图录入文件 |
| `top_n` | `3` | 最新作品展示与统计范围 |
| `video_stats_grace_hours` | `24` | 旧作退出 top_n 后的统计宽限 |
| `interval_minutes` | `30` | 后台采集间隔 |
| `jitter_minutes` | `3` | 调度随机抖动 |
| `scheduler_enabled` | `true` | 本机后台定时采集；云端单写模式设为 `false` |
| `collect_enabled` | `true` | 本机手动/后台采集总开关；只读模式设为 `false` |
| `state_sync_on_start` | `false` | 启动时从 GitHub `state` 分支强制同步；本机只读模式设为 `true` |
| `collect_mode` | `auto` | `auto` / `http` / `browser` |
| `http_parallel_workers` | `3` | HTTP 账号并发；`1` 为串行 |
| `http_profile_attempts` | `1` | 精确粉丝接口尝试次数 |
| `retry_times` | `2` | 普通错误重试次数，不含首次 |
| `user_agent` | 空 | 留空使用本机 Chrome 真实版本 |
| `github_repo` | `santadygo/panel-metrics` | Actions 仓库 |
| `github_workflow` | `collect.yml` | 工作流文件名 |
| `github_ref` | `main` | 触发分支 |
| `alert_enabled` | `false` | 启用异常告警 |
| `alert_webhook` | 空 | 飞书或通用 JSON Webhook |
| `alert_min_severity` | `warning` | `info` / `warning` / `critical` |
| `alert_cooldown_minutes` | `180` | 同异常冷却时间 |
| `xhs_cookie_file` | `data/xhs_cookie.txt` | 小红书 Cookie；缺失回退 `~/.xhs_cookie` |
| `xhs_transport` | `urllib` | 主页传输：`urllib` / `curl_cffi`（Chrome TLS 指纹） |
| `xhs_tls_impersonate` | `chrome` | `curl_cffi` 的浏览器指纹版本 |
| `xhs_note_limit` | `3` | 每个账号默认采集主页前几条笔记 |
| `xhs_request_gap_seconds` | `0.8` | 全局请求间隔 |
| `xhs_request_gap_jitter_seconds` | `0.4` | 随机抖动上限 |
| `xhs_retry_times` | `2` | 网络/5xx 重试次数 |
| `xhs_retry_backoff_seconds` | `1.5` | 重试退避基数 |
| `xhs_timeout_seconds` | `20` | 单请求超时 |
| `xhs_detail_concurrency` | `1` | 详情并发；默认串行最稳 |
| `xhs_log_path` | `data/logs/xhs_collect.log` | 采集日志路径 |

## 命令行

```powershell
python app.py
python app.py login
python app.py add "https://www.douyin.com/user/MS4wLjABAAAA..."
python app.py list
python app.py collect
python app.py collect --account-id 1
python app.py app-metric 示例账号二 --interactive 1234000 --fans-index 2789000 --at 2026-12-12
python app.py app-metrics
python app.py app-metric-import data/app_screenshots
python app.py xhs-add https://www.xiaohongshu.com/user/profile/5f1c2a3b4c5d6e7f8091a2b3
python app.py xhs-list
python app.py xhs-collect --limit 3
python app.py xhs-notes --account-id 1
```

也支持 `python -m panel_metrics`。

## API 摘要

所有 JSON 接口使用统一信封：成功 `{"ok": true, "data": ...}`，失败 `{"ok": false, "error": ...}`。路由集中在 `panel_metrics/server/routes/__init__.py` 注册。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/overview` | 账号、采集状态、健康、分组与配置摘要 |
| GET | `/api/system` | Chrome 版本、UA 与运行环境 |
| POST | `/api/accounts/search` | 搜索候选账号 |
| POST | `/api/accounts` | 添加账号（自动触发首轮采集） |
| PATCH/DELETE | `/api/accounts/{id}` | 启停、归档（分组/标签）、删除 |
| GET | `/api/accounts/{id}/followers` | 粉丝历史 |
| GET | `/api/accounts/{id}/videos` | 账号全部在库作品（含最近两条快照） |
| GET | `/api/videos/{id}/snapshots` | 作品历史 |
| GET | `/api/insights` | 1h/24h/7d 分时趋势与异常 |
| GET | `/api/compare` | 1h/12h/24h/7d 账号对比矩阵 |
| GET | `/api/highlights` | 新作与爆发 |
| GET | `/api/reports` | 日报/周报（Markdown） |
| POST | `/api/jobs/collect` | 后台采集（可指定 `account_id` / `failed_only`） |
| GET | `/api/jobs/status` | 采集进度与最近批次 |
| GET | `/api/export.csv` | CSV 导出（可按 `account_id` 过滤） |
| GET | `/api/integrations/github` | Actions 配置状态（不含令牌） |
| GET | `/api/integrations/github/runs` | 最近 Actions 运行 |
| POST | `/api/integrations/github/seed` | seed 同步到本地 |
| POST | `/api/integrations/github/sync` | 拉取云端 state 数据库 |
| POST | `/api/integrations/github/dispatch` | 触发云端采集 |
| GET/POST | `/api/integrations/alerts`、`/test` | 告警状态与测试消息 |
| GET/POST | `/api/xhs/accounts` | 小红书账号列表 / 添加主页链接或用户 ID |
| PATCH/DELETE | `/api/xhs/accounts/{id}` | 启停 / 删除小红书账号（同时删除其笔记） |
| GET | `/api/xhs/accounts/{id}/notes` | 账号笔记列表（含最新/上次快照） |
| GET | `/api/xhs/accounts/{id}/snapshots` | 账号粉丝/获赞历史 |
| GET | `/api/xhs/notes` | 全部小红书笔记（可按 `account_id` 过滤） |
| GET | `/api/xhs/notes/{note_id}/snapshots` | 单篇笔记互动历史 |
| GET | `/api/xhs/cover?url=...` | 小红书封面同源代理（仅 `xhscdn.com` 及子域） |
| POST | `/api/xhs/jobs/collect` | 后台采集（`account_id` / `limit` / `with_detail`） |
| GET | `/api/xhs/jobs/status` | 小红书采集进度、统计与最近批次 |
| GET | `/api/xhs/export.csv` | 小红书笔记 CSV（可按 `account_id` 过滤） |

## 测试

```powershell
python -m unittest discover -s tests -v
cd frontend
npm test
npm run build
```

测试覆盖存储与快照、采集解析和签名、粉丝口径、趋势与异常、排行与报告、告警、GitHub 同步、HTTP 契约、小红书解析/限流/Cookie/持久化与公开导出。前端测试覆盖静态适配层（`static-api.js`）与 Service Worker 更新/离线行为。

## 使用边界

- 仅用于本人有权查看的公开数据，控制频率并遵守平台条款。
- 抖音昵称搜索与接口可用性会受登录态和平台策略影响；候选账号必须人工核对。
- 小红书 Cookie 仅保存在本地，不进入日志或 API 响应；登录过期时先更新 Cookie，再降低频率重试。
- 非作者账号通常看不到真实播放量。
- PWA 不是原生 App，没有系统级推送；离线时不能采集或读取新数据。
