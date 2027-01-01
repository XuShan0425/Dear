# Dear 公网发布记录 · GitHub Pages + 临时 HTTPS 后端

> 记录时间：2027-01-01（Asia/Hong_Kong）。本次用户请求：『帮我上线对公网开放，网站托管到 github 上』。本记录只说明当前真实部署；不是永久生产上线或安全认证。

## 1. 现在可直接打开的地址

| 用途 | 地址 | 托管/链路 |
|---|---|---|
| 正式《夜航》官网（公网） | <https://xushan0425.github.io/Dear/> | GitHub Pages，纯静态 HTML/CSS/JS |
| 同色隐私与数据说明 v1.1 | <https://xushan0425.github.io/Dear/privacy.html> | GitHub Pages 静态页 |
| 真实注册/登录/OpenClaw 只读状态 | 官网第 07 页 `#account`，或 <https://xushan0425.github.io/Dear/#account> | 浏览器从 Pages 跨域调用临时 HTTPS 后端 |
| 后台（瑞士极简运营台） | <https://192c34c522acbe.app.lhr.life/admin.html> | localhost.run 临时公网隧道 → 部署主机 Dear :8080 |
| 临时后端健康检查 | <https://192c34c522acbe.app.lhr.life/healthz> | 同上，返回 {"ok":true} |
| 局域网验收入口 | <https://192.168.0.115:8443/>（自签证书） | 部署主机 Caddy :8443；LAN 完整功能 |

当前公网临时子域是 `192c34c522acbe.app.lhr.life`，已写入 `docs/config.js` 并随 Pages 发布。它是 localhost.run 免费层的网络会话，**可能周期性轮换或因断线失效**；如变化，需更新 `docs/config.js` 的 `apiBase`、重新推送/触发 Pages，并把新地址给用户。

## 2. 为什么分成静态站和后端

GitHub Pages 只能托管静态文件，不能运行 Dear 的 Python API、SQLite、后台管理员会话或模型。因此：

```text
浏览器
  ├─ GET 官网 / 隐私 / CSS / JS ─────→ GitHub Pages（HTTPS）
  └─ POST/GET /api/portal/* ─────────→ localhost.run HTTPS 边缘
                                         │ SSH 反向隧道
                                         ▼
                                  部署主机 127.0.0.1:8080
                                   ├─ Dear Python + SQLite
                                   └─ 只读 OpenClaw 状态探测
       管理后台 /admin.html ───────→ 同一临时 HTTPS 后端
```

- GitHub Pages 只收到静态访问元数据；注册/登录请求从浏览器**直接**发到隧道地址，不经过 GitHub Pages 的服务器端。
- 后端仍只监听回环 127.0.0.1:8080；未把明文 8080 开放公网。
- 门户令牌只放当前标签页 `sessionStorage`，浏览器 `localStorage` 保持空；真实跨域流程实测通过。
- 后台仍用专属 HttpOnly/Secure Cookie，只在临时后端 URL 下使用；未把管理员密码写入仓库、Pages、脚本或日志。

## 3. GitHub 托管与发布证据

- 仓库：<https://github.com/XuShan0425/Dear>（公开）。main 首个发布提交 `d0d798f`：188 files changed，24942 insertions，1830 deletions，包括此前《夜航》官网、隐私、后台、OpenClaw 只读方向、部署和测试/交付记录。
- 工作流 `.github/workflows/pages.yml`：checkout@v4 → configure-pages@v5 → upload-pages-artifact@v3（path: docs）→ deploy-pages@v4；push main / workflow_dispatch 触发。Actions run 53083671936 的 build 与 deploy 均成功。
- Pages API：`build_type=workflow`，`https_enforced=true`，公开 URL <https://xushan0425.github.io/Dear/>。实测 HTTP 200，由 GitHub.com 提供；privacy、portal.js、nocturne.css、config.js 均 200。
- 仅 docs/ 供 Pages 公开；Python 后端、SQLite、管理员密码、API 密钥不发布。源码仓库含测试账号名、合成风险摘要、LAN 地址与验收截图——已扫描无真实密钥/管理员密码，如未来放入真实用户数据必须先移出 Git。
- 本轮隐私 v1.1、文档和公网验收记录是 `d0d798f` 之后的增补提交，见 `git log --oneline -3`；提交只含文本记录/静态文档，不增加任何秘密。

## 4. 公网后端与失败尝试

- 云防火墙/域名未提供，部署主机在家庭 LAN 内。先尝试 Cloudflare Quick Tunnel：经当前可用代理仍收到 `429` / `quick tunnel provisioning failed`，直连超时；失败服务已停用并禁用，模板 `dear-tunnel.service` 只作失败记录，不运行。
- 最终采用 localhost.run 免费 SSH 反向隧道。远端用户级 systemd 单元 `dear-public-tunnel.service`（可从当前目录同名文件复核）：

```ini
# 实际远端 ~/.config/systemd/user/dear-public-tunnel.service
[Unit]
Description=Dear temporary public HTTPS reverse tunnel (localhost.run free tier)
Documentation=https://localhost.run/docs/
After=network-online.target dear.service
Wants=dear.service

[Service]
Type=simple
ExecStart=/usr/bin/ssh -T -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -R 80:localhost:8080 nokey@localhost.run
StandardOutput=append:/home/tong/dear/logs/localhost-run.log
StandardError=append:/home/tong/dear/logs/localhost-run.log
Restart=on-failure
RestartSec=8

[Install]
WantedBy=default.target
```

- 2027-01-01 核验：`dear.service`、`dear-caddy.service`、`dear-llm.service`、`dear-public-tunnel.service` 均 active；`dear-tunnel.service` inactive。隧道日志显示免费层 burst 限额提示与域名周期轮换提示，故不承诺稳定性。
- 后端默认 CORS 仅精确允许 `https://xushan0425.github.io` 等受控来源。实测预检/实际请求带 `Access-Control-Allow-Origin: https://xushan0425.github.io`、`Vary: Origin`；Pages `config.js` 指向 HTTPS 隧道。
- 免费路径没有自控域名、uptime SLA、WAF 或登录限流。第三方隧道可能接触传输内容与元数据（不等同端到端加密）。长期生产应改为自有域名 + 自主可控稳定后端 HTTPS + 边缘防护、登录限流/管理员审计，再考虑正式模型供应商与真实 OpenClaw Gateway。

## 5. 公网真实验收（实际公网访问，不是本地 mock）

### 5.1 静态 Pages 与动画

- `_public_motion_check.py`：公开 GitHub Pages 实测 t≈117ms 时标题/太阳 opacity=0、装饰已开始出现，动画 nc-rise / nc-lift / nc-sun-in / nc-pulse-in 状态 running；约 1s 标题0.9869、太阳0.9776；再等2s 标题/太阳/装饰全部1，只有 56 秒循环轨道继续。说明首帧较暗是入场，不是静态托管故障。
- `github-pages-home.png` 是公开页亮起后的真实首屏；`github-pages-account.png` 是 Pages 上实际跨域表单。

### 5.2 公开 Pages 的真实跨域账号流程

`verify_public_github.py` 以普通 Chromium、无忽略证书错误，访问 Pages 并注册随机测试账号 `ghpub_114337c305a5`（密码只在进程内，不落日志），结果 `PUBLIC_GITHUB_OK 16 checks`，输出 `public_github_result.txt`：

- Pages 标题/首页动画完成，单卡账号面板加载；config 的 HTTPS 隧道地址生效。
- 真实跨域 POST `/api/portal/auth/register` → 200，界面提示注册成功。
- 真实跨域 POST `/api/portal/auth/login` → 200，进入 `.dash`；GET `/api/portal/wechat` → 200，显示 OpenClaw 未连接/尚未接入，无 img/canvas 二维码、无生成码按钮。
- `sessionStorage` 仅 `dear.portal.token`、`localStorage` 0 项；未把密码写入存储/输出。
- 无 pageerror/requestfailed；点退出后令牌清空、提示已退出。隐私页 HTTP200，正文含 OpenClaw 边界。
- 公开截图：`github-pages-dashboard.png`、`github-pages-account.png`、`github-pages-privacy.png`。测试注册账号保留在部署主机试用 SQLite，不记密码；退出后其会话撤销。

### 5.3 之前 147 项真实 LAN 发布验收仍有效

`../final-nocturne/release_qa_result.txt`：当前发布版（同一 app 代码）真实桌面/手机注册、错误、登录、主题颜色、动效连续性、减少动效、键盘/触摸、OpenClaw 只读、后台五区、风险标记、全部下线与数据保留 147 checks。公网新增改动是 `docs/config.js` 静态配置与隐私/文档，不改变 Python 服务逻辑。

## 6. 隐私说明本次实际变化

- `docs/privacy.html` 版本 1.1，更新 2027-01-01，适用改为 GitHub Pages 公网试用 · 临时 HTTPS 后端。
- 明确静态官网托管 GitHub 的访问元数据；注册、登录、状态请求和可能的后端对话经 localhost.run 隧道；第三方隧道可能终止 TLS、接触传输中的账号名、提交的密码、令牌、请求正文/连接元数据并可能按其政策记录日志，不宣称端到端加密。
- 明确模型在部署主机，不在用户设备；Dear SQLite/备份仍在部署主机，退出不删除；GitHub、localhost.run、OpenClaw/腾讯/模型供应商不在 Dear 管理员删除权限内。
- 明确当前公开试用无专属 WAF/登录限流/容量保障，不应填写敏感身份、银行、住址等；OpenClaw 仍未安装未连接。
- 首页第 06 页同步改为公网路径摘要，视觉仍为《夜航》同色同结构。页面没有新增任何外域字体、追踪器或 CDN。

## 7. 未完成与长期上线事项

- localhost.run 免费隧道无 SLA，日志明确提示域名周期轮换/免费 burst 限额；当前地址不是永久地址，重启或轮换后可失效。后台也依赖此隧道从公网访问，LAN 地址仍可用。
- 部署主机是家用 LAN 上的 Windows 宿主内 Ubuntu 虚拟机/环境；未做正式公网压力、可用性、备份异地灾备。
- 未提供域名/云账号，未购买稳定隧道或 VPS；Cloudflare Named Tunnel 等长期方案未配置。
- 登录/注册限流、失败锁定、WAF、管理员操作审计、用户自助删除/导出、正式模型供应商评审与真实 OpenClaw 授权/消息收发都尚未完成。
- 公网测试账号、历史合成风险事件等保留；没有任何真实用户危险事件或真实微信消息被伪造。

## 8. 重现检查

```bash
gh run list --repo XuShan0425/Dear --limit 3
curl -sS -L -o /dev/null -w '%{http_code}\n' https://xushan0425.github.io/Dear/
PYTHONUTF8=1 python project-records/deliveries/public-launch/verify_public_github.py
```

第二个检查会创建新的 `ghpub_*` 随机测试账号，请勿在正式用户库随意反复运行。