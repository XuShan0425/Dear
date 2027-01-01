<!--
文件：project-records/deliveries/W5-static-portal.md
功能：记录 W5 静态官网（Dear 门户）的交付索引、实现边界、真实验证结果与已知限制。
负责：说明 docs/ 下静态页面、前端脚本与样式、Pages 工作流的职责，并给出可复核的验证证据。
不负责：不修改进度台账；不代替后端接口契约或上线隐私声明；不宣称未执行的真实公众号、公网 HTTPS 或 GitHub Pages 验证。
依赖：docs/index.html、docs/privacy.html、docs/config.js、docs/assets/portal.css、docs/assets/portal.js、.github/workflows/pages.yml。
-->

# W5 交付记录：Dear 静态官网与隐私说明

- 交付子任务：portal-web（W5 静态官网设计与实现）。
- 完成日期：2026-12-29（本机时间）。
- 验收人：主 agent / lead。
- 范围：仅新增以下静态官网上线所需文件；没有修改后端、没有改进度台账、没有安装依赖、没有创建真实凭据、没有 git commit/push。
- 状态：**静态站交付完成，可在本地真实后端或纯静态字段预览；真实微信公众号、公网 HTTPS 与 GitHub Pages 实际发布未实机验证，也不宣称已上线。**

## 1. 交付文件索引与职责

| 文件 | 行数/大小概览 | 职责 | 对外暴露 / 不负责什么 |
| --- | --- | --- | --- |
| `docs/index.html` | 26,176 字节 | 原创夜间主题单页官网：品牌与阶段声明、产品说明、四步流程、文字边界、注册/登录与绑定仪表盘挂载点、隐私摘要、页脚。 | 末尾按顺序加载相对路径 `./config.js` 与 `./assets/portal.js`（defer）。不内联业务逻辑或密钥，不含真实二维码/评价/统计。 |
| `docs/privacy.html` | 43,682 字节 | 面向普通使用者的隐私说明：一句话摘要、数据流图、数据清单与运行期保留表、worker 边界、退出/解绑区别、浏览器与令牌、第三方与传输、未实机验证项、部署者待填信息。 | 只加载公共 `./config.js` 与 `./assets/portal.css`，不加载业务脚本、不发登录/API 请求。上线前需实际部署者补全表 4 的主体、供应商、联系方式与生效日期。 |
| `docs/config.js` | 915 字节 | 公共运行时配置 `window.DEAR_PORTAL_CONFIG = Object.freeze({ apiBase: "" });`。 | 仅此只读配置；最终提交状态 apiBase 为空。不读 URL query/cookie/localStorage，不存密钥。 |
| `docs/assets/portal.css` | 51,797 字节 | 独立原创视觉：深墨蓝/午夜青、纸月拱窗与台灯内联 SVG、星点、暖橙/薄荷点缀、表单/仪表盘/隐私页表格与数据流布局、focus-visible、reduced-motion、320px 响应式。 | 无远程字体、@import、CDN、图片或追踪资源。 |
| `docs/assets/portal.js` | 86,178 字节 | 原生 IIFE 前端业务：配置解析、表单、会话恢复、Bearer API、安全轮询、二维码 blob 生命周期、解绑/退出内联确认、状态与错误 UI、可访问性焦点/播报。 | 无第三方库、无模块构建步骤；不承担服务端鉴权、加密、微信回调或删除数据。 |
| `.github/workflows/pages.yml` | 1,382 字节 | 标准 GitHub Pages 静态部署：push main 与 workflow_dispatch；jobs build/deploy；checkout@v4、configure-pages@v5、upload-pages-artifact@v3（path: docs）、deploy-pages@v4；permissions contents read/pages write/id-token write；environment github-pages；concurrency pages。 | 不运行 Python/测试/后端、不读取任何 WECHAT_* 或模型密钥。**仅落盘，未推送、未在 GitHub 上启用，也未实际运行；真实 Pages URL 未生成、不编造。** |

- 未创建可选的 `docs/404.html`（派单允许省略）。
- 没有在仓库新增图片、ticket、音视频或真实二维码样例；二维码只由后端返回并显示。

## 2. 实现要点与审阅入口

### 2.1 配置与请求边界（`docs/assets/portal.js`）

- `apiBase` 只从已冻结的 `window.DEAR_PORTAL_CONFIG` 读取。空字符串时：仅当页面协议为 http/https、且不是 `github.io` 时使用同源相对 `/api/portal/...`；在 GitHub Pages 域名下不请求 github.io 或任何第三方 API，显示“尚未连接服务后端 / 待部署配置”，仍可浏览隐私页。
- 非空 `apiBase` 采用 http/https 校验（拒绝 `javascript:` 等）、拒绝带凭据/查询/片段的地址并去尾斜杠；配置了但不可达时显示中性错误与重试，重试仍只访问同一主机，不回退其他主机或 localhost。
- 登录使用 `Authorization: Bearer <token>`，不使用 Cookie 做登录态。JSON 请求带 `Content-Type: application/json`；注册/登录不带 Authorization，其余需登录接口按需附加。`fetch` 使用 `credentials: 'omit'`、`cache: 'no-store'`、`redirect: 'error'`。
- 登录 token 只写入 `sessionStorage`（键 `dear.portal.token`），不写 localStorage、URL、DOM、日志或仓库。退出/401/会话失效清除 token 与二维码等内存状态。sessionStorage 不可用时降级为页面内存并显示诚实提示。
- 所有服务器文本与用户文本通过 DOM API / `textContent` 渲染；源码没有调用 innerHTML/outerHTML/document.write/eval。

### 2.2 账户、绑定与二维码生命周期

- 首屏同时提供原创介绍与真实可操作的登录/注册切换面板（role=tab、键盘方向键/Home/End）；原生 form + Enter 提交；用户名 3–32 位字母数字下划线短横线，注册密码 8–128 字符；提交中按钮 disabled + aria-busy。注册成功只切到登录并提示，不自动登录，密码清空、用户名保留。
- 登录后仪表盘按服务端快照显示：加载中、加载失败（重试）、未配置（账户仍登录，不显示假二维码）、尚未生成、等待扫码（图片/倒计时/刷新）、已过期（禁图/刷新）、已绑定（绑定时间/模式/解绑）。`available=false` 且 `bound=true` 时仍显示已连接与解绑按钮。
- 生成 POST `/wechat/qr` `{rotate:false}`；刷新 POST `{rotate:true}`。忙碌状态 `actionBusy` 防重复提交；409 自动重新 GET `/wechat` 同步为已绑定；503/502 等显示错误文本。
- 图片 GET `/wechat/qr-image` 由 `fetch` 带 Bearer 获取；只有 `response.ok` 且 `content-type` 为 `image/*`、blob 非空才 `URL.createObjectURL(blob)` 赋给 `img.src`。Bearer 从不放入 IMG URL，不把 ticket/token 拼进查询，不用 canvas 读取/导出图片。
- 二维码过期以服务端 `expires_at` 换算本机时间倒计时；<=0 即进入过期态，撤销 object URL、移除 img、停轮询、显示刷新按钮。刷新/换码/解绑/退出/绑定成功均撤销旧 object URL 或取消旧请求。倒计时为本机时间估算，不校正服务器时钟偏差。
- 仅等待扫码时约每 4 秒轮询一次，条件为页面可见、未绑定、有未过期码、无挂起动作/请求/图片任务；页面隐藏停止，恢复可见立即查询；轮询失败显示可重试告警并在可见时继续；绑定成功停止轮询并清除二维码/倒计时/blob。
- 解绑和退出全部设备使用页面内可访问确认区（非 window.confirm）；解绑确认成功立即回未绑定态，不自动生成新码；退出只调用 `/auth/logout` 或 `/auth/logout_all`，从不调用解绑。撤销接口失败时仍清本地令牌与图片，并明确提示未能确认服务端撤销。旧请求由 AbortController + 会话代次/请求序列号防陈旧响应复活界面。

### 2.3 隐私页增补（按 lead 收口要求）

`docs/privacy.html` 已包含：

- 数据流四层图（官网静态托管 → Dear 后端/SQLite → 腾讯微信平台 → 远程模型 API）；账号/会话（PBKDF2 密码 hash、token hash/过期）；正式聊天、风险摘要字段与管理后台可见性、非专业诊断；微信绑定、二维码挑战 hash/ticket/TTL 与回调队列字段/期限。
- 正式 `conversations` / `messages` / `risk_events` 当前无自动过期、无用户侧自助删除或导出、无静态加密宣称；备份副本不受在线清理自动约束；管理后台可看用户元数据与风险摘要，主机/数据库运维者技术上可读原始 SQLite。
- 微信运行时期限与 `backend/wechat/store.py` 对齐：入站终态正文立即清、已处理元数据 7 天；待处理/处理中超 48 小时标失败清正文；发件箱正常送达/失败立即清正文、可重试最多 3 次；待发/发送中超 48 小时标失败清正文；已送达 24 小时清、失败按创建时间 24 小时清；二维码过期即不可绑定、worker 约每 300 秒清理、解绑/绑定主动清；worker 未运行不主动清。
- **worker 中断边界（已写入）**：只自动续跑处于 pending 的入站记录；processing/sending 当前没有租约到期恢复，worker 崩溃或关闭等待超时可能留到 48 小时标失败/清正文（之后仍需 worker 运行）；已交给腾讯接口的在途发送无法撤回。
- **跨账号队列归属修复（已写入）**：后端已按所属账号隔离处理待处理任务与发件箱记录，普通用户无需操作；不改变页面数据流与保留期限表述。
- **未实机验证声明（已写入）**：自动化使用模拟微信上游与本地静态预览；真实微信公众号扫码/回调、公网 HTTPS 部署、GitHub Pages 实际发布尚未实机验证；工作流未推送、未启用、无线上地址。
- 浏览器仅 sessionStorage 登录 token、无追踪 Cookie、无第三方统计/远程字体；access_token 仅进程内存不落库；AppSecret 与模型 API Key 仅在部署环境变量，不进浏览器/Pages。模型默认远程 OpenAI 兼容服务，发送 system prompt + 最近 20 条历史 + 当前问题；只有部署者自放本地模型该段才不出本地。未写“我们不会…”运营承诺，部署者信息保留“尚未填写”。

## 3. 实际执行的验证与结果

以下均为本次在 Windows 本机真实执行的结果（不是计划）。验证脚本与截图都在系统临时目录 `C:/Users/Tong/AppData/Local/Temp/dear_portal_e2e/`，不属于仓库交付物；仓库内未写测试缓存/截图。源文件路径为便于审阅见文首表格；脚本名仅作为证据说明。

### 3.1 语法与静态检查

| 检查 | 实际结果 |
| --- | --- |
| `node --check docs/assets/portal.js && node --check docs/config.js`（Node v24.16.0） | 两文件语法通过（`JS_SYNTAX_OK`）。 |
| 最终 `docs/config.js` 内容核对 | `window.DEAR_PORTAL_CONFIG = Object.freeze({ apiBase: "" });`，最终保持空值；E2E 仅用浏览器路由临时替换配置测试非空情况，没有改仓库文件。 |
| HTMLParser 解析 `docs/index.html`、`docs/privacy.html` | 均 lang=zh-CN；静态 id 分别 20/19 个且无重复；本地 href/src 无缺失；无外部/绝对 href/src；index 仅 ./config.js 与 ./assets/portal.js 两个本地脚本，privacy 仅 ./config.js；无内联业务 script。 |
| CSS 花括号计数 | 437 开 / 437 闭，平衡；最终视觉在 Chromium 实际渲染正常。 |
| 敏感 API 扫描 `portal.js` | `innerHTML/outerHTML/insertAdjacentHTML/document.write/eval(/new Function/localStorage/document.cookie/console.log|debug|info` 无任何实际调用，仅头注释/说明出现相关词。实际会话存储仅 `sessionStorage.getItem/setItem/removeItem`。 |
| 资源扫描 HTML/CSS/config | 无远程字体、@import、CDN、统计器、iframe、远程图片；站内链接/资源均相对路径。 |
| `git status --short` 范围核对 | portal-web 只写本记录列出的交付文件；工作区其余改动为其他并行 agent 的后端/文档/测试改动，本子任务未触碰；未 commit/push。 |

### 3.2 真实后端 + 真实浏览器 E2E（主验收证据）

- 方式：Playwright 同步 API 驱动本机安装的 Chromium headless；在进程内起仓库测试用 `FakeUpstream`（模拟微信上游），启动仓库真实后端 `server.py` 子进程（127.0.0.1:8080，临时独立 SQLite 文件，plain 测试模式，二维码 TTL 300 秒，后台 worker 运行），另起 Python 静态服务器 127.0.0.1:8000 --directory docs。账号为临时测试假账号，位于临时目录，不是真实凭据，也未写仓库。
- 最终结果：**`ALL_REAL_E2E_PASS=112`、`TOTAL_PASS=112 TOTAL_FAIL=0`，进程退出码 0**。仅忽略错误密码/撤销 token 测试故意触发的 401 资源控制台信息；所有场景断言无未捕获 `pageerror`。
- 覆盖与全数通过的项目：

1. 首屏标题/meta/品牌与阶段声明；同源后端连接；短用户名/短密码客户端拦截且不发注册请求；真实注册 200、JSON 请求体及 Content-Type、注册不带 Authorization；注册后不自动登录、切登录并保留用户名、清空密码；错误密码 401 显示 role=alert；Enter 登录成功专属问候。
2. 登录 token 只在 sessionStorage，localStorage/Cookie 为空；token 不出现在 DOM/URL/资源性能条目；取二维码图片仅用 Authorization；重复生成/刷新及图片 object URL revoke；倒计时由服务端 expires_at 驱动。
3. 生成后仅在可见时自动轮询 GET `/wechat`；页面隐藏不轮询、恢复可见立即查询；刷新 POST 带 rotate:true、新码新 blob；刷新页面后从 sessionStorage 恢复同一会话并用新 blob 重新取码；恢复后继续轮询。
4. 用模拟微信上游发真实 subscribe 回调事件后，真实后端落绑定，真实 worker 发出绑定欢迎语；前端轮询检测后显示绑定成功提示、清除二维码/倒计时并 revoke 旧 blob、展示绑定时间、plain 明示测试明文不称安全；停止轮询；再次刷新仍恢复绑定态。
5. 退出登录只 POST `/auth/logout` JSON {} + Bearer，不调用 unbind/不生成新码；清 sessionStorage、旧 token 被真实后端撤销；重新登录仍保持后端绑定。
6. 解绑打开内联确认不立即请求、确认区说明不删除聊天；取消不发请求仍绑定；确认只 POST `/wechat/unbind` 一次，后端 bound=false 无待扫码，账号仍登录不自动生成新码。待扫二维码时退出会 revoke 在途 blob、清仪表盘/token、停止轮询；解绑可重新生成新码。
7. 退出全部设备：另一真实会话登录 200；打开/取消内联确认保持会话；确认只 POST `/auth/logout_all` {}，不调用解绑，当前和另一设备 token 均被真实后端撤销，本地清除且 localStorage 空。
8. 运行中撤销当前会话：下一轮 GET `/wechat` 真实 401 后前端自动回登录、清 token、不写 localStorage；该场景无未捕获 JS 异常。
9. 模拟 GitHub Pages `/Dear/` 路径（Playwright `page.route` 用本地 docs 作响应源，不是真的 GitHub 部署）：空 apiBase 显示“尚未连接服务后端 / 待部署配置”，**没有任何 /api/ 请求**；页面明确声明“还不是已上线”，无虚构用户；相对隐私链接可点并返回，浏览隐私页仍无 API 请求；320px 首页未连接态、隐私页均无横向溢出（`scrollWidth <= innerWidth` 对 documentElement/body 实测）；无 JS 异常。
10. 本地分端口真实跨源：仅用浏览器路由临时把 config.js 的 apiBase 指为 `http://127.0.0.1:8080`，static 8000 → backend 8080 真实登记/登录/生成/显示 blob QR 成功；另用 `requests.options` 实测带 Authorization/Content-Type 的 POST 预检与带 Authorization 的 GET 取图预检返回 200/204，allowlist 回显 `http://127.0.0.1:8000`；非 allowlist Origin `http://evil.example` 无 ACAO；浏览器实际跨源 POST/GET 响应也仅匹配 8000。
11. 配置了但不可达：临时配置 `http://127.0.0.1:65534/` 显示“暂时连不上服务后端”和配置地址；全部 API 请求只发该主机；点重试仍只发该主机，不回退。非法 `javascript:alert(1)` 显示配置无效且零 API 请求。最终核对仓库 `config.js` 仍 apiBase 空。
12. 真实渲染截图已人工查看：桌面首页（1366×900 归一化预览截图，夜色拱窗纸月台灯/文案可读）、桌面登录后待扫码仪表盘、320px 跨源待扫码仪表盘（纵向布局可读、按钮全宽不溢出）、桌面隐私页首屏。截图中的二维码为模拟上游图片，黑色小块不是可扫真码，仅验证显示链路。

说明：E2E 编写/调试过程中曾出现测试侧失败（误把后端规范化小写用户名当原大小写；Python time.sleep 不泵 Playwright 事件误报无轮询；错误地假设退出后待扫码挑战会被撤销；把“还不是已上线”否定声明当上线宣称；Playwright response 事件不暴露内部 OPTIONS 预检；AES 文案断言未按实际等效措辞）。逐一以真实响应/DOM/HTTP 复核为测试假设或观测方式问题，修正测试后全部通过；**没有因此改动功能代码，也没有通过放宽产品行为掩盖缺陷。**

### 3.3 补充 Mock 边界 E2E（本地静态 + 线程化 Mock API）

- 脚本 `edge_e2e.py` 在临时目录；起 127.0.0.1:8010 静态 docs 与 :8011 线程化 Mock API；浏览器路由只替换 config.js 指向 Mock；真实 Chromium 照常发跨源 fetch。Mock 仅用于制造真实后端难以稳定复现的状态/故障（过期、404/502、延迟、坏 JSON 等），不冒充真实后端。
- 最终结果：**`EDGE_TOTAL_PASS=46 EDGE_TOTAL_FAIL=0`，退出码 0，全部场景无未捕获 pageerror**。Mock HTTP 线程在退出时取消延迟轮询会出现一条 `ConnectionAbortedError [WinError 10053]`（客户端按设计 abort 已建立连接），不影响断言/结果，也印证退出取消在途请求。
- 覆盖：
  - A（11 项）：available=false 未绑定时账号仍登录、退出可见、不渲染假码/生成按钮、不请求生成；bound=true 且未配置时仍显示已连接/绑定时间/解绑；仅本地解绑带 Bearer + {} 只发一次、显示不删聊天确认、解绑后保持登录且未配置不生成新码。
  - B（15 项）：mode=aes 明确“推荐的安全模式（AES）”“仅指微信到 Dear 回调这一段的加密”“不代表消息对微信平台不可见”；真实 blob 图片带 Authorization；TTL 到期自动过期、禁图、提示明确、旧 blob revoke、刷新按钮可用；刷新发 rotate:true 获新 blob；图片 404/502 显示对应失败且无假图；HTTP 200 但 content-type 非 image/* 被拒；恢复后可再次加载并清 alert。
  - C（11 项）：生成 503 的 error 含 HTML/onerror 注入载荷时按字面文本显示，DOM 不产生恶意 img 且不执行脚本；响应延迟时按钮 disabled/aria-busy/忙碌文案、aria-live 同步，忙碌期间程序化连点被忽略（只产生一次 POST）；轮询 500 显示可重试告警不清尚有效码，手动重试成功告警消失；延迟在途轮询期间退出清 token/revoke 图片，旧响应返回后仍停留登录界面不复活；退出不调用解绑。
  - D（6 项）：初始 GET /wechat 500 显示服务端错误与重试，重试成功回正常；轮询坏 JSON 不崩溃、不清有效 token/二维码，给告警；退出撤销接口 503 时仍清本地 token/二维码、不写 localStorage、提示未能确认服务端撤销，且不调用解绑。
  - E（3 项）：生成码返回 409 时重新 GET 同步为已连接，无二维码且解绑可用。

## 4. 已知限制与后续建议（不在本次范围）

1. **真实环境未测**：没有可用真实公众号凭据，未对腾讯真实接口/扫码关注回调做端到端；真实二维码的可扫性与真实微信客户端表现未验证。E2E 的绑定成功是模拟上游事件触发真实 Dear 后端。
2. **部署未执行**：GitHub Pages 工作流仅落盘、未推送未启用未运行；Pages 场景是用浏览器路由模拟静态源。真实公网 HTTPS 后端、真实 `xushan0425.github.io` 部署后 CORS、TLS、缓存/CDN 未实机验证；不要宣称已有线上 URL。
3. **发布前必须配置**：最终 `docs/config.js` 按派单保持 `apiBase: ""`；纯 Pages 上此状态只会显示待配置、不联网。部署者需填入实际 HTTPS 后端并在后端的精确 CORS allowlist/环境配置中允许真实 Pages 源；本仓库未替部署者选择或部署主机。
4. **隐私文本是当前仓库版本说明**：部署者信息表全为“尚未填写”，需上线前填主体、主机/地区/备份、实际模型供应商与留存训练政策、联系方式、生效日期；后端行为或保留期变化时需同步审阅本页。worker 的运行边界与跨账号队列修复来自 lead 通报，本子任务只如实写入文档，未修改/重跑 worker 测试。
5. **浏览器与可访问性范围**：自动化仅在 Chromium headless（Windows）执行；未对 Firefox/Safari、真实 iOS/Android 微信内置浏览器或实体设备测试。做了语义标签、label、role=alert/status、aria-busy、焦点返还、focus-visible、reduced-motion CSS、内联确认、320px 不溢出等实现与部分运行验证，但未做正式屏幕阅读器/全量 WCAG 审计。
6. **计时与令牌**：倒计时使用本机时钟对服务端 expires_at 简单计算，不承诺秒级准确或校正偏差；前端没有独立本地到期定时器主动登出，令牌到期后由后端拒绝、`/auth/me` 或后续请求 401 触发清理；`sessionStorage` 的保留依赖浏览器对标签页生命周期的实现（同标签刷新保留，彻底关标签通常清除）。
7. **静态实现形态**：单个约 86KB 的原生 IIFE `portal.js` 加 52KB CSS，无打包/压缩；为保持零依赖与可静态审计未引入框架。若未来持续增加功能，可按配置/存储/API/渲染/轮询职责拆分，但当前状态下不需要。未创建可选 404 页。
8. **后续方向（均非现有能力）**：用户自助删除/导出、可配置保留期、可恢复的 worker 租约、在途发送对账/撤回能力评估（受腾讯接口能力约束）、备份清除流程、真实环境验收与正式可访问性审计。隐私页已明确这些只是后续选项，不作时间承诺。

## 5. 最终验收建议（给主 agent）

- 只读审阅优先看：`docs/index.html` 尾部脚本顺序与相对路径；`docs/config.js` 空 apiBase；`docs/assets/portal.js` 的 `resolveConfig`、`apiRequest`、`loadQrImage`、`pollNow`/`canPoll`、`confirmUnbind`、`performLogout`、`renderDashboard`；`docs/privacy.html` 的 `#wechat-runtime` 新 worker 边界与 `#not-yet` 未实机验证说明；`.github/workflows/pages.yml`。
- 本报告所有 PASS 计数来自最终一次全套运行（真实后端 E2E 112、Mock 边界 46）；未把试跑中间失败计入成功，也未虚报真机部署、真实公众号或 Pages 实际发布。
