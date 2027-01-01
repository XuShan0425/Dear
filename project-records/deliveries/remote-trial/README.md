# Dear 远端试用部署记录

> 记录时间：2026-12-30（HKT）。范围：通过已有 SSH 公钥登录部署到 `tong@192.168.0.115`，供主理人在当前局域网试用。没有公网域名/公开证书，没有配置微信或外部模型凭据，也没有 commit/push。

## 1. 现在从哪里测试

| 用途 | 地址 | 状态与说明 |
|---|---|---|
| 官方门户 / 注册 / 登录 | https://192.168.0.115:8443/ | 静态官网已上线到试用路径；可注册、登录、查看微信绑定状态。未配置公众号，二维码不会生成。 |
| 隐私说明 | https://192.168.0.115:8443/privacy.html | 部署版说明；实际试用留存见本记录与后台。 |
| 真正的文字聊天入口（临时） | https://192.168.0.115:8443/app/ | 现有 `index.html` 网页聊天，与官网共用账号；官网本身当前不内嵌聊天。 |
| 管理后台 | https://192.168.0.115:8443/admin.html | 管理员用户名 `dear_admin`；初始密码只通过交付消息告知，不写入仓库；也可从远端私有配置读取。 |

- 先确认电脑与服务器在同一局域网。证书是 Caddy 内部 CA 签发，首次打开出现不受信任警告属于当前试用配置；可选择核对指纹后信任随附根证书，或仅本次继续访问。
- `/app/` 末尾保留斜杠；裸 `/app` 会 308 跳转。统一入口为 `https://192.168.0.115:8443`。
- 推荐操作：在门户注册一个自己的账号 → 打开 `/app/` 用同一账号登录 → 发送文字。不要用验收生成的 `trial_*` / `restart_*` 账号作为个人账号。

## 2. 实际部署拓扑

```text
Windows/同 LAN 浏览器
  └─ HTTPS :8443（Caddy 用户服务，内部 CA；仅 LAN 试用入口）
       ├─ /、/privacy.html 等 → ~/dear/app/docs 静态文件
       ├─ /app/ → 代理 Dear 127.0.0.1:8080，保留旧网页聊天界面
       └─ /api/*、/healthz、/admin.html → 代理 Dear 127.0.0.1:8080
Dear Python 生产模式进程
  └─ 127.0.0.1:11434/v1 → 同机 llama.cpp，Qwen2.5-1.5B-Instruct Q4_K_M，CPU，别名 dear-local
```

- 主机：`tong-ThinkPad-E450c`，Ubuntu 24.04.4 x86_64，约 7.5 GiB RAM、4 vCPU。没有改动 Docker 中既有 `natfrp-service`，也未安装系统级服务。
- 用户级 systemd，目录 `/home/tong/.config/systemd/user/`；`loginctl enable-linger tong` 已生效，四个单元均已 enabled。已亲测单独重启 `dear.service`；没有做整台主机重启或休眠恢复测试。
- 服务：`dear-llm.service`（模型，仅回环 11434 且 Bearer 校验）、`dear.service`（Dear，仅回环 8080）、`dear-caddy.service`（LAN 8443）、`dear-backup.timer`（每日用户时区约 03:30，Persistent）。
- 模型文件 `~/dear/models/qwen2.5-1.5b-q4km.gguf`，约 940 MiB，量化小模型只用于验收流程，不是生产模型选择或效果评测。此试用中聊天内容送入的是这台主机上的本地模型，不调用云端模型 API。
- 保持隐私边界：没有微信 AppID/AppSecret，没有真实腾讯收发，没有公网回调；“官网显示可用二维码/微信上线”均未验证且当前不可用。

## 3. 配置、凭据和权限

- 私有环境：`/home/tong/dear/config/dear.env`（目录 700 / 文件 600）。由主理人保留；API_KEY 是随机生成的本地网关密钥，不出现在本目录或仓库。
- 管理员：`dear_admin`；初始密码由交付消息给出。只在当前试用使用，若交付消息被他人看到请改密后重启。改密不会自动撤销旧后台会话。普通测试用户密码随机生成且未写入证据。
- 应用数据 `/home/tong/dear/data/dear.db`（目录 700 / 文件 600）；模型 600；备份目录 700。备份文件 600。未上传数据库到第三方备份服务。
- 应用副本 `/home/tong/dear/app/`：本地当前生产版 `server.py`、`backend/`、`index.html`、`admin.html`、`docs/`、`deploy/` 与项目说明；未上传 `.git`、`.env`、`dear.db`、`tests` 或 `project-records`，远端不是 git 部署。
- 本目录的非密模板：`Caddyfile`、`dear.service`、`dear-llm.service`、`dear-caddy.service`、`dear-backup.service`、`dear-backup.timer`。它们是安装到 `~/.config/systemd/user/` 的副本；不含管理员口令或 API 密钥。
- Caddy 公钥根证书另存为 `dear-caddy-root.crt`。证书主题/颁发者 `Caddy Local Authority - 2026 ECC Root`，有效期 2026-12-30 至 2036-11-07，DER 证书 SHA-256 指纹：`975d396121b1cb34b9184e6ef0d4e09b971458aaa89021f3f5fa334edf5f717a`。仅导出公钥证书，私钥未复制到仓库。
- 不要把根证书导入为可发布给公共客户端的信任锚；它只解决这台内部试用服务器的告警，正式公网需真实域名与公开受信证书。可选 Windows 当前用户信任命令（主理人自行决定）：`certutil -user -addstore Root .\dear-caddy-root.crt`。

## 4. 验收结果（实际执行）

| 验证 | 结果 | 证据 |
|---|---|---|
| 从主理人 Windows 经 LAN HTTPS 走完整流程 | **22 项 PASS**，最终 `REMOTE_TRIAL_OK checks=22 elapsed=11.9s username=trial_6b34e2d97b89` | `verify_live.py`；`smoke-live-result.txt`。包括健康、静态页、注册/Bearer/恢复、未登录后台 401、同账号 Secure Cookie、真实模型首轮/同会话次轮、自伤风险兜底与风险事件、后台标记已跟进和统计、门户 token 保持有效。 |
| 真实重启后持久化 | **9 项 PASS**，`RESTART_TRIAL_OK checks=9 elapsed=10.02s`，模型复述书名观察值 true | `verify_restart.py`；`smoke-restart-result.txt`。真正 `systemctl --user restart dear.service`；重启后三个服务 active，旧门户 Bearer 和网页 Cookie 都有效，同 conversationId 继续并回忆《海边灯塔》；不是只重载脚本。 |
| 在线备份单元 | **success**，退出码 0，BACKUP_OK，151552 字节 | `/home/tong/dear/backups/dear-20261230T105514013633Z-e7e07913.db`（600）。实际 `systemctl --user start dear-backup.service`；timer 下次约 2026-12-31 03:30。 |
| 备份只读校验与独立恢复演练 | VERIFY_OK / RESTORE_OK / 恢复副本 VERIFY_OK，integrity=ok | 将快照恢复到独立临时 target 后仅只读统计：users 4、messages 22、risk_events 3、schema_migrations 1；已验证并删除的是这个演练副本，不是生产库或正式备份。 |
| 服务、端口、权限 | 4 个单元 active 且 enabled；8080/11434 仅 127.0.0.1，8443 为 LAN 入口 | 实测 `systemctl --user is-active/is-enabled`、`ss -ltn`、`stat`。应用仅启动日志，无启动错误；此前 `curl` 经真实 IP HTTPS 实测各界面 200。 |
| 仓库边界 | 未 commit/push；未写真实凭据到仓库 | 验收脚本与结果、根证书公钥、非密单元模板作为本轮新交付记录；不把私有 env 或数据库复制回仓库。 |

### 验收过程留痕与模型观察

- 验收脚本经过三次修正后通过，均为**检查脚本假设错误**而非后端改动：① Python 解码后的中文字符数不是 UTF-8 字节数；② 后台跟进接口返回 `{event, summary}` 没有 `ok` 字段；③ `guard_reply` 的既有规则认可“紧急援助/热线”等资源词，模型原文已含“紧急援助”时不会重复追加数字热线，脚本不能只接受数字。最终一次模型原文触发追加，输出含 12356/12355/110/120。
- 失败轮次在试用库留下的 3 个 `trial_*` 风险事件均已被管理员标记已跟进（其中一轮脚本在收到 HTTP 200 后断言错；另一轮在管理员操作前停止，随后用仅面向 smoke 账号的临时脚本处理）。没有删除这些审计记录。普通 `trial_*`（3 个）和 `restart_*`（1 个）验收账号仍在库中，故后台会显示这些测试记录；当前没有待跟进 smoke 事件。
- 实际小模型回复示例：首轮“你好，小墨。我理解你现在可能感到疲倦。让我们坐下来，你慢慢说吧。”；同一会话次轮能提“今天有点累”；重启后能说出《海边灯塔》。但另一轮未经兜底的原文出现模板化建议/称呼回声，**只证明链路可用，不代表小墨的正式人格与安全回复质量已达标**。正式上线应换受控的合格模型并做真实对话评测、危机流程评审；本试用不能作为危机干预服务宣传。
- 观察到的边界：关键词 guard 是补充固定资源，不保证模型原文每次全是理想口吻；它认可“紧急援助”这类资源词。是否把规则收紧为始终附具体热线，属于后续主 agent 安全策略评审，不在这次部署中暗改。

## 5. 日常操作与恢复

```bash
# 状态与日志（在 Windows PowerShell 或远端终端）
ssh tong@192.168.0.115 "systemctl --user status dear.service dear-llm.service dear-caddy.service dear-backup.timer --no-pager"
ssh tong@192.168.0.115 "journalctl --user -u dear.service -n 60 --no-pager"

# 启停；先照顾正在聊天的用户，app 重启期间会有很短的不可用窗口
ssh tong@192.168.0.115 "systemctl --user restart dear.service"
ssh tong@192.168.0.115 "systemctl --user stop dear-caddy.service dear.service dear-llm.service"

# 手动备份（输出目录与保留数见单元）；恢复/替换须先停 dear.service，具体参数以 deploy/database_backup.py --help 为准
ssh tong@192.168.0.115 "systemctl --user start dear-backup.service && journalctl --user -u dear-backup.service -n 8 --no-pager -o cat"
```

- 应用、Caddy、llama-server 均为用户进程；model/Caddy/llama 二进制下载在 `~/dear/downloads`、`~/dear/bin`、`~/dear/llama`。未做自动更新，更新需要重新同步代码并重启，需回归。
- 备份是本机同一块盘上的非加密 SQLite 快照（归属私有）；没有异地副本或恢复演练定时任务。要真正上线至少增加加密、异机副本和定期恢复演练。
- SQLite/本地模型是单进程小规模试用架构，不能当成已做多实例、高可用、容量压测或极限故障恢复。服务重启进程是用户级 linger；整机断电/休眠恢复未实测。

## 6. 明确未完成 / 阻塞边界

- 不是公网正式上线：未配置公网域名、端口映射、公网可访问地址、公开受信 TLS，也没有在手机蜂窝网络验证。给用户的是同一局域网里的真实 HTTPS 可测试入口。
- 微信绑定尚未真实上线：缺服务号认证/权限/AppSecret/IP 白名单等实际凭据，扫码、回调、发消息只能由先前 mock 本地测试证明。官网扫码当前 unavailable。
- 模型只是 CPU 1.5B 量化试用：响应速度取决于负载，回复风格不稳定，不等于生产质量/安全评测。没有调用任何云端付费模型；若未来接云 API，隐私说明必须按真实供应商披露，不能承诺云不可见。
- 未重启宿主；未验证 Windows 浏览器手工导入根证书后的无警告状态；未做多用户并发/长时间浸泡/公网攻击测试；未安装真实微信或正式告警值班。
- 仍不 commit/push。现有交付文件与脚本只保存在本机工作树；远端服务和备份保留供用户测试。
