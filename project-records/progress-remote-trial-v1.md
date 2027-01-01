# Dear 远端试用部署 — 任务台账

- 用户请求：在已有 SSH 目标 `tong@192.168.0.115` 上配置，提供主理人现在可以测试的入口。
- 工作范围：真实远端 Linux 配置、运行和验收；不 commit/push，不上传私有配置/数据库到仓库。详细操作和限制见[交付说明](deliveries/remote-trial/README.md)。
- 完成定义：①真实服务运行且有可访问入口；②能注册/登录/聊天并保留会话；③后台/风险功能可用；④重启与备份恢复有实跑证据；⑤明确未上线边界并保留运维资料。

## 1. 任务块与勾选（最终状态）

| 块 | 实际价值贡献（事前判断） | 完成情况与证据 |
|---|---|---|
| P1 目标机勘察与安全接入 | 先确认能登录、端口和资源，避免在错误主机工作或动到已有 Docker 服务。 | [x] 免密 SSH 成功；确认 Ubuntu/用户级 systemd/linger、资源、已有 natfrp 不动；没有 sudo 绕权。记录见交付说明 §2。 |
| P2 运行资产与试用模型 | 在没有现成模型凭据时先让文字链路真实可测；把模型留在本机以不引入云供应商。 | [x] llama.cpp CPU + Qwen2.5-1.5B-Instruct Q4_K_M 下载/校验加载；Dear 当前版本与官方门户静态资源同步至 `~/dear/app`；密钥未入仓库。 |
| P3 生产配置与用户服务 | 把本地可部署包变成实际运行的服务，保持数据/配置私有权限。 | [x] `dear-llm.service`、`dear.service`、`dear-caddy.service`、`dear-backup.timer` 安装且 enabled；127.0.0.1:11434/8080、LAN 8443；配置 600/目录 700、SQLite/模型/备份权限检查通过。 |
| P4 LAN HTTPS 入口 | 给用户可打开的真实网页，不把“本地验证通过”当成已可测试。 | [x] Caddy 内部 CA、`/` 官网、`/privacy.html`、`/app/` 临时文字页、`/admin.html`、`/api` 同源网关真实可达；取证脚本检查静态页/安全头并由主理人 Windows 机器访问。公网入口不在本块承诺，见 B-101。 |
| P5 全链路功能验收 | 证明不是只起了端口：注册、会话、两轮模型、风险兜底、后台可操作。 | [x] [live 结果](deliveries/remote-trial/smoke-live-result.txt)：22 项 PASS，真实 HTTPS + 真模型 + SQLite + 风险事件落库/跟进；微信如实返回不可用。 |
| P6 重启持久化 | 证明会话不是仅存在进程或浏览器；验证真实重启后还能继续。 | [x] [restart 结果](deliveries/remote-trial/smoke-restart-result.txt)：9 项 PASS；实际重启 dear.service，Bearer/Cookie 保持，次轮回忆书名。 |
| P7 备份与恢复演练 | 证明有可恢复的磁盘副本，而不仅写了运维命令。 | [x] 安装的备份单元实跑成功，151552 字节；verify 成功；恢复至独立临时库再 verify，行数吻合，清理临时 target；正式备份保留。 |
| P8 交付与边界收口 | 让主理人能自己打开、管理、理解风险，保持仓库/远端状态可审查。 | [x] 交付说明、公开根证书、非密 unit 模板、可复跑脚本和日志已留本地；清理临时操作脚本；不 commit/push。主理人实际浏览器点击与后续试用反馈待用户，不伪造已验收。 |

## 2. 挂起 / 阻塞登记（不伪装成已上线）

- **B-101 公网入口与受信证书**：当前只开放到同一局域网的 `https://192.168.0.115:8443`，不含公网 DNS/端口映射/公网受信证书或手机蜂窝验证。解除条件：提供可用的公网域名/入口方案并确认是否继续对外开放及安全边界。
- **B-102 真实微信平台**：无认证服务号、AppSecret、权限、IP 白名单，未配置微信环境；门户二维码当前不会生成。需真实凭据和公网 HTTPS 回调后另做平台验收。
- **B-103 正式模型与安全评审**：本机 1.5B 量化模型只解除“没有模型可测”的阻塞；未做供应商选择/生产质量、人格风格与危机响应评测。解除条件：明确的正式模型来源/数据策略与评测；不能把试用回复当正式上线质量。
- **B-104 整机重启与正式容量**：仅实测 dear.service 重启和备份服务；未做宿主重启/休眠恢复、多用户并发、长时间浸泡、公网攻防或异地备份。用户级 linger 已开启但不能替代实测。
- **B-105 主理人客户端体验反馈**：主理人 Windows 机器已实际经 LAN HTTPS 请求验证；根证书已提供但未导入系统信任库，也未做真人浏览器点击验收。需由用户打开链接试用；内部证书警告是已知试用边界。

## 3. 执行日志（保留失败与修正）

- 2026-12-30：完成目标机勘察，确认此前本地服务器交付没有现成远端部署；选择不改 Docker/系统级目录的用户服务方案。
- 2026-12-30：下载安装 Caddy 2.11.9、llama.cpp b13368、官方量化模型；确认服务运行、端口和权限。Caddy 自动尝试安装根证书不获 sudo 权限，但内部 CA 已生成且 HTTPS 正常工作；未绕过授权。
- 2026-12-30：主理人 Windows 机器直接 HTTPS 请求静态页/healthz 返回 200；模型/应用仅监听回环。
- 2026-12-30：`verify_live.py` 初跑因脚本把 UTF-8 字节长度用于解码字符串断言失败，修正阈值；未改服务端。
- 2026-12-30：下一轮走到后台跟进后断言错，实际 HTTP 200 且服务返回 `{event, summary}` 无 `ok`；修正脚本并保留审计事件。
- 2026-12-30：模型某次自伤高风险原文已含“紧急援助”，既有 guard 不重复附加固定热线；脚本最初只接受数字而失败。按真实 guard 资源词契约修正脚本，最终复跑原文仅一般安慰时由 guard 附加具体热线。该质量观察纳入风险与后续。
- 2026-12-30：临时清理脚本仅将 script 生成且仍 open 的 trial 风险事件通过管理员 API 标记已跟进；`trial_smoke_open_after=0`，记录未被删除。
- 2026-12-30：最终 live 22 PASS；真实重启验收 9 PASS；备份单元 success、VERIFY_OK/RESTORE_OK、恢复行数校验通过、演练副本已清理。

## 4. 交付物 / 证据索引

- [部署总说明、地址、权限和边界](deliveries/remote-trial/README.md)
- [功能验收日志](deliveries/remote-trial/smoke-live-result.txt) / [重启验收日志](deliveries/remote-trial/smoke-restart-result.txt)
- [主链路可复跑脚本](deliveries/remote-trial/verify_live.py) / [重启脚本](deliveries/remote-trial/verify_restart.py)
- [内部 CA 公钥根证书](deliveries/remote-trial/dear-caddy-root.crt)（不是私钥；指纹见说明）
- 实际安装的非密配置副本：`deliveries/remote-trial/{Caddyfile,dear.service,dear-llm.service,dear-caddy.service,dear-backup.service,dear-backup.timer}`。
- 远端唯一私有配置 `/home/tong/dear/config/dear.env`；初始管理员凭据只在交付消息/远端私有配置中；不写入本台账。后端试用数据在 `/home/tong/dear/data/dear.db`，保留验收账号和已跟进事件。
