# Dear · 小墨

Dear 是面向休学、迷茫、焦虑青少年的「平行时空同龄 AI 朋友」。主 agent 的 v1 固定人格、风格、安全与输出层保留原意；v1.1 在其后追加动态场景与安全策略提示，绝不把陪伴写成老师、医生或标准答案机器。

> 当前默认官网为第三案《夜航 / NOCTURNE》正式定稿。旧首页与另外两案只保留在 `project-records/design-archive/`，不在公开站点发布目录，也没有选稿入口。正式交付记录见 [《夜航》发布验收报告](project-records/deliveries/final-nocturne/REPORT.md)，公网发布与边界见 [公网发布记录](project-records/deliveries/public-launch/REPORT.md)。
>
> **公开试用入口（2027-01-01）：** 静态官网与隐私页在 GitHub Pages：<https://xushan0425.github.io/Dear/>（`/privacy.html`）。真实注册、登录、OpenClaw 只读状态由 `docs/config.js` 指向的 SakuraFrp（樱花穿透）HTTPS 后端 `https://api.u143125.nyat.app:33760`，后台在 <https://api.u143125.nyat.app:33760/admin.html>。公网证书由樱花隧道节点提供；后端仍是部署主机上的 `127.0.0.1:8080`。这是第三方隧道承载的试用入口，不是自有域名或永久 SLA；若更换隧道地址，须更新 `docs/config.js` 并重发 Pages。

## 当前产品链路

- **网页对话**：旧应用 `index.html` 与后台继续保留；登录用户通过 `/api/chat` 与服务端记忆、版本化 agent、风险兜底交互。
- **官网与门户**：`docs/index.html` 是正式《夜航》七页官网；`docs/privacy.html` 沿用玄紫—月白—柿子橙—破晓杏的视觉语言；第七页嵌入真实 Dear 账号注册、登录、退出与 OpenClaw 只读状态。浏览器令牌只在 `sessionStorage` 中，不进入 URL 或 localStorage。
- **后台**：`docs/admin.html` 是独立瑞士国际主义运营台，使用后台专属 HttpOnly Cookie；包含总览、风险巡检、用户、会话、OpenClaw 五栏。后台不展示完整聊天正文，不保存明文管理员密码，不提供删除用户或删除风险事件的操作。
- **微信**：已改为 **OpenClaw Gateway 侧独立技术通道**，不是微信公众号自动回复，也不是 Dear 用户级专属绑定码。Dear 官网只读取部署主机的最小就绪信号，不启动扫码、不发送微信消息、不保存微信/OpenClaw 凭据，不生成任何二维码。实际流程、状态与未完成项见下文。

## 快速启动

要求 Python 3.10+（本机验证 Python 3.14）；服务端与测试仅用标准库，官网/后台无需构建或第三方字体/CDN。

```bash
cd Dear
cp .env.example .env                        # 开发模板；生产请用 deploy/dear.env.production.example
python server.py
```

- 官网：直连 Python 服务时在 `http://127.0.0.1:8080/site/` 预览正式《夜航》；按部署拓扑经 Caddy 访问时，官网默认入口是 `https://实际域名/`。
- 隐私说明：`http://127.0.0.1:8080/privacy.html`（Caddy 下为 `/privacy.html`）。
- 运营台：`http://127.0.0.1:8080/admin.html`（Caddy 下为 `/admin.html`）。
- 旧聊天应用：直连后端 `http://127.0.0.1:8080/` 仍是旧应用；按部署模板经 Caddy 访问时改到 `/app/`，根路径留给正式官网。
- 健康检查：`GET /healthz` → `{"ok":true}`

开发默认监听 `0.0.0.0:8080`，`COOKIE_SECURE=false` 仅适合同机/内网 HTTP。面向真实域名必须 HTTPS、Secure Cookie 与严格环境配置。

## 环境配置

完整说明在 [.env.example](.env.example)、[生产模板](deploy/dear.env.production.example) 与 [运维手册](deploy/README.md)。关键项：

| 变量 | 作用 |
|---|---|
| `API_URL` / `API_KEY` / `MODEL_NAME` | 直连 OpenAI 兼容模型；生产要求 HTTPS（回环测试可 HTTP）、非占位密钥。 |
| `CHAT_API_BASE_URL` / `CHAT_API_ROLE` | 可选外部回复 API 模式；非空时代替直连模型。 |
| `HOST` / `PORT` | 监听地址；生产模板在 Caddy 后只监听 `127.0.0.1:8080`。 |
| `DEAR_ENV` | 默认 `development`；`production` 启用严格拒绝策略。 |
| `DEAR_DB_FILE` | 可选 SQLite 路径；生产要求父目录已存在的绝对路径。 |
| `DEAR_HTTP_MAX_WORKERS` / `DEAR_SHUTDOWN_GRACE_SECONDS` | 有界工作线程、503 过载保护与优雅停机等待上限。 |
| `DEAR_AGENT_CORE_VERSION` | 默认 `v1.1`；`v1` 只撤回动态提示层，不关闭记忆、风险兜底与事件落库。 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 主理人后台账号；生产拒绝短密码、示例密码、与用户名相同等弱设置。 |
| `COOKIE_SECURE` | HTTPS 部署必须为 `true`。 |
| `SESSION_TTL_HOURS` / `ADMIN_SESSION_TTL_HOURS` | 普通账号与后台会话有效期。 |
| `PORTAL_ALLOWED_ORIGINS` | 仅另放独立静态门户时需要；正式官网同源，无需设置。 |
| `OPENCLAW_STATE_DIR` | 可选只读路径提示，默认 `~/.openclaw`；只检测目录存在，不读取其中文件或凭据。 |

旧 `WECHAT_*` 凭据已停用；生产配置检测到任一项会拒绝启动，避免误以为公众号回调重新生效。任何真实密码、模型 key、微信/OpenClaw 凭据都不要写进仓库、截图或日志。

## 微信：OpenClaw 技术服务流

腾讯维护的插件是 `@tencent-weixin/openclaw-weixin`，通道标识 `openclaw-weixin`，运行在独立的 OpenClaw Gateway 中。部署者在 **同一台 Gateway 机器** 安装并启用插件，再执行 `openclaw channels login --channel openclaw-weixin` 发起官方扫码，由本人用手机微信确认；登录凭据留在 OpenClaw 自己的状态目录。

Dear 侧只检测到哪一步：

1. `cli_missing`：未找到 `openclaw` 命令；门户与后台显示「尚未接入 / 未连接」，不生成码。
2. `unverified`：仅发现命令或目录；显示「待验证」，**不等于** Gateway 在线、插件启用或微信已授权。
3. 当前版本不会把只读探测结果宣称为 `connected`；真正的消息路由、模型、腾讯/OpenClaw 留存策略与撤销由 Gateway 实际配置决定。没有真实环境证据前不宣称已收发。

Dear 的 `/api/wechat/callback`、旧 `/api/portal/wechat/qr*` 与 `/unbind` 已停用并按约定返回 410；`GET /api/portal/wechat` 只返回投影后的只读状态，不含主机路径或内部探测细节。旧公众号运行时与测试归档在 `project-records/design-archive/legacy-backend-wechat/`，不是可运行入口。

## 数据与隐私

- Dear 后端 SQLite 保存普通官网账号、会话、用户主动发送的对话消息、风险摘要；每轮成功后保存本轮问答，最多把最近 20 条带入上下文，单条最多 4000 字符。
- 后台只读汇总用户/会话数量；风险巡检仅展示高风险短摘要及元数据，用于人工提醒与标记跟进，不提供诊断或紧急救援服务，也不能替代现实专业支持。
- 登录、退出与删除不是同一件事：退出只撤销 Dear 会话；OpenClaw 授权由它自己的运行环境管理；目前没有用户侧自助删除或导出，退出/全部下线不会删除账号、对话或风险记录。
- 远程模型会把所选对话内容交给模型供应商；当前试用实例的网页对话由部署主机上的小型本地模型处理。实际第三方模型、腾讯及 OpenClaw 的留存范围须以真实配置为准；不能承诺「云端完全看不见」。
- 公网试用中，GitHub Pages 只托管静态前端并可见常规访问元数据；账号与状态请求从浏览器发往 SakuraFrp（樱花穿透）第三方 HTTPS 隧道，再由部署主机上的官方 `frpc` 转到 `127.0.0.1:8080`。公网 TLS 终止于隧道边缘，第三方链路可能接触传输内容；不要把它理解为端到端加密。隧道由服务方承载，流量额度、可用性与日志规则不构成永久 SLA。 LAN 试用仍用内部 CA HTTPS。页面没有遥测、广告脚本、远程字体或第三方 CDN。

正式说明以 [docs/privacy.html](docs/privacy.html) 为准。旧阶段开发文档仍在 `project-records/development/` 仅作历史记录，其中公众号绑定、专属码与回调内容不再是当前产品链路。

## 验证与测试

```bash
PYTHONUTF8=1 python -m unittest discover -s tests -t . -v
node --check docs/assets/deck.js && node --check docs/assets/portal.js && node --check docs/assets/admin.js
```

后端单测使用隔离临时 SQLite 与本地 mock；不消耗真实模型额度、不访问外部平台。本轮实际浏览器验收不是离线 mock：脚本 [verify_release.py](project-records/deliveries/final-nocturne/verify_release.py) 通过 HTTPS 驱动真实 Chromium 桌面与手机、真实后端账号、真实 SQLite 与后台，共 147 项通过，结果见 [release_qa_result.txt](project-records/deliveries/final-nocturne/release_qa_result.txt)。

桌面/手机截图与脚本留痕位于 `project-records/deliveries/final-nocturne/`；这些是验收证据，不随官网公开目录发布。早期匿名隧道阶段留下 [verify_public_github.py](project-records/deliveries/public-launch/verify_public_github.py) 的 16 项历史记录；切换 SakuraFrp 后以 [verify_public_sakura.py](project-records/deliveries/sakura-tunnel/verify_public_sakura.py) 重新验收，结果与当前入口见 [sakura-tunnel/REPORT.md](project-records/deliveries/sakura-tunnel/REPORT.md)。后台/门户秘密不写入脚本或记录，验收用随机测试账号与测试事件保留在试用库，全部其余测试账号会话已通过后台 API 撤销；示例中出现的自伤文字是人为安全回归输入，不是真实用户事件。

## 代码结构

| 路径 | 作用 |
|---|---|
| `server.py`、`backend/server_config.py`、`backend/http_runtime.py` | 启动、生产配置校验、有界 HTTP 与优雅收尾。 |
| `backend/http_handler.py` | 静态页面、认证、聊天、后台、只读 OpenClaw 状态与已停用接口。 |
| `backend/agent_core.py`、`backend/agent/` | 兼容门面及版本、清洗、场景、风险策略、回复流水线。 |
| `backend/conversation_store.py` | 服务端记忆与风险事件存储。 |
| `backend/openclaw_status.py` | OpenClaw 只读状态探测与对外字段投影。 |
| `backend/admin_service.py`、`docs/admin.html`、`docs/assets/admin.css/admin.js` | 后台数据接口与瑞士极简运营台。 |
| `docs/index.html`、`privacy.html`、`docs/assets/nocturne.css` | 《夜航》正式官网、同视觉隐私页、演示与门户主题。 |
| `docs/assets/deck.js`、`portal.js` | 七页演示导航、动画与无障碍降级；真实 Dear 门户客户端。 |
| `deploy/` | systemd/Caddy/配置模板、SQLite 备份校验恢复工具与运维说明。 |
| `tests/`、`project-records/deliveries/final-nocturne/` | 标准库回归与实际发布验收证据。 |

## 部署与边界

- Linux VPS 模板：`deploy/README.md`。部署主机仍是 `192.168.0.115` 的用户级 systemd + Caddy LAN HTTPS `https://192.168.0.115:8443` + llama.cpp 试用模型；根证书与脚本不含私钥。
- 公网现在是 **GitHub Pages 静态官网 + SakuraFrp（樱花穿透）隧道**：部署主机上的用户级 `dear-sakura.service` 运行官方 Linux `frpc`，连接账户内专属 `dear_backend` 隧道并转发到回环 `127.0.0.1:8080`。当前是第三方平台固定 HTTPS 地址 `https://api.u143125.nyat.app:33760`，不是自有域名或永久 SLA；匿名 `localhost.run` 旧隧道已停用。后端仍没有 WAF/登录限流/管理员操作审计；正式长期上线应使用自控域名、稳定托管、边缘防护与正式模型供应商评测。
- 真实 OpenClaw Gateway、官方微信插件安装/扫码/消息往返 **仍未完成或验证**；门户与后台如实显示未接入，没有真实微信流量。
- 已按 GitHub 公网发布请求 commit（`d0d798f` 为《夜航》正式版），工作树后续新增公网验收记录见当前 `git log`。远程 `origin/main` 为 https://github.com/XuShan0425/Dear。
