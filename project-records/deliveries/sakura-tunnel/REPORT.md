# Dear · SakuraFrp 公网后端交付记录

日期：2027-01-01（HKT）。本轮把公网后端从会轮换、已返回 502 的匿名 localhost.run 隧道，迁到用户已登录的 SakuraFrp（樱花穿透）账户内专属隧道。GitHub Pages 静态官网和原局域网服务不变，没有写入或输出访问令牌、管理员密码、模型密钥。

## 可直接打开

| 用途 | 地址 | 实测 |
| --- | --- | --- |
| 官网（GitHub Pages） | <https://xushan0425.github.io/Dear/> | HTTPS 正常，部署提交 32db03c |
| 隐私说明 v1.2 | <https://xushan0425.github.io/Dear/privacy.html> | 已披露 SakuraFrp 第三方传输边界 |
| 公网后台 | <https://api.u143125.nyat.app:33760/admin.html> | 系统信任证书，真实管理员登录、总览、退出通过 |
| 公网后端健康检查 | <https://api.u143125.nyat.app:33760/healthz> | HTTP 200，JSON {"ok":true}，TLS verify=0 |

门户仍从 GitHub Pages 加载，注册、登录、OpenClaw 只读状态请求由浏览器跨域直接发往上述樱花 HTTPS 地址。后端实际运行在部署主机 192.168.0.115（SSH 别名 t，用户 tong）的回环 127.0.0.1:8080；没有把 Python、SQLite 或后台搬进 GitHub Pages。

## 樱花侧资源与流量路径

- 账户内已有隧道 dsh 保持原样，未修改、未删除；Windows 上原有 Sakura 客户端/服务未被替换。dsh 日志中的本机 127.0.0.1:51887 连接拒绝是该旧目标自身状态，不是 Dear 隧道。
- 新建独立隧道：名称 dear_backend，ID 30370374，TCP 节点 43（[BETA]济南三线PLUS6），公网端口 33760，本地目标 127.0.0.1:8080；由樱花节点提供 HTTPS 证书入口。
- 绑定樱花分配的域名 api.u143125.nyat.app；这是服务方域名，不是用户购买的自有域名。TLS 公网证书 CN=*.u143125.nyat.app，节点加载后浏览器正常校验；未用 ignore_https_errors 通过验收。
- 专用访问令牌只放在 Windows 服务私有配置和部署主机 /home/tong/dear/config/sakura.env（用户 tong、权限 0600、53 字节、LF）；不放入本仓库、systemd 命令行参数、截图或结果日志。

路径：浏览器 → GitHub Pages 静态官网 → https://api.u143125.nyat.app:33760（SakuraFrp 公网节点，HTTPS 终止于其边缘）→ 加密隧道 → 部署主机官方 Linux frpc → 127.0.0.1:8080 Dear HTTP 服务 → SQLite / 本机试用模型。公网第三方链路可能接触传输元数据或内容，不是端到端加密；OpenClaw 微信仍未部署、未连接，不因建隧道而变为可用。

## 部署与留痕文件

| 位置 | 内容 |
| --- | --- |
| project-records/deliveries/sakura-tunnel/dear-sakura.service | 部署主机用户级 unit 的仓库副本，已安装为 ~/.config/systemd/user/dear-sakura.service |
| /home/tong/dear/bin/frpc-sakura | 官方 Linux amd64 frpc，755；0.51.0-sakura-15；SHA-256 8db526e0b2259b0e20d093cf89688835098b1281bedac6a507dd46bfec595295 |
| /home/tong/dear/config/sakura.env | 0600，仅供 systemd EnvironmentFile 的 NATFRP_TOKEN 与 NATFRP_TARGET；不含于仓库 |
| /home/tong/dear/logs/sakura-frpc.log | 运行日志，不保存访问令牌 |
| docs/config.js、docs/privacy.html | Pages 后端地址及隐私 v1.2；文档同步到 README、PROJECT_GUIDE、deploy/README、CHANGELOG |
| project-records/deliveries/sakura-tunnel/verify_public_sakura.py | 从真实 Pages 验证公网全流程的脚本，不硬编码秘密 |
| project-records/deliveries/sakura-tunnel/public_sakura_result.txt | 本轮 22 项实测输出 |
| project-records/deliveries/sakura-tunnel/public-*.png | 真实 Pages 首页/仪表盘/隐私、公网后台总览截图 |

部署主机 unit 使用用户级 systemd，After/Wants network-online.target，ExecStart=%h/dear/bin/frpc-sakura --disable_log_color -n，EnvironmentFile=%h/dear/config/sakura.env，Restart=always，RestartSec=5，NoNewPrivileges=true、PrivateTmp=true。安装后 enabled、active/running，MainPID=338377、NRestarts=0、ExecMainStatus=0。frpc 成功连接节点并加载通配符证书，显示隧道启动成功 dear_backend，连接地址 api.u143125.nyat.app:33760。

旧匿名单元 dear-public-tunnel.service 已 disable --now，状态 failed/disabled；旧随机地址回 502，不再写进公开配置。Windows 本机 Sakura 里的 dsh 与新 Linux frpc 是分开的进程，不改动本机其他项目。

## 实际验收

1. curl 直接公网 HTTPS：/healthz 200，TLS verify=0，Cache-Control no-store、Permissions-Policy、nosniff、X-Frame-Options DENY；/admin.html 200。OPTIONS /api/portal/auth/login（Origin https://xushan0425.github.io）→204，精确回显该 Origin，Allow-Credentials true、Allow-Headers Authorization, Content-Type, X-Request-ID、Allow-Methods GET, POST, OPTIONS。未见 Access-Control-Allow-Origin: *。
2. GitHub Actions Deploy static portal to GitHub Pages：提交 32db03c 对应 run 53105357554 success。公开 config.js 已读到 https://api.u143125.nyat.app:33760；公网隐私页已读到版本 1.2 和 SakuraFrp，无 localhost.run 残留。
3. Playwright Chromium 正常证书校验，真实公网流程 22 PASS、0 失败（不保存口令/令牌）：Pages 首页标题和封面动效终态；跨域注册 POST 200、登录 POST 200、GET /api/portal/wechat 200；仪表盘显示真实 OpenClaw 尚未接入·未连接，无 img/canvas 假二维码或生成按钮；sessionStorage 仅有 dear.portal.token、localStorage 为空；密码不入存储或文本；退出清除标签页令牌；隐私 v1.2 披露第三方；公网后台真实管理员登录成功，四项总览数字、口令不入存储、退出回登录。随机账号 sakurapub_1514498fafe2 已退出，仅有普通测试账号记录留在试用库，无真实个人数据。
4. 既有后端 95 个 unittest 与局域网 147 项真实浏览器验收仍是后端/后台功能回归依据；本轮公网改动只涉及 docs/config.js、隐私/文档和隧道服务，未改 Python 逻辑。管理员密码和访问令牌不出现在公开仓库、截图或交付脚本。

## 仍然存在的边界

- 该地址由 SakuraFrp 免费/个人套餐承载，节点标为 BETA，有账户流量额度和第三方日志/可用性规则；不是用户自有域名、付费 SLA 或永久生产承诺。部署主机休眠/关机/断网、frpc 服务停止、樱花节点维护或超额都会使公网入口不可用。
- 公网 TLS 终止在樱花边缘；第三方节点/链路可能接触元数据与传输内容，不是端到端加密。后端仍无 WAF、登录限流、管理员操作审计或正式容量压测。
- GitHub Pages 仍是静态托管，不能代替后端；官网静态内容与后端 API 经不同站点，依赖 TLS、精确 CORS 和浏览器会话存储。若清除缓存仍看到旧后端，应确认加载的是新 config.js。
- OpenClaw CLI/插件/官方微信授权与真实消息收发仍未部署；门户与后台只读展示未连接，不会生成二维码或声称公众号自动回复。试用模型仍为部署主机上的小模型，不是正式质量评估。
- 本记录不包含任何秘密；不要在工单、截图或提交里补写 token、管理员密码或模型密钥。
