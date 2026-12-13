"""Chinese anti-obfuscation text cleaning utilities for DaddyKillerBOT.

Provides three pure functions:
1. normalize_text(text)
2. compact_text(text)
3. normalize_digits_text(text)
"""

from __future__ import annotations

import re
import unicodedata

# Zero-width, directional, and invisible formatting characters commonly used to evade filters.
_INVISIBLE_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    r"\u3164\ufeff\uffa0]"
)

_WHITESPACE_RE = re.compile(r"\s+")

# Keep only CJK Unified Ideographs and ASCII alphanumerics.
_NON_CJK_ALNUM_RE = re.compile(r"[^\u4e00-\u9fffa-z0-9]")

# High-frequency Traditional -> Simplified Chinese characters seen in grey-market/spam ads.
_TRAD_TO_SIMP_PAIRS: dict[str, str] = {
    "廣": "广", "告": "告", "兼": "兼", "職": "职", "微": "微", "信": "信",
    "頻": "频", "道": "道", "資": "资", "源": "源", "賭": "赌", "博": "博",
    "發": "发", "票": "票", "約": "约", "砲": "炮", "二": "二", "維": "维",
    "碼": "码", "聯": "联", "繫": "系", "絡": "络", "諮": "咨", "詢": "询",
    "進": "进", "群": "群", "免": "免", "費": "费", "領": "领", "取": "取",
    "開": "开", "車": "车", "網": "网", "賺": "赚", "項": "项", "目": "目",
    "團": "团", "隊": "队", "專": "专", "業": "业", "誠": "诚", "實": "实",
    "銀": "银", "買": "买", "賣": "卖", "賬": "账", "帳": "账", "號": "号",
    "視": "视", "頻": "频", "圖": "图", "復": "复", "點": "点", "擊": "击",
    "鏈": "链", "連": "连", "接": "接", "網": "网", "址": "址", "載": "载",
    "註": "注", "冊": "册", "戶": "户", "充": "充", "現": "现", "傭": "佣",
    "時": "时", "長": "长", "穩": "稳", "無": "无", "門": "门", "檻": "槛",
    "輕": "轻", "鬆": "松", "財": "财", "紅": "红", "禮": "礼", "優": "优",
    "購": "购", "廠": "厂", "銷": "销", "貨": "货", "藥": "药", "煙": "烟",
    "幣": "币", "槍": "枪", "駭": "骇", "檔": "档", "記": "记", "錄": "录",
    "數": "数", "據": "据", "錢": "钱", "兌": "兑", "換": "换", "匯": "汇",
    "辦": "办", "證": "证", "圍": "围", "貸": "贷", "單": "单", "刷": "刷",
    "推": "推", "廣": "广", "電": "电", "報": "报", "飛": "飞", "機": "机",
    "紙": "纸", "鶴": "鹤", "國": "国", "內": "内", "樂": "乐", "娛": "娱",
    "場": "场", "遊": "游", "戲": "戏", "彩": "彩", "體": "体", "育": "育",
    "競": "竞", "廳": "厅", "館": "馆", "會": "会", "員": "员", "貴": "贵",
    "賓": "宾", "總": "总", "經": "经", "理": "理", "線": "线", "上": "上",
    "學": "学", "歷": "历", "駕": "驾", "照": "照", "護": "护", "稅": "税",
    "務": "务", "關": "关", "條": "条", "萬": "万", "億": "亿", "塊": "块",
    "來": "来", "歡": "欢", "迎": "迎", "熱": "热", "門": "门", "獨": "独",
    "機": "机", "會": "会", "給": "给", "讓": "让", "這": "这", "裏": "里",
    "裡": "里", "邊": "边", "過": "过", "還": "还", "對": "对", "說": "说",
    "話": "话", "請": "请", "謝": "谢", "與": "与", "為": "为", "從": "从",
    "後": "后", "樣": "样", "東": "东", "區": "区", "華": "华", "龍": "龙",
    "鳳": "凤", "樓": "楼", "點": "点", "擊": "击", "導": "导", "航": "航",
    "鎖": "锁", "定": "定", "盤": "盘", "口": "口", "莊": "庄", "賠": "赔",
    "殺": "杀", "豬": "猪", "盤": "盘", "釣": "钓", "魚": "鱼", "木": "木",
    "馬": "马", "軟": "软", "件": "件", "腳": "脚", "本": "本", "掛": "挂",
    "輔": "辅", "助": "助", "破": "破", "解": "解", "版": "版", "傳": "传",
    "媒": "媒", "倫": "伦", "亂": "乱", "偷": "偷", "拍": "拍", "絲": "丝",
    "襪": "袜", "誘": "诱", "惑": "惑", "劇": "剧", "情": "情", "極": "极",
    "品": "品", "蘿": "萝", "莉": "莉", "御": "御", "姐": "姐", "少": "少",
    "婦": "妇", "學": "学", "妹": "妹", "空": "空", "姐": "姐", "模": "模",
    "特": "特", "私": "私", "拍": "拍", "寫": "写", "真": "真", "套": "套",
    "圖": "图", "動": "动", "漫": "漫", "裏": "里", "番": "番", "無": "无",
    "刪": "删", "減": "减", "完": "完", "整": "整", "高": "高", "清": "清",
}
_TRAD_TO_SIMP_TABLE = str.maketrans(_TRAD_TO_SIMP_PAIRS)

# Cyrillic/Greek homoglyphs -> ASCII Latin + circled digits -> ASCII digits.
_HOMOGLYPH_AND_CIRCLED: dict[str, str] = {
    # Cyrillic lowercase (after lower())
    "а": "a", "в": "b", "с": "c", "ԁ": "d", "е": "e", "ё": "e",
    "һ": "h", "н": "h", "і": "i", "ї": "i", "ј": "j", "к": "k",
    "м": "m", "о": "o", "р": "p", "ԛ": "q", "ѕ": "s", "т": "t",
    "у": "y", "х": "x", "ԝ": "w", "ѵ": "v", "п": "n", "г": "r",
    # Greek lowercase
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v",
    "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x",
    # Circled digits (NFKC converts some, but ①-⑨ in Unicode NFKC become 1-9;
    # keep explicit mapping for safety across variants like negative circled ❶-❾, ⓪, etc.)
    "⓪": "0", "①": "1", "②": "2", "③": "3", "④": "4",
    "⑤": "5", "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9",
    "⓿": "0", "❶": "1", "❷": "2", "❸": "3", "❹": "4",
    "❺": "5", "❻": "6", "❼": "7", "❽": "8", "❾": "9",
    "➀": "1", "➁": "2", "➂": "3", "➃": "4", "➄": "5",
    "➅": "6", "➆": "7", "➇": "8", "➈": "9",
    "➊": "1", "➋": "2", "➌": "3", "➍": "4", "➎": "5",
    "➏": "6", "➐": "7", "➑": "8", "➒": "9",
}
_HOMOGLYPH_TABLE = str.maketrans(_HOMOGLYPH_AND_CIRCLED)

# Chinese numerals (standard, financial uppercase, and spoken "幺" for 1) -> ASCII digits.
_CHINESE_DIGITS_TABLE = str.maketrans(
    {
        "零": "0", "〇": "0", "洞": "0",
        "一": "1", "壹": "1", "幺": "1",
        "二": "2", "贰": "2", "貳": "2", "两": "2", "兩": "2",
        "三": "3", "叁": "3", "參": "3",
        "四": "4", "肆": "4",
        "五": "5", "伍": "5",
        "六": "6", "陆": "6", "陸": "6",
        "七": "7", "柒": "7",
        "八": "8", "捌": "8",
        "九": "9", "玖": "9",
    }
)


def normalize_text(text: str) -> str:
    """Normalize text for rule matching:
    1. NFKC normalization (fullwidth -> halfwidth, compatibility decomposition)
    2. Remove zero-width & invisible control characters
    3. Convert high-frequency grey-market Traditional Chinese to Simplified
    4. Lowercase and collapse redundant whitespace
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    s = _INVISIBLE_RE.sub("", s)
    s = s.translate(_TRAD_TO_SIMP_TABLE)
    s = s.lower()
    s = _WHITESPACE_RE.sub(" ", s).strip()
    return s


def compact_text(text: str) -> str:
    """Aggressively compact text to defeat symbol/emoji/space insertion:
    - Applies normalize_text
    - Replaces Cyrillic/Greek homoglyphs & circled digits
    - Strips all characters except CJK ideographs and ASCII alphanumerics
    """
    if not text:
        return ""
    s = normalize_text(text)
    s = s.translate(_HOMOGLYPH_TABLE)
    s = _NON_CJK_ALNUM_RE.sub("", s)
    return s


def normalize_digits_text(text: str) -> str:
    """Convert Chinese numerals (一二三四五六七八九零/壹贰.../幺) to ASCII digits
    on top of compact_text, for detecting obfuscated phone numbers.
    """
    if not text:
        return ""
    s = compact_text(text)
    s = s.translate(_CHINESE_DIGITS_TABLE)
    return s
