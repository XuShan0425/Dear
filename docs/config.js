/*
 * 文件：docs/config.js
 * 这个文件实现什么功能：Dear 静态官网的公开运行时配置，仅声明后端 API 的基地址。
 * 它负责什么：在所有页面脚本之前设置 window.DEAR_PORTAL_CONFIG；apiBase 为空白时由 portal.js 判断能否同源访问。
 * 它不负责什么：不存放任何密钥、令牌、账号或微信凭据；不读取 URL 参数、localStorage 或远程配置。
 * 对外暴露什么：window.DEAR_PORTAL_CONFIG（已冻结的只读对象）。
 * 当前发布：官网是 GitHub Pages 纯静态站；账号与 OpenClaw 只读状态由下面这个 HTTPS 后端提供。
 *           当前地址为 Cloudflare 受阻后启用的 localhost.run 临时公网隧道；如隧道更换，需更新此值并重新发布 Pages。
 *           这里只放公开地址，不放管理员密码、模型密钥、Cookie 或微信凭据。
 */
window.DEAR_PORTAL_CONFIG = Object.freeze({ apiBase: "https://91cd6fb1bee5ea.app.lhr.life" });
