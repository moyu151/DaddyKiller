"""Built-in spam/ad keywords and compiled regex rules for DaddyKillerBOT."""

from __future__ import annotations

import re

from cleaner import compact_text

# High-frequency Chinese grey-market, porn, gambling, scam & traffic-diversion terms.
# Kept specific to avoid false positives on normal Chinese search group queries.
_RAW_BUILTIN_KEYWORDS: tuple[str, ...] = (
    # Traffic diversion / solicitation
    "加微领取", "加v领取", "进群领福利", "进群领取", "私聊领取", "私信领取",
    "点击领取", "扫码进群", "免费进群", "拉你进群", "加我拉群", "福利群",
    "开车群", "约炮群", "吃瓜群", "资源群加", "老司机群", "内部福利群",
    "诚招代理", "招收代理", "诚聘兼职", "居家兼职", "宝妈兼职", "手机兼职",
    "日结兼职", "刷单兼职", "一单一结", "日入过千", "月入过万", "稳赚不赔",
    "导师带单", "免费带单", "精准计划", "网赚项目", "暴利项目", "灰色项目",
    "偏门赚钱", "招推广", "招代理", "引流脚本", "微商货源", "一手货源",
    # Porn / adult services
    "同城约炮", "附近约炮", "同城空降", "外围上门", "高端外围", "外围女",
    "上门服务", "兼职上门", "学生妹上门", "少妇上门", "丝足按摩", "包夜",
    "裸聊", "色情直播", "成人直播", "黄播", "迷药", "春药", "听话水",
    "三唑仑", "海角社区", "约炮软件", "约炮神器",
    # Gambling
    "百家乐", "体育盘口", "彩票计划", "六合彩", "棋牌代理", "娱乐城",
    "真人视讯", "电子游艺", "在线博彩", "赌球", "买球", "滚球盘",
    "杀猪盘", "太阳城娱乐", "威尼斯人娱乐", "澳门新葡京", "皇冠体育",
    # Grey-market / illegal finance / black-hat
    "代开发票", "开发票", "增值税发票", "办假证", "办理假证", "刻章办证",
    "无抵押贷款", "信用卡套现", "网贷强开", "花呗套现", "白条套现",
    "跑分洗钱", "承兑跑分", "跑分团队", "收银行卡", "卖银行卡", "银行卡四件套",
    "对公账户", "代收代付", "免费领u", "高价收u", "卖微信号", "收微信号",
    "实名微信号", "协议号", "直登号", "出售tg号", "飞机号出售", "老号出售",
    "查开房记录", "手机定位找人", "查档", "户籍查询", "开盒", "社工库",
    "短信轰炸", "呼死你", "假钞", "高仿币", "复刻手表", "莆田鞋一手",
)

RAW_BUILTIN_KEYWORDS: tuple[str, ...] = _RAW_BUILTIN_KEYWORDS

# Pre-compacted so matching against compact_text() is always exact and fast.
BUILTIN_KEYWORDS: tuple[str, ...] = tuple(
    dict.fromkeys(w for w in (compact_text(k) for k in _RAW_BUILTIN_KEYWORDS) if w)
)

# Layer 7: explicit URL / spaced Telegram link obfuscation (e.g. "t . m e / xxx").
SPACED_TG_LINK_RE = re.compile(
    r"(?:https?\s*:\s*/\s*/\S+|t\s*\.\s*m\s*e\s*/\s*[a-z0-9_+]+|"
    r"telegram\s*\.\s*(?:me|dog)\s*/\s*[a-z0-9_+]+)",
    re.IGNORECASE,
)

# Layer 8: @username mentions in plain text (excluding email-like local@domain).
MENTION_RE = re.compile(r"(?<![a-zA-Z0-9_.])@([a-zA-Z0-9_]{3,32})\b")

# Layer 11.1: External domain / bare link regex (controlled by block_links).
EXTERNAL_DOMAIN_RE = re.compile(
    r"(?<![a-z0-9@])"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?\.)+"
    r"(?:com|cn|net|org|top|xyz|cc|vip|club|me|io|app|shop|bet|tv|la|co|"
    r"icu|site|online|store|fun|live|pro|info|biz|gg|ly|to|hk|tw|uk|us|ru|jp|kr)"
    r"(?:/[^\s]*)?",
    re.IGNORECASE,
)

# Layer 11.2: WeChat / QQ / contact diversion regex on normalized text.
# Anti-false-positive constraint: the account handle MUST contain at least 1 digit
# `(?=[a-z0-9_-]*\d)` so normal queries like "微信 python 机器人" are NOT flagged.
CONTACT_NORMALIZED_RE = re.compile(
    r"(?:微信|威信|薇信|微芯|维信|v信|v芯|加v|加微|加我|联系|扣扣|企鹅|电报|纸飞机|飞机|蝙蝠|土豆|"
    r"(?<![a-z0-9])(?:wx|vx|qq|tg|potato|whatsapp|line))"
    r"\s*[:：号=＋+\-—_·•]*\s*"
    r"(?=[a-z0-9_-]*\d)[a-z0-9_-]{5,24}(?![a-z0-9_-])",
    re.IGNORECASE,
)

# Layer 11.3: Compact-form contact diversion regex on compact_text().
# Catches symbol/emoji-split ads like "加➕薇✨信：abc_12345" -> "加薇信abc12345".
CONTACT_COMPACT_RE = re.compile(
    r"(?:微信|威信|薇信|微芯|维信|v信|v芯|加v|加微|扣扣|企鹅|电报|纸飞机|飞机|蝙蝠|土豆|"
    r"(?<![a-z0-9])(?:wx|vx|qq|tg|potato|whatsapp|line))"
    r"(?=[a-z0-9]*\d)[a-z0-9]{5,24}",
    re.IGNORECASE,
)

# Layer 11.4: Mainland China mobile phone number regex.
PHONE_NORMALIZED_RE = re.compile(
    r"(?<!\d)1[3-9]\d[\s\-·.]?\d{4}[\s\-·.]?\d{4}(?!\d)"
)
PHONE_DIGITS_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

# Layer 11.5: Crypto wallet addresses (MUST run on raw_text before lowercasing!).
# Base58 TRC20 is case-sensitive.
TRC20_WALLET_RE = re.compile(
    r"(?<![1-9A-HJ-NP-Za-km-z])T[1-9A-HJ-NP-Za-km-z]{33}(?![1-9A-HJ-NP-Za-km-z])"
)
ERC20_WALLET_RE = re.compile(
    r"(?<![a-fA-F0-9])0x[a-fA-F0-9]{40}(?![a-fA-F0-9])"
)

# Layer 12: Profile link check (nickname / username).
PROFILE_LINK_RE = re.compile(
    r"(?:https?\s*:\s*/\s*/|t\s*\.\s*m\s*e\s*/|telegram\s*\.\s*(?:me|dog)\s*/)",
    re.IGNORECASE,
)

# Metadata for displaying & toggling built-in regexes in the UI panel:
# (setting_key, display_name, pattern, description)
BUILTIN_REGEX_DEFS: tuple[tuple[str, str, str, str], ...] = (
    (
        "block_links",
        "外部域名 / 裸链接",
        EXTERNAL_DOMAIN_RE.pattern,
        "与「拦截链接」开关联动",
    ),
    (
        "builtin_contact",
        "微信 / QQ / 引流联系方式",
        CONTACT_NORMALIZED_RE.pattern,
        "账号主体须含至少1位数字（防误杀），同时匹配拆字压缩态",
    ),
    (
        "builtin_phone",
        "手机号及中文数字变体",
        PHONE_NORMALIZED_RE.pattern,
        "同时检测「一三八...」中文数字变体",
    ),
    (
        "builtin_trc20",
        "TRC20 钱包地址",
        TRC20_WALLET_RE.pattern,
        "Base58 区分大小写，匹配原始文本",
    ),
    (
        "builtin_erc20",
        "ERC20 钱包地址",
        ERC20_WALLET_RE.pattern,
        "0x 开头 40 位十六进制地址",
    ),
)

DEFAULT_GLOBAL_REGEXES: tuple[str, ...] = ()

_LEGACY_SEEDED_REGEXES: tuple[str, ...] = (
    CONTACT_NORMALIZED_RE.pattern,
    CONTACT_COMPACT_RE.pattern,
    PHONE_NORMALIZED_RE.pattern,
    PHONE_DIGITS_RE.pattern,
    TRC20_WALLET_RE.pattern,
    ERC20_WALLET_RE.pattern,
)
