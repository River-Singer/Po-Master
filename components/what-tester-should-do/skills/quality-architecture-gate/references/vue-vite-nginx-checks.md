# Vue + Vite + Nginx 综合检查

## Vue/Vite

- `package.json`、锁文件和 Node 版本一致；
- `vite.config.*` 的 `base` 与部署路径一致；
- 环境变量只暴露允许进入浏览器的值；
- 不写死 localhost、开发机地址和临时网关；
- 路由懒加载生效；
- 动态 import 失败可恢复；
- Pinia/Query 职责不重复；
- Axios/fetch 拦截器不重复注册；
- 组件卸载时取消请求、订阅和 timer；
- 大对象避免无必要深响应式；
- 纯计算函数不直接接收 Vue reactive 对象；
- 计算预览与正式 API 口径有一致性测试。

## Nginx/部署

- `/` 返回当前 `index.html`；
- History 路由刷新有 SPA fallback；
- `/api` 不被错误回落到 `index.html`；
- proxy_pass 尾斜杠与后端路径一致；
- JS/CSS/MIME 正确；
- `index.html` 不长期缓存；
- 带 hash 的 assets 可长期缓存；
- 发布时避免旧 HTML 引用已删除 chunk；
- gzip/brotli/CDN 规则不冲突；
- Cookie Domain/Path/Secure/SameSite 正确；
- 上传大小、长请求超时、502/504 展示合理；
- SSE 关闭代理缓冲；
- WebSocket Upgrade 配置正确；
- HTTPS 和重定向无循环；
- source map 暴露策略符合项目安全要求。

## 部署后浏览器检查

1. 首页和登录页；
2. 内部导航；
3. 关键路由直达和刷新；
4. 动态 chunk；
5. 核心 API；
6. 401/403/5xx；
7. 控制台和 Promise rejection；
8. 列表、详情、返回；
9. 退出登录；
10. 强刷、普通刷新和旧版本缓存；
11. 弱网/延迟下 loading 和重试；
12. 关键只读 E2E。
