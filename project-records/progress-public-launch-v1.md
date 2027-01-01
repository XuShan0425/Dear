# 公网发布与 GitHub Pages · 进度台账

- 目标（用户 2027-01-01 请求）：『帮我上线对公网开放，网站托管到 github 上』。
- 交付定义：公开 GitHub Pages 可打开《夜航》官网；真实门户跨域流程公网实测；明确第三方边界与稳定性限制；记录验证证据。已达成本轮范围，不扩展为长期生产部署。

## 完成清单

- [x] 盘点后端与 Pages，确认 Pages 仅静态、Python/SQLite 需独立公网 HTTPS。
- [x] 更新并推送 Pages workflow，启用 GitHub Actions 类型 Pages；构建部署成功；公开地址 HTTP200。
- [x] 将当前门户临时后端地址写入静态 `docs/config.js`，不提交任何密钥；后端精确 CORS 允许 Pages 源。
- [x] 尝试 Cloudflare Quick Tunnel（429/超时失败并禁用）；改用 localhost.run 临时 SSH 反向隧道并设置自动重连。
- [x] 真实 Chromium 从 GitHub Pages 完成跨域注册、登录、OpenClaw 未接入显示、退出、隐私页 16 项检查通过。
- [x] 隐私说明升级 v1.1：写明 GitHub Pages、localhost.run、部署主机 SQLite/模型、第三方可见范围与免费隧道限制。
- [x] README/PROJECT_GUIDE/deploy/CHANGELOG 与交付报告同步；截图、结果、单元文件留痕。
- [x] 关键变更提交推送 GitHub；本地无未提交秘密。

## 证据

- [验收报告](deliveries/public-launch/REPORT.md)
- [真实公网结果 16 项](deliveries/public-launch/public_github_result.txt)
- [公开 Pages 首屏](deliveries/public-launch/github-pages-home.png)、[真实跨域登录后门户](deliveries/public-launch/github-pages-dashboard.png)、[公开隐私页](deliveries/public-launch/github-pages-privacy.png)
- 本地《夜航》LAN/桌面/手机 147 项发布验收仍在 `deliveries/final-nocturne/`。

## 未完成／边界（不是已完成的生产承诺）

- [ ] 自有稳定域名与长期公网 HTTPS 后端（当前 localhost.run 免费随机子域，可能轮换/断线/限速）。
- [ ] WAF、登录/注册限流、锁定、管理员操作审计、正式容量/备份恢复演练。
- [ ] 用户自助删除/导出、正式模型供应商与留存评审。
- [ ] 真实 OpenClaw CLI/插件、微信扫码授权、消息收发（当前未安装、未连接；只读状态显示尚未接入，无假二维码）。
- 当前部署为公开试用；含合成测试数据与测试账号，无真实用户微信内容。