"""
strings.py - 可翻译字符串检测 & Minecraft 格式化代码保护

判断常量池中的 UTF-8 字符串是否是应该翻译的人类可读文本。
同时提供 §/& 颜色代码的保护/恢复工具。
"""

import re
import unicodedata


# ==================== Minecraft 格式化代码保护 ====================

# MC 颜色/格式代码: §0-9, §a-f, §k-o, §r
# 也兼容 & 作为替代前缀 (如 &a, &b)
_MC_CODE_PATTERN = re.compile(r'[§&][0-9a-fk-or]', re.IGNORECASE)
# Minecraft 运行时占位符: 不可打印控制字符 (U+0000-U+001F, U+0080-U+009F)
# 这些字符通常用作字符串格式化占位符，不能翻译
_NONPRINTABLE_PATTERN = re.compile(r'[\x00-\x1f\x80-\x9f]')


def protect_mc_codes(text: str) -> tuple[str, dict[str, str]]:
    """
    将文本中的 MC 格式代码和占位符替换为安全标记，以便安全地交给翻译 API。

    保护两类特殊字符:
    1. Minecraft §/& 格式代码 (如 §a, §c, §l)
    2. 不可打印控制字符 (U+0081 等，用作运行时占位符)

    Args:
        text: 原始文本

    Returns:
        (cleaned_text, placeholder_map)
    """
    codes: list[str] = []

    def _replace(m: re.Match):
        codes.append(m.group(0))
        return f"__MC_{len(codes) - 1}__"

    # 先保护 §/& 格式码
    cleaned = _MC_CODE_PATTERN.sub(_replace, text)
    # 再保护不可打印控制字符（用作占位符）
    cleaned = _NONPRINTABLE_PATTERN.sub(_replace, cleaned)

    placeholder_map = {}
    for i, code in enumerate(codes):
        placeholder_map[f"__MC_{i}__"] = code

    return cleaned, placeholder_map


def restore_mc_codes(text: str, placeholder_map: dict[str, str]) -> str:
    """
    将翻译后的文本中的占位符恢复为原始 MC 格式代码。

    Args:
        text: 翻译后的文本（含 __MC_N__ 占位符）
        placeholder_map: 从 protect_mc_codes 获取的映射表

    Returns:
        恢复了格式代码的文本
    """
    for placeholder, code in placeholder_map.items():
        text = text.replace(placeholder, code)
    return text


def wrap_mc_safe_translate(translate_fn):
    """
    包装翻译函数，自动保护/恢复 MC 格式代码。

    Args:
        translate_fn: 原始翻译函数 (list[str]) -> list[str]

    Returns:
        包装后的翻译函数 (list[str]) -> list[str]
    """
    def wrapped(texts: list[str]) -> list[str]:
        # 1. 保护格式代码
        protected: list[tuple[str, dict[str, str]]] = []
        clean_texts: list[str] = []
        for t in texts:
            cleaned, pmap = protect_mc_codes(t)
            clean_texts.append(cleaned)
            protected.append((cleaned, pmap))

        # 2. 调用原始翻译
        translated = translate_fn(clean_texts)

        # 3. 恢复格式代码
        result: list[str] = []
        for tt, (_, pmap) in zip(translated, protected):
            result.append(restore_mc_codes(tt, pmap))

        return result

    return wrapped


def _contains_cjk(text: str) -> bool:
    """检测字符串中是否包含 CJK 字符（中文/日文/韩文）"""
    for ch in text:
        cp = ord(ch)
        if (0x4E00 <= cp <= 0x9FFF or      # CJK Unified
            0x3400 <= cp <= 0x4DBF or      # CJK Extension A
            0x20000 <= cp <= 0x2A6DF or    # CJK Extension B
            0xF900 <= cp <= 0xFAFF or      # CJK Compatibility
            0x2F800 <= cp <= 0x2FA1F):     # CJK Compatibility Supplement
            return True
    return False


def _cjk_ratio(text: str) -> float:
    """计算 CJK 字符在字符串中的占比 (0.0 ~ 1.0)"""
    if not text:
        return 0.0
    cjk_count = sum(1 for ch in text if (
        0x4E00 <= ord(ch) <= 0x9FFF or
        0x3400 <= ord(ch) <= 0x4DBF or
        0x20000 <= ord(ch) <= 0x2A6DF or
        0xF900 <= ord(ch) <= 0xFAFF or
        0x2F800 <= ord(ch) <= 0x2FA1F
    ))
    return cjk_count / len(text)


# 常见英文功能词（帮助判断是否为人类语言文本）
_COMMON_ENGLISH_WORDS = {
    'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been',
    'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
    'can', 'could', 'may', 'might', 'shall', 'should', 'must',
    'of', 'in', 'on', 'at', 'to', 'for', 'with', 'by', 'from',
    'and', 'or', 'but', 'not', 'if', 'then', 'else', 'when',
    'you', 'i', 'he', 'she', 'it', 'we', 'they', 'me', 'him',
    'this', 'that', 'these', 'those', 'no', 'yes', 'all',
    'your', 'my', 'his', 'her', 'its', 'our', 'their',
    'up', 'down', 'out', 'off', 'over', 'now', 'here',
}


def is_translatable(text: str, min_length: int = 4) -> bool:
    """
    判断给定文本是否需要翻译为中文。

    Args:
        text: 待判断的 UTF-8 字符串
        min_length: 最小长度阈值，短于此值的字符串不会翻译

    Returns:
        True 如果该字符串应被翻译，False 否则
    """
    if not text:
        return False

    # 1. 长度过短
    if len(text) < min_length:
        return False

    # 2. 已是中文（CJK 占比 >= 50%）
    if _cjk_ratio(text) >= 0.5:
        return False

    # 3. Java 包名/类名风格 (com.example.MyClass)
    if re.match(r'^([a-z_][a-z0-9_]*\.)*[a-z_][a-z0-9_]*$', text, re.IGNORECASE):
        # 含点的包路径风格
        if '.' in text and '/' not in text:
            return False

    # 4. 方法描述符 (如 (Ljava/lang/String;)V)
    if text.startswith('(') and ')' in text:
        return False

    # 5. JVM 字段描述符 (如 [Ljava/lang/String;, I, [[B)
    if re.match(r'^\[*(?:L[a-zA-Z0-9_/$]+;|[BCDFIJSZ])+$', text):
        return False

    # 6. Minecraft 资源位置 (如 minecraft:stone)
    if re.match(r'^[a-z0-9_.-]+:[a-z0-9_./-]+$', text, re.IGNORECASE):
        return False

    # 6b. 纯小写-连字符的标识符/ID 风格（如 red-gilded-chest）
    if re.match(r'^[a-z][a-z0-9]*(?:-[a-z][a-z0-9]*)+$', text):
        return False

    # 6c. key=value 配置数据风格（如 cosmetic_item=black_glasses, color=yellow）
    # 仅匹配无空格的 key=value，排除含空格的人类语言文本
    if re.match(r'^[a-z_][a-z0-9_]*=[a-z0-9_]+$', text):
        return False
    # 6d. key=placeholder toString() 片段（如 "species=1 ", "form=1 "）
    if re.match(r'^[a-z_][a-z0-9_]*=[^\s]+\s*$', text) and ' ' not in text.strip():
        return False

    # 7. 键值对中的键 (key=value, key: value 等配置风格)
    # 只在等号前后无空格时判断为配置键
    if '=' in text and not re.search(r'\s=\s', text):
        parts = text.split('=')
        if len(parts) == 2:
            # 如果只有 part 很短且没有空格，可能是键
            pass  # 不排除，继续检查

    # 8. 纯数字/标点/空白
    if re.match(r'^[\d\s!"#$%&\'()*+,\-./:;<=>?@\[\\\]^_`{|}~]+$', text):
        return False

    # 9. 全大写_下划线（常量为标识符风格）
    if re.match(r'^[A-Z][A-Z0-9_]*$', text) and '_' in text:
        return False

    # 10. Java/Kotlin 标识符风格（单个驼峰/下划线词）
    if re.match(r'^[a-zA-Z_$][a-zA-Z0-9_$]*$', text):
        return False

    # 10b. Kotlin 内部/代码风格字符串
    # "<set-?>", "<get-NAME>", "null cannot be cast to..." 等
    if text.startswith('<') and text.endswith('>'):
        return False
    if 'null cannot be cast to' in text:
        return False
    # 函数调用风格（如 "getString(...)", "create(...)"）
    if re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*\(\.{3}\)$', text):
        return False
    # 十六进制颜色代码
    if re.match(r'^#[0-9A-Fa-f]{6}$', text):
        return False

    # 10c. Data class toString() 格式 (key=value 无空格)
    # 如 "ModulesConfig(level=1)", "CandyConfig(itemId=1)"
    # 但 "cosmetic_item=black_glasses" 这些是配置数据应保留
    # 含有括号的 toString() 通常不是 GUI 文本
    if '(' in text and ')' in text and '=' in text and re.match(r'^[A-Z]\w*\(', text):
        return False

    # 11. 无空格且无常见英文词 → 可能是缩写/编号
    if ' ' not in text:
        words_lower = re.findall(r'[a-zA-Z]+', text.lower())
        if not any(w in _COMMON_ENGLISH_WORDS for w in words_lower):
            # 检查是否包含明显的英文单词（2个字母以上）
            if not any(len(w) >= 3 for w in words_lower):
                return False

    # 12. 含字母 + 空格 → 高度可能为人类可读文本
    if ' ' in text and re.search(r'[a-zA-Z]{2,}', text):
        return True

    # 13. 至少包含一些英文字母且非标识符风格
    if re.search(r'[a-zA-Z]{3,}', text):
        return True

    return False


def detect_chinese(text: str) -> bool:
    """检测文本是否主要包含中文（用于判断是否需要反向翻译）"""
    return _cjk_ratio(text) > 0.3
