# 自有服务器部署（Alibaba Cloud Linux 3）

## 当前服务器的运行方式

当前实际项目路径为 `/root/meeting_listener`，使用 `meeting` tmux 会话运行，监听 `127.0.0.1:3820`。现有宝塔 Nginx 负责域名和 HTTPS。原 `evidenceflow.service` 已停用，避免与 tmux 抢占端口。tmux 不提供服务器重启后的自动启动。

查看服务：`tmux attach-session -t '=meeting'`，先按 Ctrl+B，再按 D 即可脱离且保留服务。新启动命令（仅在原进程已停止、3820 已空闲时使用）：

```bash
cd /root/meeting_listener
tmux new-session -d -s meeting 'cd /root/meeting_listener && exec env ENABLE_TEST_PLAN=false .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3820 --workers 1 --no-access-log --proxy-headers --forwarded-allow-ips=127.0.0.1'
curl -fsS http://127.0.0.1:3820/api/health
```

官网的[客户端下载页](https://www.serendipity-lin.cn/downloads)提供 Windows x64、macOS 通用版、Debian / Ubuntu amd64 和 Android 安装包。迁移站点时，把对应的 EXE、DMG、DEB 和 APK 单独复制到项目的 `release/` 目录，保留发布时的文件名，并确保服务进程可读。应用通过 `/download/windows`、`/download/macos`、`/download/linux` 和 `/download/android` 提供文件。安装包的 SHA-256 可在 GitHub Release 中核对。

每次更新前备份 SQLite 数据库及源码，保留 `.env`、`keys/`、`data/`、`.venv/`；仅同步源代码。新版本启动时自动增加录音、标签和 token 额度字段，应先在 SQLite 备份上验证迁移。旧会议音频和转写迁入一条同 ID 的录音，原文标识、纪要、文件均保留；重复启动不会重复迁移。旧 AI 次数按每次 34,200 token 折算，历史使用、扣费来源和退款同步转换一次。旧订单价格与权益快照不变，旧按量包余量继续永久有效，已购订阅按原约定履约。本次迁移增加分享、录音纪要、声纹分组与开发者权限。旧企业入口和任务页关闭，历史交易保留；旧共享资料归回创建者。更新时不要覆盖生产数据库。

以下是另行使用 `/opt/evidenceflow` 和 systemd 的完整安装参考，不要在当前 tmux 部署旁再启动第二个实例。

本说明适用于单台 Alibaba Cloud Linux 3 服务器，使用 Python 3.11、SQLite 和一个应用进程。域名示例为 `www.serendipity-lin.cn`，安装路径为 `/opt/evidenceflow`。服务器需要能访问模型服务和支付宝；中国大陆网站的备案、支付宝产品签约以主管部门和支付宝实际要求为准。以下是新服务器安装参考；当前服务器已完成部署和真实 0.99 元收款验证。

现有域名承载 3820 项目，切换前请备份其数据、反向代理配置和证书。之前检查时 80/443 已被占用，而 nginx 系统服务未运行，因此先确认实际接收流量的服务和它的配置，不能假定重启 nginx 就能替换现有站点。应用的 8000 端口仅监听本机，不要对公网开放。

## 1. 准备并上传文件

本机执行 `python -m scripts.make_release` 生成 `release/evidenceflow-app.tar.gz`；如需将现有生产环境配置一起迁移，运行 `python -m scripts.make_private_bundle` 生成 `release/evidenceflow-private.tar`。后者含模型 API 密钥和支付宝私钥，**未加密**，只能通过可信的加密通道上传，不要上传到 GitHub、网盘公开链接或发送给他人。两个脚本不会覆盖已有文件；如需重新生成，先自行移走旧包。两份包分别上传到服务器，例如 `/root/`。部署包不包含本机已有账户、录音和数据库；若需迁移这些数据，应另行安全备份并恢复。

## 2. 解压并安装依赖

使用服务器终端执行（示例假定文件在 `/root/`）：

```bash
sudo useradd --system --home-dir /opt/evidenceflow --shell /sbin/nologin evidenceflow
sudo tar -xzf /root/evidenceflow-app.tar.gz -C /opt
sudo tar -xf /root/evidenceflow-private.tar -C /opt
cd /opt/evidenceflow
python3.11 --version
python3.11 -m venv .venv
arch=$(uname -m)
case "$arch" in x86_64|aarch64) ;; *) echo "不支持的架构: $arch"; exit 1 ;; esac
.venv/bin/python -m pip install --no-index --find-links "vendor/wheels/$arch" --require-hashes -r requirements.lock
mkdir -p data
sudo chown -R evidenceflow:evidenceflow /opt/evidenceflow
sudo chmod 600 .env keys/*.pem
vendor/ffmpeg/$arch/ffmpeg -version | head -1
vendor/ffmpeg/$arch/ffprobe -version | head -1
```

如果 `evidenceflow` 系统用户已存在，不必重复创建。请使用具备写入 `/opt/evidenceflow` 权限的用户安装依赖。部署包已经包含 x86_64 和 aarch64 的 FFmpeg、FFprobe 及 Python 3.11 离线依赖；不需要 `dnf install ffmpeg`。二进制要求 glibc 2.28 或更高。x86_64 已在本机实际运行，aarch64 版本已校验下载文件和架构，但尚未在 ARM 服务器实机运行。如 Python 3.11 或 venv/pip 缺失，请按 [阿里云 Linux 3 Python 安装文档](https://help.aliyun.com/zh/alinux/support/install-a-newer-python-3-on-alibaba-cloud-linux-3)准备系统组件。

配置包将域名、支付宝正式网关、商家 PID、已有私钥路径及 `DATA_DIR` 配到 `.env`。若域名或部署目录改变，请同步修改配置和 systemd 文件。支付宝公私钥需保持与开放平台已登记的应用匹配，不能单独更换私钥。若选择手工配置，则复制 `.env.example` 为 `.env`，并将密钥放在仅服务账号可读的 `keys/` 目录。请勿把密钥放入前端或代码仓库。

## 3. 启动应用

```bash
sudo cp deploy/evidenceflow.service /etc/systemd/system/evidenceflow.service
sudo systemctl daemon-reload
sudo systemctl enable --now evidenceflow
sudo systemctl status evidenceflow
curl -fsS http://127.0.0.1:8000/api/health
sudo journalctl -u evidenceflow -f
```

服务仅支持一个 worker 和一台应用服务器；扩容前需要改造数据库、后台任务队列和文件存储。创建账号后，如需人工发放测试额度，在 `/opt/evidenceflow` 下执行：

```bash
sudo -u evidenceflow /opt/evidenceflow/.venv/bin/python -m scripts.grant_test_credits you@example.com --minutes 30 --tokens 160000
```

## 4. 接入现有 HTTPS 反向代理

先用 `sudo ss -lntp` 查明 80/443 的实际进程，检查其配置和证书。将该域名现有站点的请求代理到 `http://127.0.0.1:8000`，并支持 WebSocket、至少 105 MB 上传和较长请求超时。仓库 [nginx.conf](../deploy/nginx.conf) 是 Nginx 示例：其中 `limit_req_zone` 必须放入 `http {}`，证书路径应改成服务器现有证书路径。若实际使用其他代理，按其配置方式应用相同要求。不要直接覆盖整个代理配置；切换前保存原配置、验证语法并确认回滚方法。

公网 HTTPS 配置完成后检查：

```bash
curl -fsS https://www.serendipity-lin.cn/api/health
```

登录后验证录音上传、模型调用及音频转写。火山引擎文件转写需要能够访问项目生成的临时签名 HTTPS 音频地址；浏览器麦克风也需要 HTTPS。SSL 证书续期、域名解析和服务器防火墙需由服务器管理员配置。

## 5. 支付宝验收

1. 在 [支付宝 AI 网页应用收款接入指南](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/ai-web-app-payment-integration-guide.html)完成产品开通、签约、网站信息和正式密钥配置。未上线网站可按支付宝页面要求提供首页、服务页和支付页截图；额度和有效期以审核为准。
2. 异步通知地址为 `https://www.serendipity-lin.cn/api/payments/alipay/notify`，回跳地址为 `https://www.serendipity-lin.cn/?payment=return`。回跳仅供展示；发放额度依赖经过验签和订单核对的通知或主动查单结果。
3. 先用对应的沙箱 AppID、密钥和网关完成沙箱端到端支付、重复通知及异常金额测试，再切换回正式配置并核实签约、退款和对账流程。2026-11-26 已通过官方 Agent 支付完成真实 0.99 元交易，收到并验签支付宝通知，确认重复通知没有重复发放额度；正式退款仍需另行在支付宝后台测试。

## 6. 备份

定期使用 SQLite 的 `.backup` 命令制作一致性数据库备份，并备份整个 `/opt/evidenceflow/data/` 中的会议文件及必要的配置；将密钥与备份加密保存并演练恢复。现阶段邮箱验证码、找回密码、自助退款、完整运维监控及多机扩容尚未完成，公开商用前需要补齐；其他限制见 README。
