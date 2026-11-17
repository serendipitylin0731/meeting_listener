# 自有服务器部署（Ubuntu 24.04）

以下步骤使用 Ubuntu 24.04 自带的 Python 3.12 部署单台服务器；其他系统需准备 Python 3.11 或更高版本。假设域名为 `meet.example.com`，项目路径 `/opt/evidenceflow`。这是可复现部署方法，不代表当前已经部署到公网或完成商用验收。请先准备 Linux 服务器和指向其公网 IP 的域名；中国大陆服务器及网站可能需要备案，按云服务商与支付宝实际要求办理。放行 80/443 端口，不公开 8000 端口。

## 1. 安装软件与上传代码

```bash
sudo apt update
sudo apt install -y python3 python3-venv ffmpeg nginx certbot sqlite3
sudo useradd --system --home /opt/evidenceflow --shell /usr/sbin/nologin evidenceflow
sudo mkdir -p /opt/evidenceflow
```

将项目目录上传到 `/opt/evidenceflow`，不要上传 `.venv/`、`data/`、测试截图，也不要将 `.env` 提交到代码仓库。进入目录后：

```bash
cd /opt/evidenceflow
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo mkdir -p data
sudo cp -n .env.example .env
sudo chown -R evidenceflow:evidenceflow /opt/evidenceflow
sudo chmod 600 .env
```

在服务器上编辑 `/opt/evidenceflow/.env`：填入现有三个 API Key；设置 `PUBLIC_BASE_URL=https://meet.example.com`、`DATA_DIR=/opt/evidenceflow/data`、`COOKIE_SECURE=true`。DeepSeek 模型默认 `deepseek-flash`。勿将密钥填进前端、截图或聊天。标准版文件识别要求火山引擎能够通过此 HTTPS 域名访问临时签名音频链接，转写任务通常在 3 小时内完成。

## 2. 申请证书和配置 Nginx

域名解析生效后，可先临时用仅监听 80 端口的 Nginx 站点或停止 Nginx 申请证书。示例使用 standalone（端口 80 必须空闲）：

```bash
sudo systemctl stop nginx
sudo certbot certonly --standalone -d meet.example.com
sudo systemctl start nginx
```

把 [nginx.conf](../deploy/nginx.conf) 复制到 `/etc/nginx/sites-available/evidenceflow`，将其中 `your-domain.example` 替换为实际域名。在 `/etc/nginx/nginx.conf` 的 `http {}` 中加入模板顶部的 `limit_req_zone` 定义。然后启用并检查：

```bash
sudo ln -s /etc/nginx/sites-available/evidenceflow /etc/nginx/sites-enabled/evidenceflow
sudo nginx -t
sudo systemctl reload nginx
```

留意默认站点和端口冲突。配置证书自动续期，并定期检查 `sudo certbot renew --dry-run`。Nginx 代理 WebSocket，HTTPS 是远程使用浏览器麦克风的必要条件。

## 3. 启动服务

```bash
sudo cp deploy/evidenceflow.service /etc/systemd/system/evidenceflow.service
sudo systemctl daemon-reload
sudo systemctl enable --now evidenceflow
sudo systemctl status evidenceflow
curl -fsS https://meet.example.com/api/health
```

查看日志：`sudo journalctl -u evidenceflow -f`。本版本使用 SQLite 和进程内后台轮询，请保持 **1 个 worker、1 台应用服务器**；扩容需先改造队列、文件存储和数据库。创建账号后可使用 README 中的管理员测试额度命令，运行时请以 `evidenceflow` 身份执行，例如：

```bash
sudo -u evidenceflow /opt/evidenceflow/.venv/bin/python -m scripts.grant_test_credits you@example.com --minutes 30 --requests 20
```

请先 `cd /opt/evidenceflow` 再运行上述命令。不要在公网开放免费额度发放接口。

## 4. Vibe Pay 正式配置与联调

1. 使用你的支付宝账户进入 [Vibe Pay AI 网页应用收款接入指南](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/ai-web-app-payment-integration-guide.html)，完成主体认证、签约、网站信息和密钥配置。你页面显示未上线可通过首页、服务页、支付页截图申请，但收款额度和使用期限以审核为准。
2. 自行在服务器生成应用 RSA2 密钥，私钥留在服务器，按照支付宝页面要求上传应用公钥并取得 **支付宝公钥**；二者不是同一个公钥。将两个 PEM 文件放进只有服务账号可读取的目录。别把私钥发到聊天或代码仓库。
3. 在 `.env` 设置 `ALIPAY_APP_ID`、`ALIPAY_PRIVATE_KEY_PATH`、`ALIPAY_PUBLIC_KEY_PATH`、`ALIPAY_GATEWAY`，并设置上述 HTTPS 公网地址。注意选择沙箱或正式环境对应的 AppID、公私钥及网关，不要混用。
4. 支付宝异步通知地址是 `https://meet.example.com/api/payments/alipay/notify`，回跳地址是 `https://meet.example.com/?payment=return`；回跳仅供展示，以经过验签、核对 AppID、订单号、金额与状态的异步通知为准。
5. 重启服务后先进行沙箱端到端支付、重复通知、网络中断和异常金额测试，再验证正式环境的签约状态、对账和退款流程；本仓库尚未完成支付宝官方沙箱或真实交易联调。

## 5. 备份与安全

使用 `sqlite3 /opt/evidenceflow/data/evidenceflow.sqlite3 '.backup /安全备份目录/evidenceflow.sqlite3'` 制作一致性备份，配合备份 `data/audio/`、`data/original/` 和部署配置；使用加密备份并定期恢复演练。保护服务器密钥和会议录音、限制 SSH 登录、保持系统更新。不要备份或分享 `.env` 和密钥到公开位置。生产使用前补充身份验证、审计、告警、退款对账和灾难恢复能力，限制开放注册与模型用量；详见 README 当前限制。
