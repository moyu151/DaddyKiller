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

## 交互方式（私聊按钮面板 + 群内快捷操作）

- **机器人私聊（完整按钮面板）**：私聊 `@DaddyKillerBOT` 发送 `/start` 或 `/panel`，即可选择你管理的群组，通过按钮完成所有配置：
  - ⏸ 一键暂停/开启拦截、9 项拦截开关逐项点击切换
  - ⚙️ 处置方式切换（仅删帖 / 删帖+禁言 / 删帖+封禁）与字数/行数/刷屏/禁言/升级封禁阈值预设及自定义输入
  - 🚫 自定义违禁词库、🧩 自定义正则、✅ 白名单（分页查看、点击删除、支持批量/转发添加）
  - 🧪 离线模拟测试（不影响防刷屏计数）
- **群组内（极简快捷方式）**：
  - `/panel`、`/status` — 查看群状态并提供一键直达私聊设置面板的按钮
  - `/wl [user_id|@username]`、`/unwl [user_id|@username]` — 回复消息或传参快捷加白/移出白名单
  - `/del`、`/mute [分钟]`、`/ban` — 回复消息快捷删帖/禁言/封禁
  - `/test <文本>` — 群内快速离线检测

## 运行单元测试

```bash
python -m unittest discover -s tests -v
```

## 安全本地批量导入词库（不经过 Telegram 聊天）

在 VPS 上直接编辑文本文件（每行或逗号分隔，支持 `#` 注释），然后执行：

```bash
.venv/bin/python import_words.py words.txt                 # 导入全局违禁词
.venv/bin/python import_words.py words.txt --type delete   # 导入全局删除词（仅删不罚）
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
