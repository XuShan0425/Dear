/*
 * 文件：docs/config.js
 * 这个文件实现什么功能：Dear 静态官网的公开运行时配置，仅声明后端 API 的基地址。
 * 它负责什么：在所有页面脚本之前设置 window.DEAR_PORTAL_CONFIG；apiBase 为空白时由 portal.js 判断能否同源访问。
 * 它不负责什么：不存放任何密钥、令牌、账号或微信凭据；不读取 URL 参数、localStorage 或远程配置。
 * 对外暴露什么：window.DEAR_PORTAL_CONFIG（已冻结的只读对象）。
 * 部署提示：发布到 GitHub Pages 等纯静态托管前，请把 apiBase 改成实际可用的 HTTPS 后端地址，例如 https://api.example.com；
 *           末尾是否带斜杠都可以，页面会去掉末尾斜杠再拼接 /api/portal/...。留空时只有本机后端 /site 或本机回环地址预览才会同源请求。
 */
window.DEAR_PORTAL_CONFIG = Object.freeze({ apiBase: "" });
