# Dear 生产后端部署手册（Linux · systemd · Caddy）

本手册给实际运维者使用：把 Dear Python 进程放在回环地址，由 Caddy 终止 HTTPS，把正式《夜航》官网放在站点根路径，把旧聊天应用留在 `/app/`，用 systemd 监管进程并备份 SQLite。它不替代仓库根目录的 [README](../README.md) 与后台内的只读状态说明。

> **已验证与未验证：** 仓库模板在 Windows 真实子进程、模拟上游与临时库上验证过配置校验、备份恢复和 HTTP 生命周期；当前部署主机另用用户级 systemd + 自签 Caddy，并在真实 Chromium 实测。2027-01-01 起公网试用采用 **GitHub Pages 静态官网 + SakuraFrp（樱花穿透）HTTPS 隧道**，不是下文这套长期 VPS/Caddy 拓扑。本文的 `/opt/dear`、`/etc/dear`、`dear` 系统用户模板尚未在全新 Linux VPS 上逐条执行；自有域名长期公网部署仍应使用本节模板并补齐防护。

## 1. 拓扑与边界

- `server.py`：单进程、有界线程池的 Python 3.10+ 服务；生产由 systemd 管理。
- `docs/`：正式官网（`index.html`、`privacy.html`、`assets/`），由 Caddy 直接静态托管在 `/`；不需要把整站交给模型或第三方托管。
- `admin.html`、`/api/*`、`/healthz`：Caddy 反代给 `127.0.0.1:8080`；`/app/` 是旧陪伴应用，保留可用但不作为官网入口。
- 微信是独立的 **OpenClaw Gateway + 腾讯维护的 `@tencent-weixin/openclaw-weixin` 插件**技术服务流，不是微信公众号自动回复。Dear 只读部署主机就绪信号，不启动扫码、不发送微信消息、不读取 OpenClaw 凭据、不生成二维码。安装、扫码、模型/工具和会话都在 OpenClaw 一侧；当前试用机未安装/未连接该通道。
- 同一 SQLite 库只由单实例写。应用当前没有登录/注册限流、失败锁定或管理员操作审计；这是当前公网试用的已知风险，不能把临时可用当作生产安全验收。长期上线前应补边缘防护和应用措施。

## 2. 需要准备

- 可 SSH 管理的 Linux VPS，systemd、Python 3.10+、Caddy v2；真实域名 A/AAAA 指向它，并允许 80/443 申请/续期证书。
- 发布包至少包含 `server.py`、`backend/`、`docs/`、`index.html`、`admin.html`、`deploy/`。不要携带 `.env`、真实 `dear.db`、备份、测试库或密钥。
- 经确认的模型入口：远程 `API_URL` 用 HTTPS 与真实 `API_KEY`/`MODEL_NAME`；或设置 HTTPS 的 `CHAT_API_BASE_URL`。消息会到达该模型提供方，由其保留策略约束。
- 若要接入真实微信：在独立 OpenClaw Gateway 机器按 OpenClaw 官方文档安装、启用上述插件并完成本人手机授权；不要在 Dear 填入 `WECHAT_*`，旧配置会被生产模式拒绝启动（旧回调/二维码接口返回 410）。

## 3. 代码、系统用户与目录

以下以 sudo 运维账号执行；模板假定代码在 `/opt/dear`、配置在 `/etc/dear/dear.env`、库在 `/var/lib/dear`、备份在 `/var/backups/dear`。换路径要同步改 unit 与 Caddyfile。

```bash
sudo useradd --system --no-create-home --home-dir /var/lib/dear --shell /usr/sbin/nologin dear
sudo install -d -o root -g dear -m 0750 /opt/dear
sudo install -d -o root -g dear -m 0750 /etc/dear
sudo install -d -o root -g dear -m 0750 /opt/dear/docs
sudo install -d -o dear -g dear -m 0700 /var/lib/dear /var/backups/dear
# 将审阅后的 server.py、backend/、docs/、index.html、admin.html、deploy/ 放到 /opt/dear
sudo chown -R root:dear /opt/dear
sudo chmod -R g=rX,o= /opt/dear
```

`/opt/dear` 与配置对服务用户只读；只有库和备份目录可写。代码目录里不要保留生产库或可公开的项目记录。

## 4. 生产配置与拒绝启动

```bash
sudo install -o root -g dear -m 0640 deploy/dear.env.production.example /etc/dear/dear.env
sudoedit /etc/dear/dear.env
```

模板故意保留弱密码与占位模型值；未替换时 `DEAR_ENV=production` 会打印 `Dear 拒绝启动：` 并退出 2。关键配置：

| 配置 | 生产要求 |
|---|---|
| `DEAR_ENV=production`, `HOST=127.0.0.1`, `PORT=8080`, `COOKIE_SECURE=true` | 生产强制 HTTPS 拓扑的 Secure Cookie、强管理员口令、完整模型配置、绝对库路径。程序不强制 HOST 必须回环，部署者必须自己保持回环。 |
| `DEAR_DB_FILE=/var/lib/dear/dear.db` | 绝对路径，父目录存在可写。 |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_SESSION_TTL_HOURS` | 管理员名 3..32 小写字母/数字/_/-；密码 12..128 位、非常用占位或用户名。改密同步哈希但不主动撤销已签发管理员会话；缩短有效期或受控运维撤销。 |
| `API_URL`, `API_KEY`, `MODEL_NAME` | 直连三项必填；远程 HTTPS，仅回环可用 HTTP。占位值拒启。 |
| `CHAT_API_BASE_URL` | 可选外部聊天 API，会收到未脱敏文本；非空时不要求直连三项。 |
| `DEAR_HTTP_MAX_WORKERS` | 1..128，默认 32；满载返回 503 `server_busy` 与 Retry-After，不是登录限流。 |
| `DEAR_SHUTDOWN_GRACE_SECONDS` | 0.1..120；等待 HTTP 在途收尾，不是恢复租约，也不管理独立 Gateway。 |
| `DEAR_AGENT_CORE_VERSION` | 默认 `v1.1`；`v1` 仅关闭动态场景/策略提示，不关记忆、风险兜底、落库。 |
| `OPENCLAW_STATE_DIR` | 可选；只做只读目录存在探测，默认 `~/.openclaw`。不会读取凭据目录内容。未安装 Gateway/CLI 时后台与门户如实显示 `cli_missing`/未连接，不影响网页注册。 |
| `PORTAL_ALLOWED_ORIGINS` | 可选独立前端精确 HTTPS 源；同源官网无需配置。 |

不要填写旧 `WECHAT_APP_ID`、`WECHAT_TOKEN`、`WECHAT_ENCODING_AES_KEY`、`WECHAT_QR_IMAGE_BASE_URL` 等，production 对任一项都会拒启。

## 5. 安装服务与备份

```bash
sudo install -o root -g root -m 0644 deploy/systemd/dear.service /etc/systemd/system/dear.service
sudo install -o root -g root -m 0644 deploy/systemd/dear-backup.service /etc/systemd/system/dear-backup.service
sudo install -o root -g root -m 0644 deploy/systemd/dear-backup.timer /etc/systemd/system/dear-backup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now dear.service dear-backup.timer
sudo systemctl status dear.service --no-pager
journalctl -u dear.service -n 60 --no-pager
```

- 服务使用 Python 标准库，不需要 `pip install`。模板 `dear.service` 以专用用户运行、失败自动重启、限制可写目录与内核权限，退出 2 不重启。
- `dear-backup.timer` 每天本地约 03:30（随机延迟≤10 分钟，错过补跑）调用 `dear-backup.service`：SQLite 在线备份到同目录临时文件，校验 `integrity_check` 与核心表，限权 fsync 后原子改名，保留最近 14 个本工具命名的备份。备份是同机未加密副本，不是异地灾备。
- 手动备份与校验：

```bash
sudo systemctl start dear-backup.service
sudo -u dear -g dear /usr/bin/python3 /opt/dear/deploy/database_backup.py verify /var/backups/dear/ACTUAL_BACKUP_FILE.db
```

成功标记 `BACKUP_OK`、`VERIFY_OK ... integrity=ok`。恢复前停服备份现有库；`restore --backup X --target Y --replace` 会校验备份并把旧目标及 sidecar 隔离为 `.before-restore-*`，不会自动删旧文件。

## 6. Caddy 路由与 HTTPS

模板 `deploy/caddy/Caddyfile` 默认占位 `api.example.invalid`，在 `/etc/caddy/Caddyfile` 中换成真实域名（或用 systemd 提供 `DEAR_DOMAIN`）。它负责：

- `/api/*`、`/healthz`、`/admin` 反代回 `127.0.0.1:8080`；
- `/app` → `/app/` 308，`/app/*` 去掉前缀反代给旧陪伴应用；
- 其余根路径由 `/opt/dear/docs` 文件服务提供正式《夜航》官网；
- 压缩、HSTS、nosniff、DENY frame、no-referrer，并隐藏 Server。

```bash
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

DNS/端口未通时自动证书会失败，这是外部前提。后端不做 TLS，绝不把明文 8080 暴露公网。若使用其他绝对目录，改模板 `root` 与 systemd 路径。

## 7. 上线验收

1. `GET /healthz` 为 200 `{"ok":true}`；`GET /`、`/privacy.html`、`/admin.html`、`/assets/nocturne.css` 都经 HTTPS 返回 200；`/concepts/` 等预览目录返回 404。
2. 从官网手机与桌面完成注册、错误密码提示、正确登录、刷新恢复、退出；登录页只显示 OpenClaw 只读状态，无二维码图片、无生成二维码按钮。CLI 未装应明确显示未接入/未连接。
3. 后台管理员登录、总览、风险巡检、用户、会话、OpenClaw 五区；管理员会话 Cookie 为 Secure/HttpOnly；页面源码与浏览器存储不含管理员密码。
4. 用测试账号注册与登录后，在后台“全部下线”，确认该账号旧令牌失效、账号/对话/风险记录未被删除；不要拿真实用户做破坏性测试。
5. 跑自动验证（项目工作目录）：`PYTHONUTF8=1 python -m unittest discover -s tests -t . -v`。当前本地期望 95 项后端测试通过；局域网端到端记录见 `project-records/deliveries/final-nocturne/release_qa_result.txt`。

## 8. 当前试用机差异与限制

- 部署主机（192.168.0.115）采用 `tong` 用户级 systemd + linger，代码 `/home/tong/dear/app`、配置 `/home/tong/dear/config/dear.env`、数据 `/home/tong/dear/data`；Caddy 自签 LAN HTTPS `:8443`。模型是主机上的 llama.cpp + Qwen2.5-1.5B-Instruct Q4_K_M，仅验证链路，不代表正式模型质量与安全评测。
- 公网静态官网是 GitHub Actions 部署的 Pages（`docs/`）；当前公网 API 是 SakuraFrp（樱花穿透）账户内专属 TCP 隧道 `dear_backend`，部署主机的用户级 `dear-sakura.service` 运行官方 Linux `frpc`，把节点的 HTTPS 流量转到回环 `127.0.0.1:8080`，并加载 `*.u143125.nyat.app` 的节点证书。前端 `docs/config.js` 写当前固定入口 `https://api.u143125.nyat.app:33760`；若重建隧道、换节点/端口或域名，必须同步更新并重发 Pages。访问令牌只在部署主机 `~/dear/config/sakura.env`（0600）或 Windows 服务私有配置中，不入库。隧道由第三方承载，可能接触传输内容，公网 TLS 终止于其边缘，不等同端到端加密；流量额度、节点、可用性与日志政策不保证永久 SLA。旧匿名 `dear-public-tunnel.service` 已停用。
- OpenClaw 未安装/未连接，没有真实微信授权、入站消息或发送验证。界面中的 Gateway 步骤只是官方流程说明；Dear 后端不接收微信消息。
- 尚未完成自有公网域名/长期可信后端证书、WAF、登录限流与管理员审计、用户侧删除/导出和正式供应商决策。当前公开试用已有合成测试账号/风险事件（见发布记录），上线前请备份、审阅并清除不应公开的数据。
