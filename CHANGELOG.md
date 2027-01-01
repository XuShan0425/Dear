# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog, and versioning is currently maintained as milestone-style project history.

## [Unreleased]

### Changed — 公网后端迁至 SakuraFrp（2027-01-01）
- 新增账户内专属 SakuraFrp 隧道 `dear_backend`（ID `30370374`，节点 `[BETA]济南三线PLUS6`，HTTPS 公网端口 `33760`）并绑定 `api.u143125.nyat.app`；部署主机新增用户级 `dear-sakura.service`，运行官方 Linux `frpc`，转发到回环 `127.0.0.1:8080`，系统证书由节点加载并有效。访问令牌仅存部署主机权限 `0600` 的环境文件与本机服务私有配置，不进入仓库、日志或公开页面。
- `docs/config.js` 的 `apiBase` 改为 `https://api.u143125.nyat.app:33760`，提交 `32db03c` 推送 `main` 后 GitHub Pages 部署成功；旧匿名 `dear-public-tunnel.service` 已停用并设为 disabled。Windows 上原有樱花 `dsh` 隧道未修改，Dear 由部署主机独立 `frpc` 承载。
- 隐私说明升级为 v1.2：将第三方传输方更新为 SakuraFrp（樱花穿透），说明公网 TLS 终止于其边缘、可能接触元数据/传输内容、不等同端到端加密、无永久 SLA；旧 v1.1 与匿名隧道记录保留为历史，不再是当前事实。
- 新增 `project-records/deliveries/sakura-tunnel/verify_public_sakura.py`：不忽略 TLS 错误，从真实 GitHub Pages 经樱花端点完成 22 项真实 Chromium 检查——注册、登录、OpenClaw 只读未连接、无假二维码、会话存储、退出、隐私 v1.2，以及公网后台真实管理员登录/总览/退出；随机公网测试账号已退出。证据与边界见该目录 `REPORT.md` 和 `public_sakura_result.txt`。

### Added — 公网发布与 GitHub Pages（2027-01-01）
- 将《夜航》正式版与交付记录推送到公开仓库 `XuShan0425/Dear` 的 `main`（首个发布提交 `d0d798f`）；GitHub Actions「Deploy static portal to GitHub Pages」构建和部署成功，Pages 以 workflow 模式启用并强制 HTTPS：<https://xushan0425.github.io/Dear/>。
- 新增公网后端链路：用户级 `dear-public-tunnel.service` 用 localhost.run 免费 SSH 反向隧道把公网 HTTPS 转到部署主机的 `127.0.0.1:8080`；`docs/config.js` 配置该公网 API 地址，后端默认精确 CORS 允许 GitHub Pages 源。Cloudflare Quick Tunnel 尝试返回 429，相关失败配置仅留本地证据、未启用。
- 新增 `project-records/deliveries/public-launch/verify_public_github.py`：真实 Chromium 从 GitHub Pages 完成跨域注册、登录、OpenClaw 只读状态、无二维码、标签页令牌、退出、隐私页等 16 项检查通过；`_public_motion_check.py` 实测 Pages 动画终态可达。证据、报告与部署单元文件见该目录。
- 隐私说明升级为 v1.1（2027-01-01）：明确区分 GitHub Pages 静态访问、localhost.run 第三方隧道可见边界、Dear 后端 SQLite 与部署主机模型；更新适用部署、保存与安全限制，不沿用「局域网/云端完全看不见/端到端加密」等不实表述。

### Added — 《夜航》正式发布与 OpenClaw 方向（2026-12-31）
- 将《夜航》从视觉提案提升为正式官网 `docs/index.html`：玄紫深夜 → 柿子橙接话 → 破晓杏真实门户，七页渐进叙事；去除了提案编号、选稿入口和旧公众号二维码/绑定步骤。旧版官网与另两套提案仅归档在 `project-records/design-archive/`，不进入公开静态站。
- 新增正式同色隐私页 `docs/privacy.html` / `assets/privacy.css`：账号会话、SQLite 对话/风险、日志、OpenClaw 独立 Gateway、腾讯插件与第三方模型、保留/人工删除、风险与公网边界；写明“尚未接通的地方也如实写”。
- 新增瑞士国际主义运营台 `admin.html`、`assets/admin.css`、`assets/admin.js`：黑白/信号橙、桌面与手机自适应，总览、风险巡检、用户、会话、OpenClaw 五区；真实管理员会话、搜索、风险筛选/标记跟进、全部下线确认与只读状态。
- 新增 `backend/openclaw_status.py` 与门户/后台只读投影：`openclaw`、`openclaw-weixin`、`@tencent-weixin/openclaw-weixin`，诚实区分 `cli_missing` / `unverified` / 连接状态，不声称实际微信可用、不运行 CLI、不读 OpenClaw 凭据、不启动扫码、不发送消息。
- 新增/重写门户客户端 `docs/assets/portal.js`：注册、登录、错误提示、sessionStorage Bearer、刷新恢复、单会话/全部设备退出、OpenClaw 只读仪表盘、无假二维码；浏览器存储不含密码。
- 新增后端契约回归 `tests/test_openclaw_status.py`，并扩展 HTTP 集成与生产配置测试；最终后端套件 95 个用例通过。新增真实局域网发布验收脚本与 147 项 Chromium 通过记录（官网、隐私、后台、OpenClaw只读、真实注册/登录/退出、主题切换、动效、键盘/触摸、减少动效、后台风险与下线）。

### Changed
- 微信方向由旧微信公众号机器人改为独立 OpenClaw Gateway 微信技术服务流；Dear 官网/后台只报告就绪，不提供公众号自动回复、网页微信登录或专属绑定二维码。旧 `backend/wechat/`、旧前端门户、旧相关测试/冒烟移入归档，不再参与运行时和测试发现。
- `backend/server_config.py` 在生产模式拒绝旧 `WECHAT_*`，说明其已停用；部署模板、`.env.example`、README、部署手册与项目指南改用 `OPENCLAW_STATE_DIR` 只读探测和 OpenClaw 边界。
- `deploy/caddy/Caddyfile` 与说明改为官网静态根 `/`、后台/API 反代、旧应用 `/app/`；本地直连 `server.py` 仍为旧应用 `/`、新官网 `/site/`。
- 后台视觉统一为瑞士网格、强字重层级、细线表格与清晰状态；风险说明、最近动态、会话说明与 OpenClaw 标题按真实文案调整断行与可读性。
- 门户旧 `restoring` 卡片改为整体替换；手机登录成功自动回到仪表盘顶部，聊天/授权/退出说明可完整滚动。

### Fixed
- 修复门户从 restoring → auth、切换登记/登录页签或退出后重复追加卡片的问题：统一 `replaceChildren`，真实截图与断言仅一张卡。
- 修复桌面鼠标点击翻页按钮后焦点留在按钮，紧接方向键被误忽略的问题；现在仅输入控件/空白键的按钮/链接保留原生行为，方向键与 Page/Home/End 可连续翻页。
- 修复手机《夜航》封面透明叠加后珊瑚偏灰、逐步新文案使开始页 CTA 低于底栏、手机倾听页孤字换行；调整移动透明度、留白和字号并真实验收。
- 修复 OpenClaw 后台大标题自动拆开“微信”、检查说明标签竖排；用受控短语换行与不收缩标签，保留完整只读状态语义。

### Notes — 本里程碑取代下文旧描述中的当前状态
- 下方条目保留第一阶段/旧公众号阶段开发历史，其中“当前微信流程”“129 tests”“smoke_e2e/smoke_production”“GitHub Pages 官网”等不应再作为现行运行指南；以本节、README、PROJECT_GUIDE 与 deploy/README 为准。
- 真实外部边界：OpenClaw CLI/插件在试用机未安装、未连接，未做真实微信授权、入站消息或发送；没有公网域名/可信证书。试用模型是本机 Qwen2.5-1.5B-Instruct Q4_K_M，仅测链路。
- 试用库仍保留历史测试账号和合成高风险测试摘要（relpc/relmb/designqa/trial/restart 前缀，均非实际用户危险表达），全部合成事件已标记跟进；测试账号的活跃会话已撤销，未删除账号/消息/风险，未动用户 @tong。
- 本里程碑在本地与部署主机完成后，已应用户上线请求推送到 GitHub `main` 并启用 Pages；公网访问当前依赖第三方免费临时隧道，不是长期生产上线。登录限流/管理员审计、正式模型与数据留存决策、用户删除/导出及实际 OpenClaw 接入仍未完成。

### Added
- 新增 VPS 部署形态下的后台管理页面与后台接口。
- 新增主 agent 核心层 `backend/agent_core.py`，集中管理人格层、风格层、安全层与版本号。
- 新增项目协作规范 `AGENTS.md`。
- 新增项目说明与启动文档 `PROJECT_GUIDE.md`。
- 新增外部聊天 API 适配入口 `backend/external_chat_api.py`。
- 新增可版本化的主 agent 核心 `backend/agent/`：`v1.1` 在固定人格、风格、安全、输出文案不变的前提下，按当轮消息追加场景与安全策略提示；保留 `v1` 作为动态提示回滚档。
- 新增八类场景识别（自我怀疑、焦虑发慌、情绪低落、睡眠困扰、学业压力、家人冲突、同伴关系、日常分享）与确定性风险初筛（一般情绪困扰、自伤风险、伤害他人风险），并增加高风险回复的求助/安全资源兜底。
- 新增服务端聊天记忆：SQLite `conversations` / `messages`，按用户与会话隔离，保存成功的问答，每轮最多带入最近 20 条消息。
- 新增高风险事件存储、10 分钟同会话同类别去重、后台列表与标记已跟进接口，以及后台风险巡检面板。
- 新增回复系统第一阶段自动化测试 `tests/`，覆盖 agent、记忆/事件和 HTTP 集成，共 64 个用例。
- 文档补充服务端记忆、版本回滚边界、风险巡检局限和开发/测试说明。
- 新增微信公众号文字绑定第一阶段：`backend/wechat/` 配置校验与脱敏、官方签名与 AES-256-CBC 回调解密、XML 安全解析与防重放去重、access token 缓存、临时带参二维码与受权换图、客服文字发送、SQLite 绑定/挑战/入站/出站与周期清理、同进程后台 worker。
- 新增门户普通账号注册/登录/退出/全部退出，门户专用 Bearer 令牌与精确来源 CORS；每账号专属可轮换二维码、绑定状态、解绑和后端同源 `/site/` 静态预览。旧网页、后台和聊天接口保留。
- 新增 `docs/` 纯静态响应式官网与隐私页、`docs/config.js` API 地址配置及 `.github/workflows/pages.yml` 的 GitHub Pages 构建部署工作流；公开静态资源不含后端秘密或聊天数据库。
- 新增 `project-records/development/WECHAT_PORTAL.md`、`WECHAT_RETENTION.md`、阶段进度台账、独立复核与模拟集成证据；记录真实公众号、HTTPS 回调、Pages 上线及模型留存选择等外部挂起项。
- 新增可复现并已实跑的 `tests/smoke_e2e.py`：启动真实 `server.py` 子进程、独立临时 SQLite 与本地模拟上游，验证门户注册和 Bearer 会话恢复、二维码取图、签名回调绑定、三轮微信文字（动态场景、服务端记忆、高风险资源兜底）、风险巡检待跟进/已跟进及临时库持久化；21 项检查通过，证据为 `project-records/deliveries/smoke_e2e_result.txt`。
- 新增服务器后端运行层：`backend/server_config.py` 校验 `DEAR_ENV=production` 的管理员、数据库、HTTPS/Cookie、来源、模型及可选微信配置，错误只列变量名与修正方向；`backend/http_runtime.py` 提供有界工作线程、满载 JSON 503 `server_busy`、`Retry-After: 2` 与首次信号触发、幂等的 graceful shutdown 管理。
- 新增运维资产：`deploy/database_backup.py` 提供 SQLite 在线备份、只读完整性/核心表校验、按名称与留存数轮转、需显式替换的停服恢复；`deploy/dear.env.production.example`、`deploy/systemd/`（主服务、备份服务/定时器）、`deploy/caddy/Caddyfile` 与中文 `deploy/README.md` 组成 Linux VPS 部署包。
- 新增生产阶段自动化回归：`tests/test_server_config.py`、`test_http_runtime.py`、`test_auth_registration.py`、`test_database_backup.py` 与 `tests/smoke_production.py`；全量回归最终 129 个用例，真实 production 子进程冒烟 29 项检查通过，输出在 `project-records/deliveries/smoke_production_result.txt`。

### Changed
- 项目从 Cloudflare Worker 业务逻辑逐步迁移到 VPS Python 服务架构。
- 聊天编排逻辑改为通过 agent core 统一组装消息。
- 首页与聊天交互页面做了较大幅度调整。
- `.env.example` 补充了后台与部署相关配置示例。
- `README.md` 更新为 VPS 部署模式说明。
- `/api/chat` 改走 `prepare_turn` / `finalize_reply` 流水线；成功回复保存到服务端，已有服务端记忆时不再采用客户端 history，仅全新会话首轮迁移旧缓存。
- `/api/chat` 响应补充规范后的 `conversationId`；前端在成功响应后将它写回当前账号的本地存储，避免本地标识非法时每轮都新建服务端会话。
- `/api/chat` 增加输入校验：消息清洗后最多 4000 字符、历史最多 20 条且单条 4000 字符、请求体最多 512 KiB（足以容纳 20 条最大长度旧缓存的多字节 JSON）。
- `DEAR_AGENT_CORE_VERSION` 与 `DEAR_DB_FILE` 成为正式配置项；启动入口先加载 .env，再初始化读取这些配置的模块。
- `backend/agent_core.py` 改为兼容门面，固定层文案、版本查询、动态规则与消息组装拆入 `backend/agent/`；旧调用仍可导入原版本常量与两个构建函数。
- 首页关于本地缓存的说明改为「服务端保存最近聊天、浏览器缓存展示与首次迁移」，退出登录不删除服务端记录；后台风险面板启用真实统计与操作。
- `.env.example` 将外部 API 地址改为默认注释，补充 agent 版本与数据库路径说明；`README.md`、`PROJECT_GUIDE.md` 同步新结构与使用边界。
- 生产更新不改变主 agent 固定人格/风格/安全/输出文案、既有聊天格式或微信业务语义；本阶段影响的是启动校验、HTTP 并发/停机、注册错误响应与运维备份恢复，新增 503/配置退出 2 属兼容性扩展。
- 微信文字接入复用 `backend.chat.fetch_chat_reply` 与现有正式记忆/风险策略；绑定文字进入绑定自身的 WeChat 会话，媒体只请求暂不支持提示，不调用模型。高风险回复仍经过资源兜底后再分段发送。
- 微信协议层放宽到合法签名/密文 XML 最大 128 KiB、Content 最大 16000 字符，以便安全确认超过业务上限的报文；worker 清洗后仍按 4000 字符业务上限固定温和拒绝，不送模型。
- `server.py` 启动先加载普通与微信配置，凭据齐全才启动 worker；数据库以兼容旧库的增量迁移新增微信四表及队列归属字段，不改写或删除已有用户、正式对话与风险事件。队列迁移用 `schema_migrations` 永久版本标记并在显式写事务中完成；首次运行归属隔离版本时，无论归属列原本是否已存在，都终止当时归属不明（`NULL/NULL`）的活动入站/出站任务、清空临时正文并记 `failed/legacy_unowned`，历史终态行不清理。
- 官网和后端文档更新微信配置、二维码换图网关、精确 CORS、数据处理清单与发布步骤；明确远程模型、腾讯平台、VPS/运维及 GitHub Pages 的实际可见边界。
- `server.py` 的启动顺序改为加载 `.env` → 严格校验生产配置 → 导入并初始化数据/业务模块 → 启动有界 HTTP 与可选微信 worker；生产配置错误退出 2 且不创建数据库、不监听；停机按 `DEAR_SHUTDOWN_GRACE_SECONDS` 等待 worker 后关闭线程池，再恢复信号处理器。
- 注册服务区分用户名唯一约束冲突与数据库运行错误：前者仍 409，普通 SQLite 故障回滚并返回受控 503，未知异常回滚后继续抛出，避免把数据库故障误报成“用户名已存在”。
- `.env.example`、README、PROJECT_GUIDE、CHANGELOG 与开发/留存文档同步生产变量、启动/停机、HTTP 503、备份恢复、权限和真实上线缺口；明确回环 `HOST` 是部署模板要求，应用并不自动拒绝所有非回环绑定。

### Fixed
- 修复旧前端发送消息时把刚追加的当前用户消息再次放进 `history`、导致首轮迁移重复当前消息的问题。
- 修复同时命中自伤与伤害他人风险时，追加第一类安全资源后漏检第二类资源的问题；现在基于模型原始回复分别判断。
- 修复已标记跟进的事件在去重窗口内可能吞掉后续新危险表达的问题；现在新命中会新建待跟进事件，旧跟进记录保留。
- 修复上游或外部 API 返回 `HTTPError` 时错误响应流未显式关闭的问题，避免失败路径积累未释放连接。
- 修复新提示词流水线只接收字符串定制内容、导致旧 `build_system_prompt` 调用传入逐行字符串列表时丢失补充内容的问题；同时兼容字符串、字符串列表与生成器。
- 调整请求体上限：原先 64 KiB 会误拒 20 条最大长度、多字节文本的合法首轮迁移，现为 512 KiB 并增加回归测试。
- 修复微信二维码取图网关：官方业务 API 默认换图使用 `https://mp.weixin.qq.com/cgi-bin/showqrcode`，仍支持受控自定义网关或单独覆盖。
- 修复解绑或重绑后旧队列可能串账号的问题：入站/出站持久化目标用户与该次绑定代次；解绑撤销本绑定未终结项并清空正文；worker 在调用模型、入队和发送前校验固定归属，迟到结果不得写入或发给新绑定。
- 修复归属迁移的幂等缺口：不能再以两列是否已存在判断旧库已隔离；即使数据库曾由中间版本只补列、未清队、无版本标记，首次运行本版仍会一次清扫旧 `pending/sending` 等归属不明活动任务，之后凭标记跳过，不误伤新版正常未绑定任务。直接旧结构升级与中间版半迁移均有回归测试。
- 修复真实签名/加密的 4001 字文本在协议层被误拒为 400 的边界：现在可先合法确认入队，再由 worker 按业务上限给出固定温和回复；明文与安全模式均有回归。
- 出站客户端补充边界说明：本层不自动重试；上层发件箱对可重试错误有界重试，网络结果不确定时可能重复送达。
- 修复服务器启动时先导入数据模块、可能在拒绝错误配置前就创建空数据库的问题；校验失败现在不触碰数据库。
- 修复注册遇到一般数据库异常被误报为 409 且未显式回滚的问题；现在仅唯一约束冲突报 409，一般数据库错误回滚并报 503。

### Removed
- 移除旧的 Worker 业务文件与 `wrangler.toml` 主流程依赖。

### Notes
- 这是为后续重构 Dear 回复系统（记忆、场景、数据清洗、策略层）建立的 Git 基线版本。
- 从本次开始，建议每次功能改动都同步更新本文件，按 `Added / Changed / Fixed / Removed` 维护。
- 本次是回复系统第一阶段，不代表完整生产安全能力：风险筛查基于关键词/正则，只作提醒，可能漏报误报，不替代专业评估与人工跟进；后台标记不删除事件。
- `DEAR_AGENT_CORE_VERSION=v1` 只关闭动态场景/策略提示的注入，不会关闭服务端记忆、风险兜底或事件落库；外部 Web API 模式的风格与提示词由外部服务决定。
- 服务端保存成功的原始问答且没有自动过期，每轮最多带入最近 20 条消息作为上下文；高风险事件另保存标签、最多 80 字符摘要与关联信息。退出登录或清本地缓存不会删除服务端数据，当前尚无用户侧删除/导出与管理员操作审计。
- 第二阶段交付是本地可运行实现、模拟平台测试和上线准备，不代表腾讯资质/真实扫码/公网回调已通过，也未创建真实凭据、commit、push 或启用 Pages。
- 微信隐私不能说成“所有数据都在本地，云端完全看不到”：文字必经腾讯平台，默认模型/外部 API 会收到未脱敏内容，VPS 运维或备份可读 SQLite，GitHub Pages 只托管静态站且可能有访问日志；安全模式只保护回调链路。
- 微信队列当前只自动续跑 pending。领取后成为 processing 的入站或 sending 的出站若因崩溃、强杀或停机等待内未完成，重启不会自动恢复，可能保留原正文直到下一次 48 小时过期清理；worker 未运行时清理也暂停。解绑不能撤回腾讯侧记录或已进入网络发送的请求，有限重试也可能重复送达。
- 旧库首次启用队列归属隔离是保守安全策略：除了真正旧结构的遗留任务，早先补列中间版本新建但尚未完成、归属为 `NULL/NULL` 的未绑定任务也可能被清扫一次；正式用户、对话、风险记录、绑定和历史终态行保留。该清理发生在启动阶段，升级前建议备份数据库并停止旧进程。
- 生产阶段交付是可在 Linux VPS 部署的后端包与本地验证，不是已部署服务：没有可用真实 VPS 凭据，未在真实 Linux 实机验证 systemd、Caddy、证书、POSIX 权限/fsync、真实模型或腾讯平台；上线须按 `deploy/README.md` 验收，部署前不得写“已上线”。
- 生产拓扑为单机单 Dear 进程持有 SQLite，HTTP 上限只限制并发，不提供多实例高可用、登录/注册限流、管理员操作审计或完整的外部平台 SLA；队列仍是 pending-only 恢复，停机 grace 不是任务租约。
- 备份工具输出未加密的本机副本，不是异地容灾；模板 timer 需安装并实测，备份不含腾讯/模型侧内容。恢复仅用于停服维护并需显式替换，旧库/旁文件隔离保留，不自动删除；外部平台数据不会随本地恢复回滚。
- 生产模式同步同名管理员密码哈希不会撤销该管理员已有会话；当前无单独的全部后台会话撤销命令，缩短 TTL/等待过期或受控运维处理，不应把改密当作即时踢下线。
