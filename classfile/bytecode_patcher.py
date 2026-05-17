"""
bytecode_patcher.py - Class 文件 literal() -> translatable() 修补

解决某些 mod 使用 Component.literal("硬编码文本") 而非 Component.translatable("key")
的问题。修补后 mod 将从生成的 lang 文件读取翻译，而非使用硬编码文本。

策略（零新增常量池条目）:
1. 找到 literal 方法的 CONSTANT_Utf8（如 "method_43470"）
2. 将其内容改为 translatable 方法名（如 "method_43471"）
3. 把原文字符串的 CONSTANT_Utf8 替换为 lang key
4. 字节码指令操作数不变 — ldc/invokestatic 索引保持有效
"""

from .models import (
    ClassFile, Utf8Entry, StringEntry, NameAndTypeEntry,
    InterfaceMethodrefEntry, MethodrefEntry,
)


# 已知的 Text.literal() / Component.literal() 方法名
# 按优先级排列：先匹配到的优先
_LITERAL_METHOD_NAMES = [
    "method_43470",   # Fabric intermediary (1.21.x)
    "literal",        # Yarn / Mojmap deobfuscated
]

# 对应的 translatable() 方法名
_TRANSLATABLE_METHOD_NAMES = [
    "method_43471",   # Fabric intermediary (1.21.x) - translatable(String)
    "translatable",   # Yarn / Mojmap deobfuscated
]

# Text/Component 类名片段（支持不同映射）
_TEXT_CLASS_PATTERNS = [
    "class_2561",     # Fabric intermediary: net/minecraft/text/Text
    "class_5250",     # Fabric intermediary: net/minecraft/text/MutableText
    "net/minecraft/text/Text",
    "net/minecraft/network/chat/Component",
    "net/minecraft/network/chat/MutableComponent",
]


class BytecodePatcher:
    """将 class 文件中的 literal() 调用替换为 translatable()"""

    def __init__(self, cf: ClassFile):
        self.cf = cf

    def find_literal_calls(self) -> dict[int, int]:
        """扫描 bytecode 找到所有 literal() 调用

        遍历所有方法的 Code 属性，找到 ldc + invokestatic 对，
        检查 invokestatic 是否指向 literal 方法。

        Returns:
            {utf8_index: methodref_cp_index}
            utf8_index: CONSTANT_Utf8 的 1-based 索引（字符串内容的位置）
            methodref_cp_index: InterfaceMethodref 的 1-based 索引
        """
        # 先找到所有 literal 方法在常量池中的索引
        literal_mr_indices: set[int] = set()
        for i, entry in enumerate(self.cf.constant_pool.entries):
            if entry is None:
                continue
            if not isinstance(entry, (InterfaceMethodrefEntry, MethodrefEntry)):
                continue
            if self._is_literal_methodref(i + 1):
                literal_mr_indices.add(i + 1)

        if not literal_mr_indices:
            return {}

        # 扫描所有方法的字节码
        result: dict[int, int] = {}
        for method in self.cf.methods:
            for attr in method.attributes:
                if not hasattr(attr, 'code'):
                    continue
                code = attr.code
                pos = 0
                while pos < len(code) - 1:
                    b = code[pos]
                    str_cp_idx = 0
                    advance = 0

                    if b == 0x12:  # ldc
                        str_cp_idx = code[pos + 1]
                        advance = 2
                    elif b == 0x13:  # ldc_w
                        if pos + 2 < len(code):
                            str_cp_idx = (code[pos + 1] << 8) | code[pos + 2]
                        advance = 3

                    if str_cp_idx > 0 and advance > 0:
                        # 检查下一条指令是否为 invokestatic
                        next_pos = pos + advance
                        if next_pos + 2 < len(code) and code[next_pos] == 0xB8:
                            mr_idx = (code[next_pos + 1] << 8) | code[next_pos + 2]
                            if mr_idx in literal_mr_indices:
                                # 找到了！获取 Utf8 索引
                                utf8_idx = self._resolve_string_utf8(str_cp_idx)
                                if utf8_idx is not None:
                                    result[utf8_idx] = mr_idx

                    pos += max(advance, 1)

        return result

    def patch_to_translatable(
        self,
        translations: dict[int, str],
        literal_name: str | None = None,
        translatable_name: str | None = None,
    ) -> int:
        """执行 patching：literal() → translatable() + 字符串替换

        Args:
            translations: {utf8_cp_index: lang_key}
            literal_name: 覆盖自动检测的 literal 方法名
            translatable_name: 覆盖目标 translatable 方法名

        Returns:
            修���的字符串数量
        """
        if not translations:
            return 0

        # 1. 替换 Utf8 内容：原文字符串 → lang key
        for utf8_idx, lang_key in translations.items():
            entry = self.cf.constant_pool.entries[utf8_idx - 1]
            if isinstance(entry, Utf8Entry):
                entry.data = lang_key.encode('utf-8')

        # 2. 找到并修改 literal 方法名 → translatable
        for i, entry in enumerate(self.cf.constant_pool.entries):
            if entry is None:
                continue
            if not isinstance(entry, (InterfaceMethodrefEntry, MethodrefEntry)):
                continue

            # 解析方法名
            name_utf8 = self._get_method_name_utf8(i + 1)
            if name_utf8 is None:
                continue

            current_name = name_utf8.data.decode('utf-8', errors='replace')

            # 检查是否为 literal 方法
            target_literal = literal_name or self._find_literal_name(current_name)
            if target_literal is None or current_name != target_literal:
                continue

            # 检查类名是否为 Text/Component
            if not self._is_text_class(entry):
                continue

            # 确定目标名称
            target_translatable = translatable_name
            if target_translatable is None:
                target_translatable = self._find_translatable_name(current_name)

            if target_translatable is None:
                continue

            # 修改 Utf8 内容
            name_utf8.data = target_translatable.encode('utf-8')

        return len(translations)

    def patch_strings_directly(
        self,
        translations: dict[int, str],
    ) -> int:
        """直接替换 literal() 中的字符串内容（不改变方法名）

        用于服务端模组：将 English 文本直接替换为中文，
        literal() 仍是 literal()，无需客户端 lang 文件。

        Args:
            translations: {utf8_cp_index: chinese_text}

        Returns:
            修改的字符串数量
        """
        if not translations:
            return 0

        for utf8_idx, chinese_text in translations.items():
            entry = self.cf.constant_pool.entries[utf8_idx - 1]
            if isinstance(entry, Utf8Entry):
                entry.data = chinese_text.encode('utf-8')

        return len(translations)

    def _resolve_string_utf8(self, string_cp_index: int) -> int | None:
        """从 CONSTANT_String 索引追溯到 CONSTANT_Utf8 索引"""
        entry = self.cf.constant_pool.entries[string_cp_index - 1]
        if not isinstance(entry, StringEntry):
            return None
        # StringEntry.string_index 指向 Utf8Entry
        utf8_entry = self.cf.constant_pool.entries[entry.string_index - 1]
        if isinstance(utf8_entry, Utf8Entry):
            return entry.string_index
        return None

    def _get_method_name_utf8(self, mr_cp_index: int) -> Utf8Entry | None:
        """从 Methodref 索引追溯得到方法名的 Utf8Entry"""
        entry = self.cf.constant_pool.entries[mr_cp_index - 1]
        if not isinstance(entry, (InterfaceMethodrefEntry, MethodrefEntry)):
            return None
        nat = self.cf.constant_pool.entries[entry.name_and_type_index - 1]
        if not isinstance(nat, NameAndTypeEntry):
            return None
        name_entry = self.cf.constant_pool.entries[nat.name_index - 1]
        if isinstance(name_entry, Utf8Entry):
            return name_entry
        return None

    def _is_literal_methodref(self, mr_cp_index: int) -> bool:
        """检查 Methodref 是否为 Text.literal(String) 调用"""
        name_utf8 = self._get_method_name_utf8(mr_cp_index)
        if name_utf8 is None:
            return False
        name = name_utf8.data.decode('utf-8', errors='replace')

        if not self._is_literal_name(name):
            return False

        # 检查类名
        entry = self.cf.constant_pool.entries[mr_cp_index - 1]
        if not isinstance(entry, (InterfaceMethodrefEntry, MethodrefEntry)):
            return False

        return self._is_text_class(entry)

    def _is_text_class(self, entry: InterfaceMethodrefEntry | MethodrefEntry) -> bool:
        """检查 Methodref 的类是否为 Text/Component"""
        class_entry = self.cf.constant_pool.entries[entry.class_index - 1]
        from .models import ClassEntry
        if not isinstance(class_entry, ClassEntry):
            return False
        class_utf8 = self.cf.constant_pool.entries[class_entry.name_index - 1]
        if not isinstance(class_utf8, Utf8Entry):
            return False
        class_name = class_utf8.data.decode('utf-8', errors='replace')
        return any(p in class_name for p in _TEXT_CLASS_PATTERNS)

    def _is_literal_name(self, name: str) -> bool:
        """检查方法名是否为已知的 literal 方法名"""
        return name in _LITERAL_METHOD_NAMES

    def _find_literal_name(self, name: str) -> str | None:
        """匹配 literal 方法名（支持用户自定义）"""
        if name in _LITERAL_METHOD_NAMES:
            return name
        return None

    def _find_translatable_name(self, literal_name: str) -> str | None:
        """根据 literal 方法名找到对应的 translatable 方法名"""
        # 按索引匹配
        for i, ln in enumerate(_LITERAL_METHOD_NAMES):
            if ln == literal_name and i < len(_TRANSLATABLE_METHOD_NAMES):
                return _TRANSLATABLE_METHOD_NAMES[i]
        return None


def patch_class_literal_calls(
    cf: ClassFile,
    translations: dict[int, str],
    literal_name: str | None = None,
    translatable_name: str | None = None,
) -> int:
    """便捷函数：修补单个 ClassFile 的 literal→translatable 调用

    Args:
        cf: 已解析的 ClassFile
        translations: {utf8_cp_index: lang_key}
        literal_name: 覆盖自动检测的 literal 方法名
        translatable_name: 覆盖目标 translatable 方法名

    Returns:
        修补的字符串数量
    """
    patcher = BytecodePatcher(cf)
    return patcher.patch_to_translatable(
        translations, literal_name, translatable_name
    )
