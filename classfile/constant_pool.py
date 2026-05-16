"""
classfile/constant_pool.py - 常量池翻译编排

查找常量池中所有可翻译的字符串，协调翻译后端进行批量翻译，
并将翻译结果写回常量池。
"""

from collections import OrderedDict
from typing import Callable

from .models import ConstantPool, Utf8Entry, StringEntry
from ..strings import is_translatable


class ConstantPoolTranslator:
    """
    协调常量池中字符串的查找、翻译和回写。

    核心流程:
    1. find_translatable() - 找出所有 CONSTANT_String 引用的可翻译 Utf8 条目
    2. 调用外部翻译函数
    3. apply_translations()   - 将翻译结果写回 Utf8Entry.data

    重要约束: 不增删常量池条目，只修改 Utf8Entry 的内容。
    """

    def __init__(self, cp: ConstantPool, translate_fn: Callable[[list[str]], list[str]]):
        """
        Args:
            cp: 已解析的常量池
            translate_fn: 翻译函数，接收字符串列表，返回翻译后的列表
        """
        self.cp = cp
        self.translate_fn = translate_fn

    def find_translatable(self, min_length: int = 4) -> dict[int, str]:
        """
        查找所有可翻译的字符串。

        Returns:
            OrderedDict: {pool_index: original_text}
            pool_index 是 JVM 1-based 索引，对应 Utf8Entry 在 entries 中的位置。

        算法:
        1. 遍历所有 CONSTANT_String (tag=8)
        2. 获取其引用的 CONSTANT_Utf8
        3. 解码为 UTF-8 字符串
        4. 调用 is_translatable() 判断
        5. 去重（多个 CONSTANT_String 可能引用同一个 Utf8）
        """
        translatable: dict[int, str] = OrderedDict()

        for i, entry in enumerate(self.cp.entries):
            if not isinstance(entry, StringEntry):
                continue

            utf8_idx = entry.string_index
            if utf8_idx <= 0 or utf8_idx > len(self.cp.entries):
                continue

            utf8_entry = self.cp.entries[utf8_idx - 1]
            if not isinstance(utf8_entry, Utf8Entry):
                continue

            try:
                text = utf8_entry.data.decode('utf-8')
            except UnicodeDecodeError:
                continue

            if is_translatable(text, min_length):
                # utf8_idx 就是 JVM 1-based 的 Utf8 索引
                # 如果多个 StringEntry 引用同一个 Utf8，只需要翻译一次
                if utf8_idx not in translatable:
                    translatable[utf8_idx] = text

        return translatable

    def apply_translations(self, translations: dict[int, str]):
        """
        将翻译结果写回常量池。

        Args:
            translations: {1-based_utf8_index: translated_text}
        """
        for idx, text in translations.items():
            if idx <= 0 or idx > len(self.cp.entries):
                continue

            entry = self.cp.entries[idx - 1]
            if isinstance(entry, Utf8Entry):
                try:
                    new_data = text.encode('utf-8')
                except UnicodeEncodeError as e:
                    print(f"  警告: 编码失败 @cp#{idx}: {e}, 跳过")
                    continue

                # 检查 u2 长度限制（65535 字节）
                if len(new_data) > 65535:
                    print(f"  警告: 翻译后字符串过长 @cp#{idx} ({len(new_data)} bytes), 截断到 65535")
                    # 尽可能截断在合法的 UTF-8 边界
                    truncated = new_data[:65535]
                    # 找到最后一个完整的 UTF-8 字符边界
                    while truncated:
                        try:
                            truncated.decode('utf-8')
                            break
                        except UnicodeDecodeError:
                            truncated = truncated[:-1]
                    new_data = truncated

                entry.data = new_data

    def translate(self, min_length: int = 4,
                  progress_callback: Callable[[int, int], None] | None = None
                  ) -> dict[int, str]:
        """
        执行完整的查找+翻译+回写流程。

        Args:
            min_length: 最短可翻译字符串长度
            progress_callback: 进度回调 (current, total)

        Returns:
            {index: translated_text} 翻译结果字典
        """
        # 查找
        translatable = self.find_translatable(min_length)
        if not translatable:
            return {}

        texts = list(translatable.values())
        indices = list(translatable.keys())

        # 翻译
        translated = self.translate_fn(texts)

        # 构建翻译映射
        translations: dict[int, str] = {}
        for idx, text in zip(indices, translated):
            translations[idx] = text

        # 回写
        self.apply_translations(translations)

        return translations
