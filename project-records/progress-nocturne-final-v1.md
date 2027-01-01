# 《夜航》定稿 · 微信 OpenClaw 通道与后台改版：任务与验收台账

> 日期：2026-12-31（Asia/Hong_Kong）。工作树：H:/ARCHIVE/Dear。局域网试用机：tong@192.168.0.115。未 commit / push。
> 完成状态：**本轮可交付范围已完成并部署实测**。真实 OpenClaw 微信安装/授权/消息没有执行，单列挂起，不冒充完成。

## 目标（定义完成）

用户选定第三案《夜航》为最终方向：将其做成正式官网并继续打磨视觉；微信从旧公众号自动回复改为 OpenClaw Gateway + 腾讯维护微信插件的技术服务流，严格只读、诚实说明状态；隐私页与门户沿用《夜航》配色；新增瑞士国际主义黑白/信号橙后台；在真实 LAN HTTPS 服务用桌面/手机 Chromium 验证注册、登录、主题、动效、焦点、减少动效和后台查看。

## 任务块（逐项勾选）

| ID | 任务块 | 状态 | 完成证据 |
|---|---|---|---|
| F1 | 基线冻结与范围 | [x] | 选定 NOCTURNE；旧官网/另两案/旧后端微信归档；记录当前部署拓扑与本台账 |
| F2 | OpenClaw 通道契约 | [x] | `backend/openclaw_status.py` 只读投影；`test_openclaw_status.py`、HTTP/production 测试；旧回调/QR路径410；无假二维码 |
| F3 | 《夜航》官网定稿 | [x] | `docs/index.html` 七页正式首页去提案/选稿痕迹，新三步与隐私摘要；公开 `docs/concepts` 清理；真桌面/手机七页截图 |
| F4 | 隐私页同源 | [x] | `docs/privacy.html`、`assets/privacy.css`；玄紫—月白—柿橙—破晓杏；8节可连续滚动；事实含 Dear/微信/Gateway/第三方/人工删除；桌面/手机截图 |
| F5 | 门户与后台 | [x] | 重写 `portal.js` 注册/登录/退出/只读状态；新 `admin.html` + admin.css/js 五区；真实仪表盘与后台桌面/手机截图；修复restoring叠卡、键盘连续性、手机布局 |
| F6 | 自动化与真浏览器验收 | [x] | `unittest_final.txt`: 95 tests OK；`release_qa_result.txt`: 147 checks OK；rAF单调揭示、减少动效、焦点、手机触摸、后台标记跟进/全部下线等；截图亲审 |
| F7 | 部署与交付收口 | [x] | 正式 docs + backend 上传远端；服务 active；公网(此 LAN) HTTPS根路径可开；最终 docs/report/台账；合成测试账号会话已撤销，业务账号/事件不删；无秘密入仓库 |

## 实际服务地址（LAN 试用）

- 正式官网：<https://192.168.0.115:8443/> （自签试用 TLS，浏览器可能提示不受信任；仅在受控 LAN 使用）。
- 隐私与数据说明：<https://192.168.0.115:8443/privacy.html>
- 瑞士运营台：<https://192.168.0.115:8443/admin.html> （管理员凭据沿用此前交付，不写入仓库/日志）。
- 旧陪伴应用保留在 `/app/`；它不是正式官网或微信授权入口。
- 真实 OpenClaw CLI：**未检测到**；门户/后台显示“OpenClaw 微信服务尚未接入 / 未连接 / CLI NOT FOUND”。不生成二维码、不宣称连接成功。

## 验收结果摘要

- 本地后端：`PYTHONUTF8=1 python -m unittest discover -s tests -t . -v` → Ran 95 tests, OK。`py_compile`、四个正式 JS `node --check` 通过。
- 真实发布验收：`project-records/deliveries/final-nocturne/verify_release.py`，输出 `release_qa_result.txt` → `RELEASE_QA_OK checks=147`。真实 Chromium 桌面1366×900 + 手机390×844，访问同源实际 HTTPS 服务和 SQLite。
- 桌面：封面rAF序列 opacity单调升，约2.1s内终态；鼠标/键盘/滚轮/圆点/锚点导航；暗→珊瑚→破晓杏背景切换；输入框焦点实际变化；密码显示切换；真实注册→错误密码→登录→刷新恢复→退出→单卡无重复。
- 实际门户：OpenClaw只读状态 `cli_missing/unverified`；无图片/画布二维码或生成码按钮；token仅在sessionStorage，localStorage0，密码不泄漏。滚动边界与底栏不遮内容，手机状态可完整阅读。
- 减少动态：`prefers-reduced-motion: reduce` 下封面/艺术 opacity全1，运行中动画0，翻页保持可用。
- 后台真实验收：管理员错误密码提示、正确登录、五个 section、真实风险待跟进→标记跟进→已跟进、确认对话框、全部下线后测试账号旧会话失效而账号/对话/风险不删；桌面与手机无page errors/external requests。
- 合成自伤输入只用于安全回归与后台风险操作验证；无真实用户危险表达。全部合成事件均已跟进，记录保留不删。

## 挂起 / 不冒充完成

| ID | 事项 | 当前证据缺口 | 解除条件 |
|---|---|---|---|
| B-201 | 真实 OpenClaw Gateway、腾讯微信插件、官方扫码授权、消息收发 | 试用机未安装/未连接；没有真实微信授权或入站/发送实测；Dear只读探测不启动扫码 | 部署者在 Gateway 机器安装 OpenClaw 与 `@tencent-weixin/openclaw-weixin`，本人手机官方授权，再接入真实就绪读数与消息链路 |
| B-202 | 每账号专属 Dear 二维码 / 微信公众号机器人 | 新方案不是公众号自动回复，也不符合每 Dear 用户一个专属二维码；旧后端与接口已停用 | 仅在 OpenClaw 官方支持每用户授权/撤销，或有许可的独立桥接方案后重新设计 |
| B-203 | 微信消息模型、腾讯/OpenClaw 留存与撤回 | 未真实接入，无法实测具体配置；隐私页明确以实际 Gateway配置为准 | Gateway真实就绪后披露具体第三方、保留期与删除流程并复测 |
| B-204 | 公网可信 TLS、正式域名、外网真机 | 当前仅LAN自签HTTPS；未签发公网证书 | 用户正式域名/上线窗口，可信证书、DNS/防火墙、公网验收 |
| B-205 | 正式模型质量/供应商协议、限流、审计、用户删导 | 试用模型 Qwen2.5-1.5B 本地仅测链路；无登录限流、管理员操作审计、用户自助删除/导出 | 上线前按风险与合规要求选型、补应用安全和数据生命周期功能 |

## 当前数据状态与恢复

- 试用库保留历史合成 QA 账号/消息/风险事件：`designqa_*`、`trial_*`、`restart_*`、`relpc_*`、`relmb_*` 前缀；它们不是实际用户。当前后端总览显示14个注册用户、1个活跃会话（属于 `@tong`，本轮未动其会话；是否真实用户由主理人确认）。
- 本轮通过管理员正式 API/界面对其余已知测试账号执行“全部下线”；没有手工删库，没有删除用户、对话、风险；6个合成高风险事件均标记已跟进。
- 部署保留上一版目录回退副本与既有备份；应用是单进程 SQLite，回滚/恢复需同时匹配数据库与代码版本，并停服按 `deploy/database_backup.py` 操作。
- 仓库未 commit / push，旧阶段未提交改动保持；最终可发布清单见 `project-records/deliveries/final-nocturne/REPORT.md`。
