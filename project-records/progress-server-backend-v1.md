# Dear 服务器后端生产化 · 进度与验收台账

> 工作项：用户“做服务器的后端”。本台账只记录本轮生产运行层与可部署交付；主 agent 人格、记忆和微信业务语义沿用前阶段，不在本轮重写。全程不 commit/push、不创建真实凭据、不修改或删除仓库原有空 `dear.db`。

## 1. 目标与完成定义

- **目标**：在现有单机 Python + SQLite Dear 后端上补齐可上 Linux VPS 的生产运行与运维能力，并留下可复核证据。
- **完成定义**：严格启动校验、明确的 HTTP 并发/停机边界、注册数据库故障归一化、可验证的备份/恢复 CLI、systemd/Caddy/环境模板和运维手册齐全；自动化与真实子进程冒烟通过；文档不把本地验证说成实际部署。
- **范围外**：不更换核心人格或模型供应商；不实现多实例数据库集群、全站登录限流、管理员审计、用户自助删除/导出；没有可用真实 VPS/域名/供应商凭据，不做真实上线或外部调用。

## 2. 工作块与完成状态

- [x] **W1 环境与交付边界**：检查可用部署目标；本机为 Windows，既有 SSH 目标基线不可达，无可直接部署的 Linux VPS。选择交付可移植生产包，在本机用真实 `server.py` 子进程和临时库验收。
- [x] **W2 配置与启动边界**：`backend/server_config.py` 严格校验 `production`；`server.py` 调整为加载环境 → 纯校验 → 延迟导入并初始化数据 → HTTP 就绪。弱配置退出 2，不回显秘密、不触碰数据库。
- [x] **W3 HTTP 并发与停机**：`backend/http_runtime.py` 用有界线程池处理请求；满载以 JSON 503 `server_busy` 失败闭合；SIGTERM/SIGINT（Windows 还有 SIGBREAK）首次信号幂等触发后台停收，关闭时等待已接收请求。
- [x] **W4 注册错误归一化**：`backend/auth.py` 只把用户名唯一约束冲突映射为 409；一般 SQLite 错误显式回滚并返回受控 503；未知异常回滚后原样抛出。
- [x] **W5 备份恢复与部署资产**：`deploy/database_backup.py` 实现在线快照、只读校验、受控轮转、停服替换及旧库/旁文件隔离；提供生产环境、systemd 主服务/备份服务/定时器、Caddyfile 模板和中文部署手册。
- [x] **W6 验证与证据**：新增 4 个生产测试模块和真实子进程生产冒烟；最终全量回归 129 用例、生产冒烟 29 项、旧微信/门户闭环冒烟 21 项通过。
- [x] **W7 收口**：文档/台账同步；最终全量回归、语法检查、diff 检查与临时产物清理完成，交付部署手册、台账及冒烟证据。

## 3. 验收项与证据

| 验收项 | 结果与证据 |
|---|---|
| D1 弱生产配置不产生副作用 | `tests/test_server_config.py` 校验细项与脱敏；`tests/smoke_production.py` 实跑弱管理员/API key/模型三项退出 2，数据库未创建，PASS 01–02。 |
| D2 真实生产进程闭环 | `tests/smoke_production.py`：配置校验通过后启动真实子进程，`/healthz` 200 和安全头；门户注册/Bearer/精确 CORS，旧页 Secure Cookie，两轮聊天、服务端记忆、后台 dashboard v1.1 与风险巡检，PASS 03–20。 |
| D3 并发有界与优雅停机 | `tests/test_http_runtime.py` 验证工作线程上限、超额 503/响应头与恢复、异常隔离、关闭等待在途请求、信号幂等/恢复；生产冒烟以 SIGBREAK 正常停服 rc0、无 Traceback，PASS 24–25。 |
| D4 数据库备份/校验/恢复 | `tests/test_database_backup.py` 验证真实 WAL 快照、损坏/缺表拒绝、只读校验、仅轮转匹配文件名、恢复保留旧库/旁文件、失败回滚和 CLI；生产冒烟运行中备份与只读校验 PASS 21–23、临时库持久化 PASS 26、停服恢复与一致性 PASS 27–29。 |
| D5 注册故障不误导 | `tests/test_auth_registration.py` 验证唯一冲突 409、SQLite 运行错误回滚 503、未知异常回滚后重抛、非法输入不访问数据库。 |
| D6 可部署资产可审查 | `deploy/dear.env.production.example` 故意保留失效占位以触发拒启；systemd 专用低权限用户/写入范围；Caddy 模板和 `deploy/README.md` 包含安装、证书、备份、升级、恢复与未验证边界。 |
| D7 文档诚实且一致 | README、PROJECT_GUIDE、CHANGELOG、`.env.example`、部署手册说明真实校验边界、回环是模板拓扑要求而非自动拒绝任意 HOST、只本地未加密备份、worker pending-only/无恢复租约、管理员改密不自动撤销旧会话。 |
| D8 工作树与默认库保护 | 最终冒烟记录仓库 `dear.db` 未创建/修改；仓库无真实 `.env` 或凭据；不 commit/push。最终卫生检查记在下方执行日志。 |

## 4. 实际价值贡献（派单前评估口径）

- 把“开发可启动”推进为“可安装、可拒绝错误配置、可观测停机、可备份恢复”的单机生产后端；主要价值是降低误配暴露与运维风险，不按新增文件数计价值。
- 启动校验前置避免弱配置先创建/打开数据库；有界线程防无限并发堆积；明确 503 便于反向代理/调用方区分繁忙与业务错误。
- 注册故障分类让数据库故障不再伪装为用户名冲突，避免调用方误操作；备份工具提供可复现恢复证据，而非只在文档里承诺备份。
- 不贡献虚假上线结论：真实 Linux unit/Caddy/TLS、真实模型与公众平台仍须外部环境验收。

## 5. 挂起/阻塞登记（不阻止本地生产包交付）

- **B-001 实际 VPS 部署/公网验收**：没有可用真实服务器、域名、DNS 管理或生产供应商凭据；未安装 systemd 服务、未签发证书、未开放公网回调。解除条件：主理人提供受控 Linux VPS 和明确部署窗口。
- **B-002 Linux 实机验证**：本机 Windows 无真实 systemd/Caddy 可执行验收；POSIX 权限、fsync、Caddy 配置语法/证书须按部署手册在目标机复验。解除条件：在真实 Linux 执行安装/重启/备份恢复演练。
- **B-003 真实供应商验收**：回环 mock 不验证真实模型质量/留存、腾讯接口权限/送达，也不验证真实用户流量；解除条件：受控凭据、供应商策略确认和线上前评审。

## 6. 关键实现决策与边界

- `production` 只控制生产运行约束，不改 `v1.1` 主 agent 提示词或回复契约；`v1` 仍是动态提示回滚档，不关安全兜底/记忆。
- `HOST=127.0.0.1` 由生产模板与手册要求并靠运维确认；应用不声称自动拒绝任意非回环地址。
- 线程池上限不是登录限流。满载 503 比无限阻塞安全，但不等于服务绝不会慢；SQLite 仍是单进程写入边界。
- 停机 grace 是等待上限，不是任务租约；超时强杀可能留下微信 `processing/sending`，恢复边界沿用 pending-only 与 48 小时清理，不保证零丢失或零重复。
- 备份使用 SQLite backup API、校验 12 张核心表、`integrity_check` 与命名匹配轮转，复制到独立文件不是异地副本，也未加密。恢复限停服维护，显式 `--replace` 时旧文件及旁文件隔离而不删除，外部平台留存不回滚。
- 管理员启动同步密码哈希但不自动清既有会话，当前无全部下线命令；列为部署风险，不把改密描述成即时踢下线。

## 7. 交付物与证据索引

- 部署操作：[deploy/README.md](../deploy/README.md)、[环境模板](../deploy/dear.env.production.example)、[systemd](../deploy/systemd/dear.service)、[Caddyfile](../deploy/caddy/Caddyfile)。
- 代码：`backend/server_config.py`、`backend/http_runtime.py`、`deploy/database_backup.py`；修改 `server.py`、`backend/auth.py`。
- 自动化：`tests/test_server_config.py`（10）、`tests/test_auth_registration.py`（4）、`tests/test_http_runtime.py`（5）、`tests/test_database_backup.py`（8）；连同前阶段 102 个最终共 129 个通过。
- 生产冒烟脚本：`tests/smoke_production.py`；实跑 [结果记录](deliveries/smoke_production_result.txt)（2026-12-30，29 项 PASS）。
- 旧闭环保守回归：[微信/门户冒烟结果](deliveries/smoke_e2e_result.txt)（21 项 PASS，本轮真实 `server.py` 更改启动/信号后复跑）。

## 8. 执行日志（追加，不删失败记录）

- 2026-12-30：生产冒烟首跑暴露启动校验前导入 `backend.db` 可能创建空库；调整 `server.py` 延迟导入后复跑通过。
- 2026-12-30：冒烟脚本自身覆盖门户登录响应导致凭据变量丢失，修正脚本后完整 29 项通过；非后端回归。
- 2026-12-30：最终全量 `unittest` 129 用例通过（9.020 秒）；生产冒烟 29 项通过；旧冒烟 21 项通过；`py_compile` 通过。
- 2026-12-30：文档审校发现回环监听/管理员会话撤销措辞不能超出实现，已改为明确人工配置与当前未自动撤销。
- 2026-12-30 收口复验：`py_compile`、`node --check`、`git diff --check` 通过；最终全量 `unittest` 129 用例通过（8.937 秒）。本地生成的 `__pycache__`、临时检查脚本与冒烟临时目录清理；仓库 `.env` 不存在，原有 0 字节 `dear.db` 保留且未修改。无 commit/push。
