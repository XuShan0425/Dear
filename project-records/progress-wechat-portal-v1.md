# Dear · 微信绑定与官网｜任务进度与留痕

> 更新时间：2026-12-29（Asia/Hong_Kong）｜状态：**本地可运行阶段已收口；真实公众号、公网回调、Pages 上线与模型供应商选择仍挂起**。
> 本文件是第二阶段唯一进度台账；只在验证通过后打勾，不把计划写成已完成，不把外部上线写成已交付。

## 1. 目标与完成定义（先定义，再交付）

目标：在现有 Dear 仓库交付**本地可运行、可测试的微信文本绑定与收发闭环**，同时交付**可由 GitHub Pages 托管的静态官网**（注册、登录、每账号专属绑定二维码、绑定状态），并用可核对的实现事实写明数据留存与隐私边界。

本阶段“完成”须同时满足：
- [x] D1 微信回调验签与消息解密、绑定/解绑、入站排重、异步回复/发件箱均有可运行实现；不支持的媒体不入库、不调用模型。
- [x] D2 回归安全底线：微信文本走现有 Dear 聊天与记忆/风险管线；高风险回复资源不被截断；回调在模型调用前快速确认。
- [x] D3 注册、登录、二维码签发/轮换/过期/图片、绑定状态、解绑接口完成；未登录、跨账号、过期/重放/冒绑被拒绝。
- [x] D4 静态官网含真实可用表单与绑定 UI、加载/错误/空态、移动端与无障碍基础；无虚假上线标识，无第三方追踪依赖。
- [x] D5 README、部署/接入说明、隐私与留存策略准确区分本地实现、微信平台、模型服务商和 GitHub Pages；不沿用“云端完全看不到”的错误承诺。
- [x] D6 自动化测试（旧用例回归 + 新用例）和一次真实本地进程冒烟通过；证据落盘。
- [x] D7 独立复核的实际价值已说明、意见处置与挂起项有记录；不伪造凭据、扫码或线上部署结果。
- [x] D8 全量核对改动和临时产物；不 commit、不 push。

## 2. 任务块与逐项勾选

### W1 目标、基线与治理
- [x] 建目标、任务列表与完成定义；核对工作树，保护上一阶段 25 个改动文件。
- [x] 核实微信官方文档、GitHub Pages 静态边界与本机运行环境，记录来源。
- [x] 阶段收口：逐条验收、勾选、写交付索引；真实上线所需的外部条件保留为 B-001～B-003，不伪装为已完成。

### W2 微信协议与官方 API 客户端（backend/wechat）
- [x] 配置校验与不回显秘密；支持明文/安全模式显式选择，生产推荐安全模式；缺少真实凭据时旧服务仍可启动。
- [x] 回调 GET/POST 验签、AES-256-CBC（微信 PKCS#7/AppID 校验）、防 XXE/实体扩展；明文与密文回归均通过。
- [x] access_token 缓存与失效刷新、带参临时二维码/出站文字；超时、大小限制与安全错误。官方业务域名换图走 `mp.weixin.qq.com`，受控网关可独立覆盖。

### W3 绑定、收发、留存（backend/wechat/store.py、runtime.py）
- [x] 数据迁移仅新增表/索引；二维码令牌只存哈希，一用户一活跃绑定、一微信一账号。入站/出站持久化目标用户与此次绑定代次；解绑撤销未终结队列并清临时正文；半迁移一次保守清扫，重复启动幂等。
- [x] 回调仅做安全解析/持久化/排重后快速空回；后台 worker 调用现有模型能力。
- [x] 文本/绑定事件去重；未绑定与媒体温和提示；发送失败有界重试；高风险不静默；解绑后旧任务、迟到模型结果及旧出站不串给新账号。
- [x] 明确 TTL/清理：短期载荷终态清空、挑战/运行时元数据到期清理；不悄悄删除正式对话或风险记录。只自动续跑 pending；processing/sending 崩溃无租约、正文至多留到 48 小时清扫，在途发送不可撤回，均已如实写入文档。

### W4 官网后端入口与服务启动
- [x] 门户状态/生成或轮换二维码/受权取图/解绑 API；管理员接口与旧聊天回归不受影响。
- [x] 精确来源白名单 CORS/OPTIONS、只读静态 docs 路径、安全响应头；无宽泛通配凭据。
- [x] server.py 在加载环境后才导入 WeChat/数据库，条件启动可停止 worker；旧部署缺凭据仍可启动。

### W5 GitHub Pages 静态官网（docs/）
- [x] 高质感原创响应式首页与隐私页；仅本地字体/素材，无远程脚本/追踪。
- [x] 注册、登录、二维码生成/刷新/倒计时、轮询绑定、解绑、退出与错误提示；退出只清本机会话，不隐式解绑。
- [x] 可配置 API 地址；未配置/未连接状态诚实呈现；Pages 工作流及发布说明已落盘，实际 URL 未上线不填造。

### W6 策略与文档
- [x] 根 README、.env.example、PROJECT_GUIDE、CHANGELOG 与微信部署/隐私文档同步。
- [x] 数据清单覆盖账号/会话/风险/令牌/微信排重与发件箱/浏览器/GitHub/模型；载明期限、删除、管理者访问、备份与异常边界。
- [x] 微信接入清单：认证服务号权限、AppSecret/IP 白名单、原始 ID、HTTPS 回调、加密模式、测试号限制；线上未验证项挂起。

### W7 验证、独立复核与交付
- [x] 新单元/集成测试通过；旧套件全回归；前端脚本语法检查通过。
- [x] 本地真实进程 + mock 微信/模型端到端证据；清理临时文件；仓库不含真实秘密。
- [x] 独立审阅交付文件并处置发现；最终七要素交付与索引；不提交不推送。

## 3. 范围边界

- 本阶段是可运行的**本地交付与上线准备**，不是已上线声明。真实微信账号绑定、客服消息权限、公网 HTTPS 回调和 GitHub Pages 公网地址需外部资源，另列阻塞 B-001～B-003。
- 仅文字：图片、语音、视频不下载、不转写、不入消息库、不送模型；后续另立任务。
- 不改变小墨人格/固定风格文本；不把心理风险初筛宣传为诊断、治疗、实时人工守护。
- 严禁主动 commit/push；保留已有未提交改动，不创建任何真实凭据或伪造扫码成功。

## 4. 挂起记录（不默默失败）

| 编号 | 外部条件 | 影响 | 当前处置 | 状态 |
|---|---|---|---|---|
| B-001 | 运营主体确认具备所需接口权限的公众号/认证服务号、AppID/AppSecret 权限与 IP 白名单、模板/客服消息权限 | 无法以真实账号签发可用二维码、收发真实微信 | 不伪造 ticket/权限；用本地模拟微信 API 验证协议；提供逐项开通清单 | 挂起 |
| B-002 | 公网 HTTPS/WSS 域名、反向代理、DNS/证书；把已有未提交成果推送并启用 Pages | 微信无法回调真实后端，GitHub 上暂无本次新 URL | 交付 docs 静态站点与 Actions、可配置跨域；未推送未启用 | 挂起 |
| B-003 | 主理人选择模型部署（自有本地模型或第三方 API）、服务商留存/训练条款、正式上线日与批准 | 不能声称“聊天绝不出本地/云端完全看不见”或给出已生效的运营承诺 | 写明条件式真实数据流和发布前配置门槛；代码不替用户选择供应商 | 挂起 |

## 5. 派单与价值记录

- [完成] 2026-12-29 W5 静态官网派单 → `portal-web`（子 agent）。**实际价值贡献**：在不接触后端的前提下，把注册/登录、二维码生成与倒计时、绑定轮询、解绑、隐私披露做成可直接托管的可操作界面，使用户能走到微信扫码入口，并使隐私边界可见；不是以文件数量计价值。范围：仅 `docs/`、`.github/workflows/pages.yml` 与 W5 交付记录。交付索引：[W5-static-portal.md](deliveries/W5-static-portal.md)，含文件、真实 Chromium E2E、Mock 边界、限制；未改后端/台账/凭据，未 commit/push。主 agent 审阅最终文件与报告，并独立重跑语法检查和后端流程。
- [完成] 独立只读复核 → `reviewer`。**实际价值贡献**：在收口前识别出“同一 OpenID 解绑后重绑，旧 pending 入站/未发回复可能串给新账号”的跨账号隐私/安全缺陷，以及真实签名 4001 字回调被协议层误拒、半迁移标记幂等等问题；也确认官方换图域名修复正确。各项由主 agent 修复并加入回归，第二轮复核未发现新阻断；复核未修改文件、未代替主 agent 测试。

## 6. 工作痕迹与验证证据

- 目标与基线：main `7e877ce` 上保留第一阶段改动，本阶段未 commit/push。最终工作树统计：15 个已跟踪文件修改；新增 `backend/agent/`、`backend/wechat/`、`backend/conversation_store.py`、`tests/`、`docs/`、`.github/workflows/pages.yml`、`project-records/`。未安装第三方运行依赖。
- 官方依据与接入说明：[WECHAT_PORTAL.md](development/WECHAT_PORTAL.md)；数据清单与保留边界：[WECHAT_RETENTION.md](development/WECHAT_RETENTION.md)。只含公开规范与假凭据说明，不收录真实密钥。
- Python 语法：2026-12-29 实跑 `PYTHONUTF8=1 python -m py_compile server.py backend/*.py backend/agent/*.py backend/wechat/*.py tests/*.py`，退出码 0。
- 前端语法：Node v24.16.0 `node --check docs/assets/portal.js`、`docs/config.js` 均通过；从 `index.html`、`admin.html` 抽取各自内联脚本到临时 JS 文件后 `node --check` 亦通过，退出码 0，临时文件已清理。W5 报告另记录 HTMLParser/lang/id/本地资源/CSS 花括号 437/437 与静态检查。
- 全量回归：2026-12-29 实跑 `PYTHONUTF8=1 python -m unittest discover -s tests -t .`，最终 **Ran 102 tests in 12.718s / OK**。六模块覆盖旧 agent/记忆/风险/HTTP，以及微信协议密文、官方客户端、绑定冲突、队列归属/越权隔离/重试/清理/资源兜底、旧结构与半迁移、门户 HTTP/CORS/静态资源。测试包指向独立临时 SQLite，不访问真实上游。
- 子 agent 的浏览器证据：[W5-static-portal.md](deliveries/W5-static-portal.md) 记录真实 Chromium headless + 仓库真实后端/临时库 112 PASS/0 FAIL，Mock 边界 46 PASS/0 FAIL，并人工查看桌面、320px 与隐私页截图。仅证明本机模拟路径，不证明真实腾讯扫码、真机或公网 Pages；测试脚本和截图停留在系统临时目录，不入库。
- 真实子进程闭环：2026-12-29 19:27 HKT 实跑 `PYTHONUTF8=1 python tests/smoke_e2e.py`，退出码 0；21 项 PASS，末尾 `SMOKE_E2E_OK checks=21`。真实 `server.py` 使用独立临时 `DEAR_DB_FILE`/随机本机端口，外部只连接本地模拟模型与微信。实际验证注册/Bearer 会话恢复、二维码与 PNG、签名关注回调、欢迎语、两轮对话证明 v1.1 场景与服务端持久化上下文、高风险本地兜底与安全策略、后台风险待跟进→已跟进、正常停机、临时库六条正式消息/风险状态、未改仓库默认数据库。Windows 上仅为子进程设置标准 SIGBREAK→KeyboardInterrupt 映射以走真实服务已有的正常停机路径；未改生产代码。完整输出留存为 [smoke_e2e_result.txt](deliveries/smoke_e2e_result.txt)。
- 卫生检查：`git diff --check` 退出码 0；未提交、未推送、未启用 GitHub Pages、未创建真实凭据。原有被忽略的 0 字节 `dear.db` 在冒烟前后保持不变；所有测试/冒烟临时目录由各自清理逻辑移除。

## 7. 交付索引与限制

- 后端入口与实现：`server.py`、`backend/http_handler.py`、`backend/auth.py`、`backend/wechat/`、上一阶段 `backend/chat.py` / `backend/agent/` / `backend/conversation_store.py`。
- 静态官网：[docs/index.html](../docs/index.html)、[docs/privacy.html](../docs/privacy.html)、[docs/config.js](../docs/config.js)、[docs/assets/portal.js](../docs/assets/portal.js)、[docs/assets/portal.css](../docs/assets/portal.css)；工作流 [.github/workflows/pages.yml](../.github/workflows/pages.yml)。`config.js` 最终 `apiBase` 为空，部署者发布前必须填实际 HTTPS API、匹配 CORS，并补全隐私页的部署者/供应商/联系方式/生效日期。
- 可复现验证：`tests/test_wechat_protocol.py`、`tests/test_wechat_runtime.py`、`tests/test_portal_http.py` 与既有四模块之外的完整 `tests/` 套件；[tests/smoke_e2e.py](../tests/smoke_e2e.py) 为本人可重跑的本机冒烟。
- 当前限制：无用户侧自助删除/导出、无登录限流/管理员操作审计、无队列租约恢复；真实公众号权限/扫码/HTTPS 回调、真实模型供应商留存与 Pages 公网部署未验证（B-001～B-003）。下一步应先由主理人完成真实账号与部署决策，再做真机/公网验收，不把模拟结果当作生产可用证明。
