/**
 * portal-viewport.js — 设计方案共用的门户视图位置修正（仅展示层）。
 *
 * 实现什么：手机上的登录表单比一屏长，用户滚到底提交成功后，新的仪表盘沿用旧 scrollTop，
 * 会一打开就落在中间、错过问候与登录说明。本脚本只在「进入仪表盘」的那次视图切换把账户页滚回顶部。
 * 负责：观察既有 #account-app 的 DOM 视图变化并修正所在 .slide.scrollTop。
 * 不负责：认证、令牌、网络请求、表单、布局、聊天或任何后端业务；不修改 portal.js，不读取输入值。
 * 对外暴露：无全局对象、无自定义事件；加载后自动运行一次观察。
 * 依赖：docs/assets/portal.js 生成的 #account-app/.dash；父级 .slide（各概念页的账户章节）。
 */
(function () {
  "use strict";
  var app = document.getElementById("account-app");
  if (!app || typeof MutationObserver === "undefined") return;
  var showingDashboard = !!app.querySelector(".dash");
  function alignEnteringDashboard() {
    var nowDashboard = !!app.querySelector(".dash");
    if (nowDashboard && !showingDashboard) {
      var stage = app.closest(".slide");
      if (stage) stage.scrollTop = 0;
    }
    showingDashboard = nowDashboard;
  }
  // portal.js 只整体替换子节点，所以观察 childList 足够；不订阅属性，避免滚动或样式更新产生循环。
  new MutationObserver(alignEnteringDashboard).observe(app, { childList: true });
}());
