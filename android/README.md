# Android 客户端

手机界面的入口在 `static/mobile/index.html`。Android Activity 使用系统 WebView，调用系统麦克风权限、文件选择器和文档保存框。订阅和额度包在网页端购买。手机端可以查看套餐、订单状态和剩余额度。数据、登录和额度使用现有服务，应用需要联网。

## 预览

在仓库根目录启动现有 FastAPI 服务后，打开其 `/static/mobile/index.html` 即可测试手机布局。可在浏览器开发工具中选择 Android 手机尺寸。当前服务器另设 5866 HTTPS 端口，正式域名的 `/static/android/mobile/index.html` 也提供同一份前端。

当前服务器的手机前端独立放在 `/root/meeting_listener/static/android`。更新时从已检出的源码执行以下命令，现有的 3820 服务会直接提供这些静态文件。

```sh
cd /root/meeting_listener
install -d static/android/mobile
install -m 644 static/app.js static/profile.js static/friends.js static/style.css static/logo.svg static/android/
install -m 644 static/mobile/mobile.js static/mobile/mobile.css static/mobile/index.html static/android/mobile/
```

5866 的独立 Nginx 配置见 `deploy/android-preview.nginx.conf`，沿用该域名的证书，并将 API 和 WebSocket 转到 3820。该配置使用宝塔 Nginx 的 Lua 目录。在此服务器上首次启动预览可执行以下命令。

```sh
cd /root/meeting_listener
install -d .mobile-preview/logs
install -m 644 deploy/android-preview.nginx.conf .mobile-preview/nginx.conf
/www/server/nginx/sbin/nginx -p /root/meeting_listener/.mobile-preview/ -c /root/meeting_listener/.mobile-preview/nginx.conf -t
tmux new-session -d -s meeting-mobile-preview '/www/server/nginx/sbin/nginx -p /root/meeting_listener/.mobile-preview/ -c /root/meeting_listener/.mobile-preview/nginx.conf'
```

## 安装包

工程使用 JDK 17、Android SDK 35 和项目内的 Gradle Wrapper。验收通过后可在 `android/` 中执行 `./gradlew :app:assembleDebug` 生成可侧载的测试包。发布包应使用应用持有者保管的签名密钥。手机端仅访问 HTTPS 接口，服务密钥由服务器保存。

## 测试

安装 Playwright 的 Python 包和 Chromium 后，在仓库根目录运行 `python -m pytest -q`。手机界面测试单独启动临时数据库并通过真实 HTTP 接口检查注册、设置、底部导航和会议操作。
