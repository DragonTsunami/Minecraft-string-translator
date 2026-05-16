"""
jar_handler.py - JAR 文件处理

处理 .jar 文件的解包、翻译、重新打包。
JAR 本质上是 ZIP 格式，使用 zipfile 模块处理。
"""

import zipfile
import os
from pathlib import Path
from typing import Callable

# 需要移除的签名文件（翻译后签名失效）
_SIGNATURE_SUFFIXES = {'.SF', '.DSA', '.RSA', '.EC'}
_SIGNATURE_PREFIXES = {'SIG-', 'META-INF/services/'}


class JarHandler:
    """
    处理 JAR 文件的翻译流程:

    1. 读取输入 JAR
    2. 对每个 .class 文件调用 translate_fn 翻译
    3. 其他文件原样复制（签名文件除外）
    4. 输出到新 JAR
    """

    def __init__(self, input_path: Path, output_path: Path):
        self.input_path = Path(input_path)
        self.output_path = Path(output_path)

        if not self.input_path.exists():
            raise FileNotFoundError(f"Input JAR not found: {self.input_path}")

    def process(self,
                translate_fn: Callable[[bytes], bytes],
                file_filter: Callable[[str], bool] | None = None,
                report_callback: Callable[[str, int, int], None] | None = None):
        """
        处理 JAR 中的所有条目。

        Args:
            translate_fn: 翻译函数，接收 .class 文件字节，返回翻译后的字节
            file_filter: 可选，返回 True 表示处理该 .class 文件
            report_callback: 可选，进度回调 (entry_name, current, total)
        """
        with zipfile.ZipFile(self.input_path, 'r') as zin:
            entries = zin.infolist()

            # 统计 .class 文件数
            class_entries = [e for e in entries
                             if not e.is_dir() and e.filename.endswith('.class')]
            total = len(class_entries)
            processed = 0
            skipped_signatures = 0

            # 先全部读入内存，避免同时读写两个 ZipFile 导致数据丢失
            payload: list[tuple[zipfile.ZipInfo, bytes | None]] = []
            for entry in entries:
                if entry.is_dir():
                    payload.append((entry, None))
                elif self._is_signature_file(entry.filename):
                    skipped_signatures += 1
                    # 签名文件不加入 payload（跳过）
                elif entry.filename.endswith('.class') and (file_filter is None or file_filter(entry.filename)):
                    raw = zin.read(entry.filename)
                    try:
                        data = translate_fn(raw)
                    except Exception as e:
                        print(f"  警告: 翻译失败 {entry.filename}: {e}")
                        data = raw
                    processed += 1
                    if report_callback:
                        report_callback(entry.filename, processed, total)
                    payload.append((entry, data))
                else:
                    payload.append((entry, zin.read(entry.filename)))

        # 写输出 JAR（此时输入已关闭）
        with zipfile.ZipFile(self.output_path, 'w',
                             compression=zipfile.ZIP_DEFLATED) as zout:
            for entry, data in payload:
                if data is None:
                    zout.writestr(entry, b'')  # 目录
                else:
                    zout.writestr(entry, data)

        if skipped_signatures > 0:
            print(f"  [WARN] 已移除 {skipped_signatures} 个签名文件 "
                  f"（翻译后签名失效，Minecraft 仍可正常加载）")

    def _is_signature_file(self, filename: str) -> bool:
        """检查是否为需要移除的签名文件"""
        # META-INF/ 下的签名文件
        if filename.startswith('META-INF/'):
            basename = os.path.basename(filename)
            _, ext = os.path.splitext(basename)
            if ext.upper() in _SIGNATURE_SUFFIXES:
                return True
            # MANIFEST.MF 保留（不含签名的 manifest 仍有用）
            if basename in ('INDEX.LIST',):
                return True

        return False


def extract_strings_from_jar(jar_path: Path, min_length: int | None = None) -> dict[str, list[str]]:
    """
    从 JAR 文件中提取所有 .class 的可翻译字符串。
    用于预览和统计，不做任何修改。

    Args:
        jar_path: JAR 文件路径
        min_length: 最小字符串长度过滤，None 则不限制

    Returns:
        {class_filename: [translatable_strings]}
    """
    from .classfile.parser import ClassFileParser
    from .classfile.constant_pool import ConstantPoolTranslator

    parser = ClassFileParser()
    result: dict[str, list[str]] = {}

    with zipfile.ZipFile(jar_path, 'r') as zf:
        for entry in zf.infolist():
            if entry.is_dir() or not entry.filename.endswith('.class'):
                continue

            try:
                data = zf.read(entry.filename)
                cf = parser.parse(data)
                # 只用 find_translatable，不需要翻译
                cpt = ConstantPoolTranslator(cf.constant_pool, lambda x: x)
                if min_length is not None:
                    translatable = cpt.find_translatable(min_length=min_length)
                else:
                    translatable = cpt.find_translatable()
                if translatable:
                    result[entry.filename] = list(translatable.values())
            except Exception:
                continue

    return result


def read_file_from_jar(jar_path: Path, internal_path: str) -> bytes | None:
    """从 JAR 中读取指定文件的原始字节，未找到返回 None"""
    with zipfile.ZipFile(jar_path, 'r') as zf:
        try:
            return zf.read(internal_path)
        except KeyError:
            return None


def extract_strings_with_indices_from_jar(
    jar_path: Path, min_length: int = 4
) -> dict[str, dict[int, str]]:
    """从 JAR 中提取可翻译字符串，保留其 CONSTANT_Utf8 索引。

    用于 class patching：需要知道每个字符串在常量池中的确切位置。

    Args:
        jar_path: JAR 文件路径
        min_length: 最小字符串长度过滤

    Returns:
        {class_filename: {utf8_cp_index: english_text}}
    """
    from .classfile.parser import ClassFileParser
    from .classfile.constant_pool import ConstantPoolTranslator

    parser = ClassFileParser()
    result: dict[str, dict[int, str]] = {}

    with zipfile.ZipFile(jar_path, 'r') as zf:
        for entry in zf.infolist():
            if entry.is_dir() or not entry.filename.endswith('.class'):
                continue
            try:
                data = zf.read(entry.filename)
                cf = parser.parse(data)
                cpt = ConstantPoolTranslator(cf.constant_pool, lambda x: x)
                translatable = cpt.find_translatable(min_length=min_length)
                if translatable:
                    result[entry.filename] = translatable
            except Exception:
                continue

    return result
