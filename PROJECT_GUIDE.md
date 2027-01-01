# Dear 项目介绍与使用启动教程

本文介绍如何让用户、主理人与开发者查看并运行当前版本。Dear 是面向休学、迷茫、焦虑青少年的“平行时空同龄挚友”AI 对话产品；主 agent 仍是核心资产，当前视觉正式方向为《夜航》：从玄紫夜色、柿子橙接话到破晓杏的真实门户。

## 1. 当前组成

- 正式官网：`docs/index.html`，七页渐进叙事（封面、认识、开口、被听见、怎么开始、数据去哪、真实门户），以键盘、鼠标/触摸、圆点或按钮翻页。`docs/assets/deck.js` 是纯静态演示引擎，不调用模型。
- 隐私与数据说明：`docs/privacy.html`，沿用《夜航》玄紫/柿橙/破晓杏配色，详细说明 Dear 账号、SQLite、日志、OpenClaw Gateway、第三方模型、留存人工删除和风险提示边界。
- 真实门户：官网第 07 页 `#account`，`docs/assets/portal.js` 处理注册、登录、刷新恢复、单会话退出与只读 OpenClaw 状态。普通账号只通过 Bearer 令牌保存在当前标签页 `sessionStorage`；密码不写浏览器存储。
- 新瑞士国际主义运营台：`admin.html` + `docs/assets/admin.css`、`admin.js`。黑白与信号橙，桌面/手机均无页面横溢。包含总览、风险巡检、用户、会话、OpenClaw。管理员登录 Cookie 为 HttpOnly/SameSite Strict，Secure 由 `COOKIE_SECURE` 控制。
- Python 标准库 + SQLite 后端：`server.py`、`backend/`。旧陪伴聊天应用仍在根目录 `index.html`，保留现有聊天、记忆、风险初筛与 v1.1 agent；它不再是经 Caddy 对外时的官网入口。
- 公网试用：GitHub Pages 发布 `docs/` 静态文件，`docs/config.js` 把门户 API 指向 SakuraFrp（樱花穿透）HTTPS 隧道 `https://api.u143125.nyat.app:33760`；部署主机的用户级 `dear-sakura.service` 运行官方 Linux `frpc`，把账户内 `dear_backend` 隧道转发到 127.0.0.1:8080。Pages 自身不能运行 Python/SQLite，不能从这里登录后台；后台是樱花隧道的 `/admin.html`。

## 2. 微信技术服务流：OpenClaw，不是公众号自动回复

微信方向已改为独立 **OpenClaw Gateway + 腾讯维护的微信插件 `@tencent-weixin/openclaw-weixin`** 技术服务流。三步分别是：

1. 在官网注册/登录 Dear 账号；网页不用手机号、真名或微信密码。
2. 部署者在运行 OpenClaw Gateway 的机器安装、启用腾讯维护的插件，并在同一台机器发起官方登录流程，由本人手机扫码确认。网页不生成二维码，也不接收或保存腾讯授权凭据。
3. 通道就绪后，微信侧会话、发送接收与模型/工具配置由 OpenClaw 管理；Dear 只读部署主机的就绪证据并诚实展示，不自动启动扫码、不发送微信消息、不读取 OpenClaw 凭据。

当前试用部署主机（局域网与临时公网隧道指向同一处）没有安装/检测到 `openclaw` CLI，微信插件未连接。官网与后台实际显示“OpenClaw 微信服务尚未接入 / CLI NOT FOUND / 未连接”，不显示假二维码；微信消息不会进入 Dear 的 SQLite。真实微信授权与收发尚未验收。OpenClaw 官方文档：<https://docs.openclaw.ai/channels/wechat>。

旧微信公众号自动回复、回调与二维码实现已停止作为对外流程并归档在 `project-records/design-archive/legacy-backend-wechat/`。旧 `/api/wechat/callback`、`/api/wechat/qr` 等路径返回 410；生产环境填写任何旧 `WECHAT_*` 变量会被配置校验拒绝。历史表中可能仍有旧测试数据，不用于新流程。

## 3. 本地运行

需要 Python 3.10+（开发机已验证 Python 3.14；无第三方运行依赖）。可选 Node.js 仅用于 JS 语法检查，不是运行前提。

```bash
cd /你的路径/Dear
# Linux/macOS/WSL 用 python3，本机 Windows 的命令是 python
python server.py
```

- 直连 Python 时的官网静态预览：`http://127.0.0.1:8080/site/`；正式隐私页：`/privacy.html`；运营台：`/admin.html`；旧聊天应用：`/`。
- 经 Caddy 按部署模板访问时：官网 `/`，隐私 `/privacy.html`，后台 `/admin.html`，旧应用 `/app/`。
- 本机内存中的模型或上游服务需要真实 `.env`；不要把 `.env`、API key、管理员密码写进仓库、截图或日志。

开发最小 `.env` 参考 `.env.example`：设置 `API_URL`、`API_KEY`、`MODEL_NAME`；或只设置外部聊天 `/api/v1/chat/respond` 入口 `CHAT_API_BASE_URL`。模型没配好时网页注册/门户仍可工作，但旧聊天应用无法生成回复。

常用可选变量：

```dotenv
DEAR_ENV=development
HOST=127.0.0.1
PORT=8080
DEAR_DB_FILE=/absolute/path/to/dear.db
DEAR_AGENT_CORE_VERSION=v1.1
DEAR_HTTP_MAX_WORKERS=32
DEAR_SHUTDOWN_GRACE_SECONDS=5
COOKIE_SECURE=false     # 仅本机 HTTP 开发；HTTPS 生产必须 true
OPENCLAW_STATE_DIR=/home/your-user/.openclaw
```

`OPENCLAW_STATE_DIR` 仅用于检查目录/CLI 是否存在，不读取其凭据内容；配置不存在时状态为未连接。生产要求绝对 DB 路径、强管理员密码、Secure Cookie、HTTPS 远程模型/回环模型；占位值会以退出码 2 拒启且不打开数据库。具体见 `deploy/README.md`。

## 4. 使用说明

### 4.1 访客：先读，再注册

官网从“世界很吵，你可以小声一点。”开始，每页只讲一件事。可用左右方向键 / PageUp / PageDown / Home / End，底部圆点、前后按钮或鼠标滚轮翻页；手机上左右轻扫。点击后继续按方向键仍可翻页，不需要先点空白。输入框内方向键、空格不抢；系统开启“减少动态效果”时内容立即显示且导航保持可用。

隐私摘要写清：后端 SQLite 保存账户、对话与风险摘要；每次最多带入最近 20 条上下文。OpenClaw 微信私聊独立由 Gateway 处理并经腾讯及其配置的模型/工具；Dear 当前未部署该通道，网页不生成二维码。退出 Dear 只撤销登录，OpenClaw 授权在自身环境解除；记录不自动删除，目前没有用户自助删除/导出。

### 4.2 门户：注册、登录与只读状态

到第 07 页“见面”，点“去注册一个”或页签切换；用户名 3–32 位英文字母/数字/`_`/`-`，密码 8–128 位。注册成功后回登录页，用刚设置的账号密码登录。密码有显示/隐藏切换；错误会保留用户名并显示中文提示。

登录后页面显示 Dear 官网账号、部署主机报告的 OpenClaw 只读状态、Gateway 官方步骤说明、刷新检查、退出登录、退出全部设备。网页无微信二维码、无生成二维码按钮、无微信密码输入；退出不删 Dear 聊天/风险记录，也不解除 OpenClaw 授权。“退出全部设备”使用确认框，不只清本地显示。手机表单较长可上下滑动，登录成功自动回到账号面板顶部。

### 4.3 旧陪伴聊天应用

根路径旧应用用于文字陪伴，交互与 agent v1.1 记忆/风险策略保留。它不在新官网视觉范围内，不用于微信授权。曾经旧公众号自动回复已停用。

### 4.4 主理人运营台

浏览器打开 `/admin.html`，使用部署环境中的管理员账号。五个区：

- **总览**：注册用户、活跃会话、近 7 天新增、24 小时内到期；待跟进高风险提醒、最近动态、运行配置与 OpenClaw 未接入摘要。
- **风险巡检**：全部/待跟进/已跟进筛选；只读高风险短摘要（≤80 字符）、风险类别、关联元数据与跟进人/时间。点“标记已跟进”只记录人工处理，不删事件；出现新危险表达会新建待跟进。标签不是诊断，筛查会漏报误报，紧急情况先确认现实安全并联系当地紧急援助（如 110/120、12356/12355）。
- **用户**：只展示身份、注册时间、活跃会话数，不展示密码、邮箱或聊天正文；支持搜索和“全部下线”。确认对话框会说明：撤销该用户在全部设备的 Dear 官网会话，但保留账号、对话和风险事件，不解除 OpenClaw 授权。
- **会话**：当前未过期官网会话，ID、用户、创建/到期时间和剩余；不列已退出或过期。
- **OpenClaw**：只读证据与诚实边界。黑/白/信号橙大标题显示“OpenClaw 微信服务 / 尚未接入”时，CLI 未装或未连接；不会显示假连接或二维码。官网只报告就绪，不启动扫码/不发消息/不读凭据。

退出后台只结束管理员浏览器会话；管理操作当前没有独立审计日志，后台不提供完整聊天下载。管理员改密码同步哈希，但旧管理员会话依靠到期或受控运维撤销。

## 5. 验证

以下命令在项目根目录；Windows 本机用 `python`，Linux/macOS/WSL 用 `python3`。

```bash
PYTHONUTF8=1 python -m py_compile server.py backend/*.py backend/agent/*.py tests/*.py
node --check docs/assets/deck.js
node --check docs/assets/portal.js
node --check docs/assets/admin.js
PYTHONUTF8=1 python -m unittest discover -s tests -t . -v
```

当前后端回归套件期望 95 tests OK；已移除停用的公众号协议/运行时测试并归档历史文件。某次 Windows 套件可能偶发已有 socket 噪音，单个测试及下一次全量通过；以实际退出码和最终日志为准。

局域网试用机真实 Chromium 验收入口：`project-records/deliveries/final-nocturne/verify_release.py`，输出 `release_qa_result.txt`（147 checks）与截图。覆盖真实桌面/手机导航、rAF 动效、减少动效、注册/登录/退出/刷新、主题颜色切换、输入框焦点、OpenClaw只读状态、隐私页、后台真实管理员登录与风险跟进/全部下线。含合成测试账号与风险输入，不接真实微信/正式模型提供商。

## 6. 故障排查

- **端口占用**：改 `PORT`，或找到占用进程后停止；不要并行运行多个写同库的 Dear。
- **模型调用失败**：核对 `.env` 的 API 地址/密钥/模型名、网络与上游日志；API key 仅留服务端，不要打印。门户注册与只读状态不依赖模型可用。
- **登录后又掉线**：生产 HTTPS 需 `COOKIE_SECURE=true`；门户令牌只在当前标签页 `sessionStorage`，关闭标签或退出后清除。旧陪伴应用 Cookie 与后台 Cookie 独立。
- **后台全部下线后号码又出现**：用户可重新登录；此操作不是封禁，也不删账号/对话/风险。
- **官网显示未接入**：这是当前诚实状态。需要部署者另在 OpenClaw Gateway 机器安装 CLI/插件、启动官方扫码；仅在 Dear 配环境变量不会安装 Gateway，也不能伪造连接。
- **页面字体或动效不同**：动效在 `prefers-reduced-motion: reduce` 下关闭；不同系统字体回退略有不同，截图以真实 Chromium 为准。
- **后台误报或没事件**：初筛为关键词/正则，不替代专业评估；后台标记已跟进只记录人工动作，不证明现实安全。

## 7. 部署与当前边界

- 公网静态官网：<https://xushan0425.github.io/Dear/>，隐私 <https://xushan0425.github.io/Dear/privacy.html>（GitHub Pages HTTPS；`docs/config.js` 指向临时后端）。
- 公网后端与后台：<https://api.u143125.nyat.app:33760/admin.html>。公网 HTTPS 由 SakuraFrp 节点提供证书并转到部署主机的 `dear-sakura.service`（官方 `frpc`），再到回环 127.0.0.1:8080；Windows 本机已装的樱花客户端只保留原有 dsh，不承载 Dear。该地址由樱花账户隧道固定而非每次随机会话生成，但仍是第三方平台承载，额度、节点与可用性受其规则和部署主机在线状态约束，不是自有域名或永久 SLA；后端仍无 WAF 或登录限流。旧 `dear-public-tunnel.service`（localhost.run）已停用。
- 局域网入口：<https://192.168.0.115:8443/>（LAN、自签证书）。官网根 `/`，隐私 `/privacy.html`，后台 `/admin.html`，旧应用 `/app/`。实际为用户级 systemd/linger。
- 试用模型：本机 llama.cpp + Qwen2.5-1.5B-Instruct Q4_K_M；仅链路测试，不是正式质量或安全评测。远程模型会把内容交给供应商。
- Dear 服务端保存账号、会话、对话、风险摘要与只读状态观测；管理员/主机运维在授权范围内可见数据。没有用户自助删除/导出或正式留存到期；退出/解绑不自动删除。备份为同机未加密副本，需要另行保护。
- OpenClaw 与真实微信消息流未安装、未连接、未收发实测。微信若启用，消息必经腾讯及 OpenClaw 配置的模型/工具；不能宣称“云端完全不可见”。
- 当前没有登录限流/锁定、管理员操作审计、正式公网压测。已开源静态托管并通过 SakuraFrp 提供公网访问，但不代表永久生产的能力、容量或合规承诺。公网账号/状态请求经 SakuraFrp 第三方隧道，TLS 终止于其边缘；详见 docs/privacy.html v1.2。

## 8. 二次开发入口

- 改官网动效/主题：`docs/assets/nocturne.css`（色彩与版式变量）、`docs/assets/deck.js`（翻页状态机，保持无第三方依赖）。
- 改门户/后台 UI：`docs/assets/portal.js`、`docs/assets/admin.js`、`docs/assets/portal.css`、`docs/assets/admin.css`；数据合同在后端 `/api/portal/*`、`/api/admin/*`。
- 改行为策略：`backend/agent/{versions,pipeline,scenes,policy,sanitize}.py`，不要随意改写核心人格文本。
- 改微信接入方向：先设计 OpenClaw Gateway 的正式接口与授权/留存边界；Dear 现状是只读探测，不提供可复用的公众号机器人接入。
- 部署与备份：`deploy/README.md` 与 `deploy/` 模板。提交前更新 CHANGELOG 与交付记录，不把密钥、真实密码或用户原始对话放入仓库。
