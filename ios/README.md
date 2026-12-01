# iPhone 和 iPad

客户端支持 iOS / iPadOS 15 及以上。使用 WKWebView 加载手机界面，共用服务端账号、录音、好友和额度。购买订阅及额度包时提示前往网页端。导出纪要后可以使用系统分享菜单存入「文件」。

`EvidenceFlow-iOS-1.0.0-unsigned.ipa` 是供后续签名的真机构建产物。安装到普通设备需要匹配的苹果签名和分发方式。有 Mac 时，也可以在 Xcode 打开 `EvidenceFlow.xcodeproj`，选择自己的开发团队和可用的 Bundle ID，连接自己的 iPhone 运行。分发测试版可在配置签名后通过 Xcode Archive 导出。

仓库的 iOS client 工作流使用 Xcode 构建 arm64 IPA，并另外在 iPhone 模拟器安装、启动模拟器版本。
