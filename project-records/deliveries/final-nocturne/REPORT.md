# Dear《夜航》正式发布验收报告

日期：2026-12-31（Asia/Hong_Kong） · 工作树：`H:/ARCHIVE/Dear` · 试用服务：`tong@192.168.0.115` · 未 commit / push

## 1. 目标与假设

**一句话：用户选定的第三案《夜航 / NOCTURNE》已经替换局域网试用站默认官网入口，并延展为同色隐私页和瑞士国际主义运营台；微信只呈现 OpenClaw 独立技术服务流的真实未接入状态。**

- 官网不再另起第四案，也不保留选稿入口。旧官网与未选的《素笺》《青绿》仅在 `project-records/design-archive/` 留档，公开 `docs/` 不含预览目录与旧提案。
- 假设用户要从受控 LAN 浏览器验收官网、隐私页、后台；管理员凭据沿用上一轮交付，绝不写仓库或日志。普通访客可自行注册测试账号。
- 真实 OpenClaw、微信公众号自动回复、二维码生成、微信消息收发均不在已验收范围；诚实展示未连接优于伪造状态。
- 本地直接启动 Python 与经 Caddy 的入口不同：本地根 `/` 仍是旧陪伴应用，正式官网在 `/site/`；部署机由 Caddy 让正式官网占根 `/`，旧应用在 `/app/`。

**直接打开（LAN 自签，浏览器可能先提示证书不受信任）：**

- 官网：<https://192.168.0.115:8443/>
- 隐私与数据说明：<https://192.168.0.115:8443/privacy.html>
- 运营台：<https://192.168.0.115:8443/admin.html>

## 2. 改动文件及用途

| 文件/目录 | 本轮改动及原因 |
|---|---|
| `docs/index.html`、`docs/assets/nocturne.css`、`docs/assets/deck.js`、`docs/assets/portal.css` | 把《夜航》提升为正式七页官网；清掉提案/选稿标识，更新三步为 Dear 注册→OpenClaw Gateway 官方接入→通道就绪后私聊；保留玄紫/月白/柿橙/破晓杏；移动端提亮封面珊瑚、收拢开始页留白、修倾听页孤字。deck.js 在用户点击按钮后继续响应方向键并保持输入控件原生行为。 |
| `docs/privacy.html`、`docs/assets/privacy.css` | 正式隐私政策，视觉与《夜航》连续。写清账号、会话、SQLite 记忆/风险、日志、OpenClaw 独立 Gateway、腾讯插件、第三方模型/工具、留存/人工删除、风险资源与公网边界。 |
| `docs/assets/portal.js` | 新门户客户端：仅同源 API、安全 DOM 文本渲染、注册/登录/显示密码/错误提示/刷新恢复/sessionStorage Bearer/单会话与全部设备退出/OpenClaw只读状态。修 restoring→auth 重复叠卡与手机登录后的滚动位置。 |
| `admin.html`、`docs/assets/admin.css`、`docs/assets/admin.js` | 新瑞士国际主义运营台：黑白、信号橙、强字重/细线/网格。真实管理员会话，五区（总览、风险巡检、用户、会话、OpenClaw），桌面/手机自适应；受控大标题换行、说明短句和手机保留关键列。 |
| `backend/openclaw_status.py`、`backend/http_handler.py`、`backend/admin_service.py`、`backend/server_config.py` | 增加只读 OpenClaw 探测与门户/后台投影；旧回调/二维码/解绑接口 410；生产模式拒绝旧 `WECHAT_*`；后台补只读状态，不读取 OpenClaw 凭据、不执行登录/发送。 |
| `tests/test_openclaw_status.py`、`tests/test_http_integration.py`、`tests/test_server_config.py` | 覆盖只读状态、字段投影、旧路径410、拒绝旧微信公众号配置，以及 portal.js 单卡替换的静态回归。 |
| `.env.example`、`deploy/dear.env.production.example`、`deploy/caddy/Caddyfile`、`deploy/README.md`、`README.md`、`PROJECT_GUIDE.md`、`CHANGELOG.md` | 改掉过时的公众号/GitHub Pages/二维码指南，写清实际拓扑、OpenClaw边界、生产配置/备份/验证与历史归档说明。 |
| `project-records/progress-nocturne-final-v1.md`、`project-records/deliveries/final-nocturne/` | 任务逐项[x]、实际证据、截图、验收脚本、挂起边界。脚本/截图不入公开 `docs/`。 |

归档并未发布：旧官网与另两案 → `project-records/design-archive/legacy-portal-v1/`、`visual-proposals-v1/`；旧 `backend/wechat/` 与对应测试/旧冒烟 → `design-archive/legacy-backend-wechat/`、`legacy-production-smoke/`。`docs/` 现在只有正式页面与所需资源。前阶段代码改动仍保留在工作树，均未 commit/push。

## 3. 微信技术服务流与隐私协议处理

**微信：从“Dear 内经公众号回调/专属码机器人”改为“OpenClaw Gateway + 腾讯维护的微信插件”。**

- 使用标识：独立 OpenClaw Gateway、`openclaw-weixin` 通道、`@tencent-weixin/openclaw-weixin`（腾讯维护）。官方文档：<https://docs.openclaw.ai/channels/wechat>。
- 官网三步：① 注册 Dear 网页账号（不用手机号/真名，不是微信授权）；② 部署者在 Gateway 机器安装/启用插件并发起官方登录，本人在同一环境用手机微信确认；③ 通道就绪后微信侧由 OpenClaw 管理，实际消息能力以 Gateway 配置为准。
- Dear 侧只读：探测 `openclaw` CLI/状态目录是否存在，投影 provider、channel_id、plugin、状态标签/说明/检查时间；不启动扫码、不调用登录、不发送消息、不读取 `~/.openclaw` 凭据内容。缺 CLI 返回 `cli_missing`，仅发现命令或目录也只算 `unverified`，不冒充 connected。
- 门户/后台当前实际显示：“OpenClaw 微信服务尚未接入 / 未连接 / CLI NOT FOUND”。没有二维码图片、canvas或“生成我的码”按钮；无 `二维码绑定→微信机器人自动回复` 话术。旧 `/api/wechat/*`、旧门户 QR/unbind 路由均410。

**隐私协议：保留必要披露，不沿用旧技术事实。**

- 首屏“先交代，再交心”：夜里安静不等于云端看不见；未接通也如实写。随后“一分钟版”三句摘要、8节详述可连续滚动，使用月白细字/珊瑚与破晓杏底，和官网同源而非旧星空模板。
- 账户/登录：用户名+密码，密码只以加盐慢哈希保存；短期门户令牌在 sessionStorage，当前标签页关闭即可能清除；不保存明文、不写 localStorage；管理员会话独立。
- 网页对话：Dear 后端 SQLite 保存主动发送的消息、最多最近20条上下文、风险摘要/元数据；默认远程模型时会把内容交给相应供应商，本试用由主机上的 Qwen2.5-1.5B-Instruct 处理；备份和运维在授权范围内可见，退出/全部下线不自动删除，目前无自助删除/导出，需主理人人工处理。
- 微信：独立 OpenClaw Gateway 会经腾讯及其配置的模型/工具，具体第三方与留存以实际配置为准；Dear 当前未部署通道，不接收微信消息；OpenClaw 授权在自身环境撤销，和退出 Dear/删除聊天不是一回事。不能承诺“所有数据本地处理，云端完全看不到”。
- 其他：风险词筛查只是提醒、不是诊断，可能漏报误报；紧急时联系现实可信任的人/紧急援助；LAN 内部 CA仅试用，公网需可信TLS；无广告/追踪脚本。

## 4. 后台管理设计

- 视觉：瑞士国际主义网格、黑白高对比、信号橙仅标记选中/优先/状态；Georgia 斜体 Dear 与紧凑大写英文副标，超大“总览/风险巡检/用户/会话/OpenClaw”标题、细分隔线、无装饰渐变。桌面固定深色左栏，手机变横向可滑五项并单列内容。
- **总览**：四格关键数（注册用户/活跃会话/近7天新增/24h到期），待跟进高风险优先卡，最近动态，最近用户，OpenClaw只读摘要与运行配置。所有值来自真实后台接口和 SQLite，无编造实时流。
- **风险巡检**：全部/待跟进/已跟进过滤；仅显示 ≤80字高风险短摘要和元数据，不展示完整对话；展示跟进人/时间。“标记已跟进”是人工记录，不删事件、不证明现实安全；新的危险表达会另建待跟进。
- **用户**：仅用户名、ID、注册时间、活跃会话数、最近登录，支持搜索；“全部下线”带确认对话框，只撤销该用户Dear官网会话，不删账号/对话/风险，不解除OpenClaw授权。
- **会话**：未过期的 Dear 官网会话及到期/剩余；退出的不再显示。手机保留会话ID、用户与登录时间等关键列，无页面横溢出。
- **OpenClaw**：黑底信号橙大区真实显示“尚未接入”；左只读证据（命令/目录检测、官网可用、连接、二维码不支持），右官方Gateway操作步骤与文档链接；底部明确不是公众号、不是 Dear 专属码授权。
- 登录：错误密码真实提示，管理员 Cookie HttpOnly/Secure/Strict，页面存储无管理员密码/令牌；没有管理员操作审计、登录限流，不应当作公网高安全运营台直接开放。

## 5. 实际测试记录

**环境：** 局域网真实 HTTPS `192.168.0.115:8443`，不是本地 mock 页面。浏览器为真实 Chromium headless（Playwright），区分桌面1366×900与手机390×844 `is_mobile/has_touch`。证据脚本/日志均在 `project-records/deliveries/final-nocturne/`。

| 项目 | 实际结果 |
|---|---|
| 后端回归 | `PYTHONUTF8=1 python -m unittest discover -s tests -t . -v` → **Ran 95 tests, OK**（`unittest_final.txt`）；Python `py_compile` 与 deck/portal/admin/config JS `node --check` 通过。 |
| 发布验收 | `verify_release.py` → **RELEASE_QA_OK checks=147**（`release_qa_result.txt`），覆盖下面全部真实浏览器行为。 |
| 入场动效连续性 | 实采集封面 rAF 帧：三行标题、太阳svg、艺术字等 opacity单调从0到1，无负值/超界/回跳；约2.1s到终态。真实截图100ms仅页眉页脚与微露引导，1.8s已完整明亮；没有白闪或元素堆叠。详见 `release_qa_result.txt` 的帧摘要/`home-debug-*.png`。 |
| 桌面导航与主题 | 真鼠标点next→ArrowRight继续、滚轮、点击圆点、锚点CTA、Home/End可用；色彩实际从玄紫 `rgb(17,15,26)` 经柿子橙 `rgb(255,115,88)` 到破晓杏 `rgb(246,233,220)`，页面切换无横溢/报错/外域请求。 |
| 减少动效 | `reduced_motion=reduce` 新上下文：标题/艺术 opacity立即1，running animations为0，仍可按钮翻页；截图 `reduced-motion-desktop.png`。 |
| 桌面注册/登录 | 正式官网真实表单注册随机 `relpc_…` 成功→错误密码提示“用户名或密码错误”→正确登录；sessionStorage仅`dear.portal.token`，localStorage无键；页面/存储不含密码；密码显示切换、input焦点边框变化真实可见。 |
| 门户只读与刷新/退出 | 仪表盘显示 OpenClaw 尚未接入/未连接；图片0、canvas0、无生成码按钮；进入仪表盘slide scrollTop归0，可滚到底阅读全部Gateway/退出说明；刷新Bearer恢复；退出只回一张登录卡，令牌清空；再次登录供后台操作。 |
| 手机真实操作 | 真触摸next翻完七页，无页面横滚 `docW=390=innerWidth`；提亮后的珊瑚封面、开始页 CTA完整在底栏上方；真实注册随机 `relmb_…`、密码遮罩、rust焦点边框/阴影、正确登录、仪表盘top0、滚到底说明可读；截图 `home-*-mobile.png`、`official-dashboard-mobile*.png`。 |
| 隐私政策 | 桌面整页约8375px、手机约12128px，`docW`分别1366/390，连续滚动可读、返回官网链接、深色夜航配色；无脚本错误/外域请求；实际截图 `privacy-firstfold.png`、`privacy-final-full.png`、`privacy-mobile-firstfold.png`、`privacy-mobile-bottom.png`。 |
| 后台真操作 | 真管理员登录取远端只读env（不打印）→错误密码提示且后台隐藏→正确登录→总览4统计→五section无pageerror/requestfailed→storages不含密码/管理员会话→风险待跟进真事件显示→点标记跟进，SQLite确认事件 acknowledged=1且非删除→确认对话框→全部下线后两测试账号旧令牌401而账号/消息/风险计数不减。 |
| 后台手机查看 | 登录后五区截图 `admin-overview/risk/users/sessions/openclaw-mobile.png`，均390宽、无页面横溢、表格只留关键列可读；破坏性操作（标记/全部下线）在桌面实测，手机已验证查看与导航。 |
| 测试后清理 | 已知 `designqa_/trial_/restart_/relpc_/relmb_` 13个合成账号全部下线成功；当前总览14个合成/历史账号、1个活跃会话属于 `@tong`（本轮未动）。6条合成高风险输入全部已标记跟进，未删除。无真实用户聊天被本脚本发送。 |
| 手动视觉复核 | 已亲看官网桌面/手机多页、正式隐私首屏与全页概览、真实门户仪表盘上下、后台五个桌面+手机截图；发现并修复叠卡、标题孤字、断词、CTA遮挡、滚动顶/底等问题；最终截图覆盖为修复后状态。 |

截图索引：正式首页 `home-{cover,meet,talk,listen,start,privacy,account}-{desktop,mobile}.png`；登录前 `home-account-desktop.png`；真实门户 `official-dashboard-{desktop,mobile}[-bottom].png`；后台 `admin-{overview,risk,users,sessions,openclaw}-{desktop,mobile}.png`、`admin-risk-open-desktop.png`、`admin-user-confirm-desktop.png`；隐私 `privacy-*.png`。

## 6. 未完成与边界

- **真实微信没有完成，也不能从本页声称可用。** 试用机未安装/未检测到 OpenClaw CLI，无 `@tencent-weixin/openclaw-weixin` 授权、腾讯扫码或消息往返证据。当前已实现的是诚实只读状态、官方流程说明和旧公众号路径停用；未来接入需要部署者实际安装并本人授权，并在新验收中验证状态源、撤销、发送/接收与第三方留存。
- 需求中的“每个 Dear 注册账号专属二维码”与 OpenClaw 官方 Gateway 侧扫码不是同一机制；当前不实现自造专属码，不把官网注册说成微信授权。若官方后续支持每用户 pairing，再按其接口设计。
- 地址是 LAN `192.168.0.115:8443` 自签 HTTPS（内部 CA），不是公网域名上线；公网需可信证书、DNS/防火墙、安全复核。旧陪伴应用仍可从 `/app/` 访问，并非新官网的一部分。
- 正式模型/供应商留存、数据跨境、质量与心理安全评测未定；当前 Qwen2.5-1.5B 是本机链路试用，不是正式输出质量。没有登录限流、失败锁定、管理员操作审计、用户自助删除/导出、正式容量/灾备演练。
- 合成测试痕迹仍在试用库（前缀见台账），且自伤摘要为安全回归输入，不是实际用户危险表达。后台全部合成事件已标记跟进；若要清空整个试用库，应停服备份后按业务决定人工处理，不能把测试数据当真实运营结论。
- 未执行 Git commit / push；本地有前序阶段未提交工作树，部署只更新到试用机应用目录。代码/模板已写回仓库；模板的 Linux 系统级 systemd/Caddy 路径仍需在全新 VPS 执行验收，当前实际运行的是用户级服务。
- 仓库根 `docs/privacy.html` 是唯一正式说明；`project-records/development/WECHAT_*` 留在归档历史，不再指导当前联调。
