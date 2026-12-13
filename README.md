# DaddyKillerBOT (`@DaddyKillerBOT`)

面向 **Telegram 中文搜索群** 的轻量级、高性能、纯规则/正则广告与垃圾信息专杀机器人。

- **零外部 API 成本**：100% 本地反混淆清洗 + 12 层短路规则/正则引擎。
- **轻量低内存**：仅依赖 `aiogram>=3.13.0,<4.0.0` 与 Python 内置 `sqlite3`（WAL 模式），无 Redis/ORM。
- **热配置**：每个群独立配置开关、词库、正则、白名单，全斜杠命令实时生效无需重启。
- **防编辑绕过**：同时监听 `message` 与 `edited_message`。

## 快速启动

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# 编辑 .env 填入 BOT_TOKEN 和 SUPER_ADMINS

python bot.py
```

## 群内权限要求

将 `@DaddyKillerBOT` 拉入群组并设为管理员，开启以下权限：
- 删除消息 (`Delete messages`)
- 封禁/限制成员 (`Ban users`)

建议立即把群内自有的搜索机器人加入白名单：
```text
/whitelist @YourSearchBot
```

## 管理员斜杠命令

| 命令 | 说明 |
| :--- | :--- |
| `/start`, `/help` | 查看命令说明 |
| `/status` | 查看当前群开关、规则数、白名单数与累计拦截统计 |
| `/set <key> <value>` | 修改单个配置项（立即生效） |
| `/addword <词>` / `/delword <词>` / `/words` | 增删查自定义违禁词 |
| `/addregex <正则>` / `/delregex <正则>` / `/regexes` | 增删查自定义正则（自动语法校验） |
| `/whitelist [user_id\|@username]` | 加白（支持回复消息，加白 ID 同时清零违规次数） |
| `/unwhitelist [user_id\|@username]` | 移出白名单 |
| `/wl` | 查看当前群白名单 |
| `/test <文本>` | 离线模拟检测文本（不计入防刷屏） |

## 运行单元测试

```bash
python -m unittest discover -s tests -v
```

## VPS 部署参考 (`dk.wocao.club`)

```ini
# /etc/systemd/system/daddykiller.service
[Unit]
Description=DaddyKillerBOT Telegram Anti-Spam Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/dk.wocao.club
ExecStart=/opt/dk.wocao.club/.venv/bin/python bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

启用服务与每分钟自动同步（无需配置 IP/端口/Webhook）：

```bash
chmod +x /opt/dk.wocao.club/deploy/sync.sh
systemctl daemon-reload
systemctl enable --now daddykiller

# 添加定时同步（检测到 GitHub 新提交时自动拉取、按需更新依赖并重启）
(crontab -l 2>/dev/null; echo "* * * * * /opt/dk.wocao.club/deploy/sync.sh >> /var/log/daddykiller-sync.log 2>&1") | crontab -
```
