"""
lang_generator.py - 语言文件生成的核心逻辑

处理两种模式：
- Case A: 从已有的 en_us.json 翻译值，生成目标语言文件
- Case B: 从 .class 常量池提取字符串，自动生成键 + 翻译
- Case B + patch: 同时修补 class 文件（literal→translatable），生成可用的 patched JAR

支持 JSON 和 YAML 两种输出格式。
"""
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .jar_handler import extract_strings_from_jar, extract_strings_with_indices_from_jar
from .mod_detector import ModInfo, load_en_us_from_jar


@dataclass
class LangResult:
    mode: str  # "from_en_us" | "from_classfiles" | "from_classfiles_patched"
    input_count: int
    output_dir: Path
    output_file: Path
    patched_jar: Path | None = None


def generate_lang_files(
    jar_path: Path,
    output_base: Path,
    mod_info: ModInfo,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str = "json",
    min_length: int = 4,
    patch_jar_path: Path | None = None,
    literal_name: str | None = None,
    translatable_name: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    direct: bool = False,
) -> LangResult:
    """生成语言文件的主编排函数

    Args:
        jar_path: 输入 JAR 路径
        output_base: 输出根目录
        mod_info: Mod 信息
        translate_fn: 翻译函数 (list[str] -> list[str])
        file_format: 输出格式 "json" | "yml"
        min_length: 最短可翻译字符串
        patch_jar_path: 如果指定，输出一个 patched JAR
        literal_name: 自动检测的 literal 方法名覆盖
        translatable_name: 自动检测的 translatable 方法名覆盖
        direct: True=直接替换中文到 literal()（服务端模组），False=转换 translatable+lang key
    """
    output_dir = output_base / mod_info.mod_id
    output_dir.mkdir(parents=True, exist_ok=True)

    # 混合模式: --patch-jar + 有 en_us.json → 合并两种来源
    if patch_jar_path and mod_info.has_en_us and mod_info.en_us_path:
        count, output_file, patched_jar = _generate_hybrid_with_patch(
            jar_path, mod_info.en_us_path,
            output_dir, patch_jar_path,
            translate_fn, file_format, min_length,
            literal_name, translatable_name,
            progress_callback, direct
        )
        return LangResult(
            mode="hybrid_patched",
            input_count=count,
            output_dir=output_dir,
            output_file=output_file,
            patched_jar=patched_jar,
        )

    if mod_info.has_en_us and mod_info.en_us_path and not patch_jar_path:
        # Case A: 翻译已有 en_us.json（不修补）
        count, output_file = _generate_from_en_us(
            jar_path, mod_info.en_us_path,
            output_dir, translate_fn, file_format, progress_callback
        )
        return LangResult(
            mode="from_en_us", input_count=count,
            output_dir=output_dir, output_file=output_file,
        )

    # Case B: 从 class 文件提取
    if patch_jar_path:
        count, output_file, patched_jar = _generate_from_classfiles_with_patch(
            jar_path, output_dir, patch_jar_path,
            translate_fn, file_format, min_length,
            literal_name, translatable_name,
            progress_callback, direct
        )
        return LangResult(
            mode="from_classfiles_patched",
            input_count=count,
            output_dir=output_dir,
            output_file=output_file,
            patched_jar=patched_jar,
        )
    else:
        count, output_file = _generate_from_classfiles(
            jar_path, output_dir, translate_fn,
            file_format, min_length, progress_callback
        )
        return LangResult(
            mode="from_classfiles",
            input_count=count,
            output_dir=output_dir,
            output_file=output_file,
        )


# ==================== Case A: 翻译已有 en_us.json ====================

def _generate_from_en_us(
    jar_path: Path,
    en_us_path: str,
    output_dir: Path,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[int, Path]:
    """读取 en_us.json，翻译值，输出目标语言文件"""
    en_us = load_en_us_from_jar(jar_path, en_us_path)
    if not en_us:
        return 0, output_dir / f"lang.{file_format}"

    keys = list(en_us.keys())
    values = [en_us[k] for k in keys]
    translated = translate_fn(values)

    result = {}
    for key, orig, trans in zip(keys, values, translated):
        result[key] = trans

    output_file = _write_lang_file(output_dir, file_format, result)
    return len(result), output_file


# ==================== Case B: 从 class 文件提取 ====================

def _generate_from_classfiles(
    jar_path: Path,
    output_dir: Path,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str,
    min_length: int = 4,
    progress_callback: Callable[[int, int], None] | None = None,
) -> tuple[int, Path]:
    """从 .class 常量池提取字符串，生成键并翻译"""
    # 提取所有 class 中的字符串
    from .strings import is_translatable

    extracted = extract_strings_from_jar(jar_path, min_length=min_length)
    if not extracted:
        return 0, output_dir / f"lang.{file_format}"

    # 生成键: {key: english_text}
    keys_map = _generate_keys(extracted)

    # 去重翻译
    translations = _translate_with_dedup(keys_map, translate_fn, progress_callback)

    output_file = _write_lang_file(output_dir, file_format, translations)
    return len(translations), output_file


# ==================== Case B + Patch: 从 class 提取 + 修补 JAR ====================

def _generate_from_classfiles_with_patch(
    jar_path: Path,
    output_dir: Path,
    patch_jar_path: Path,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str,
    min_length: int = 4,
    literal_name: str | None = None,
    translatable_name: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    direct: bool = False,
) -> tuple[int, Path, Path]:
    """提取字符串 → 生成键 → 翻译 → 修补 class → 输出 patched JAR + lang 文件

    direct=True: 直接将中文文本写入 literal()（服务端模组，无需客户端 lang 文件）
    direct=False: 转换 literal→translatable+lang key（客户端模组，需要 lang 文件）
    """
    from .strings import is_translatable
    from .classfile.parser import ClassFileParser
    from .classfile.writer import ClassFileWriter
    from .classfile.bytecode_patcher import BytecodePatcher

    # 1. 提取字符串（带 Utf8 索引）
    extracted = extract_strings_with_indices_from_jar(jar_path, min_length=min_length)
    if not extracted:
        return 0, output_dir / f"lang.{file_format}", patch_jar_path

    # 2. 构建完整映射: class_filename -> {utf8_index: english_text}
    # 同时构建 keys_map: {lang_key: english_text}
    keys_map: dict[str, str] = {}
    # 每个 class 的 utf8_index -> english_text
    class_indices: dict[str, dict[int, str]] = extracted

    # 生成键（传入 indices 格式）
    keys_map = _generate_keys_from_indices(extracted)
    if not keys_map:
        return 0, output_dir / f"lang.{file_format}", patch_jar_path

    # 3. 翻译
    translations = _translate_with_dedup(keys_map, translate_fn, progress_callback)

    # 4. 写 lang 文件
    output_file = _write_lang_file(output_dir, file_format, translations)

    # 5. 构建每个 class 的 {utf8_index: lang_key} 映射（用于 patching）
    # 反向映射：english_text -> lang_key
    text_to_key: dict[str, str] = {}
    for key, text in keys_map.items():
        text_to_key[text] = key

    # 6. 解析 → 修补 → 写入 patched JAR
    parser = ClassFileParser()
    writer = ClassFileWriter()
    total_patched = 0
    patched_count = 0

    # 先读取所有条目到内存
    with zipfile.ZipFile(jar_path, 'r') as zin:
        payload: list[tuple[str, bytes | None]] = []
        for entry in zin.infolist():
            if entry.is_dir():
                payload.append((entry.filename, None))
            elif entry.filename.endswith('.class') and entry.filename in class_indices:
                raw = zin.read(entry.filename)
                try:
                    cf = parser.parse(raw)
                    patcher = BytecodePatcher(cf)

                    if direct:
                        # 直接翻译模式：翻译 ALL 可翻译字符串（不限于 literal()）
                        class_direct: dict[int, str] = {}
                        for utf8_idx, eng_text in class_indices[entry.filename].items():
                            if eng_text in text_to_key:
                                chinese = translations.get(text_to_key[eng_text])
                                if chinese:
                                    class_direct[utf8_idx] = chinese
                        if class_direct:
                            n = patcher.patch_strings_directly(class_direct)
                            total_patched += n
                            patched_count += 1
                    else:
                        # translatable 模式：只修补 literal() 调用中的字符串
                        literal_calls = patcher.find_literal_calls()
                        class_translations: dict[int, str] = {}
                        for utf8_idx, eng_text in class_indices[entry.filename].items():
                            if utf8_idx in literal_calls and eng_text in text_to_key:
                                class_translations[utf8_idx] = text_to_key[eng_text]
                        if class_translations:
                            n = patcher.patch_to_translatable(
                                class_translations, literal_name, translatable_name
                            )
                            total_patched += n
                            patched_count += 1

                    data = writer.write(cf)
                except Exception as e:
                    print(f"  警告: 修补失败 {entry.filename}: {e}")
                    data = raw
                payload.append((entry.filename, data))
            else:
                payload.append((entry.filename, zin.read(entry.filename)))

    # 将 lang 文件打入 patched JAR（translatable 模式需要，direct 模式不需要）
    if not direct:
        payload.append((f"assets/{output_dir.name}/lang/en_us.json",
                        json.dumps(keys_map, ensure_ascii=False, indent=2).encode('utf-8')))
        payload.append((f"assets/{output_dir.name}/lang/zh_cn.json",
                        json.dumps(translations, ensure_ascii=False, indent=2).encode('utf-8')))

    # 写 patched JAR（移除无效签名文件）
    _SIG_EXTS = {'SF', 'DSA', 'RSA', 'EC'}
    patch_jar_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(patch_jar_path, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
        for filename, data in payload:
            if data is None:
                continue
            if filename.startswith('META-INF/'):
                ext = filename.rsplit('.', 1)[-1].upper()
                if ext in _SIG_EXTS:
                    continue
            zout.writestr(filename, data)

    print(f"  [PATCH] 修补了 {total_patched} 处 literal() 调用 ({patched_count} 个 class)")

    return len(translations), output_file, patch_jar_path


# ==================== 混合模式: en_us.json + class 提取 + Patch ====================

def _generate_hybrid_with_patch(
    jar_path: Path,
    en_us_path: str,
    output_dir: Path,
    patch_jar_path: Path,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str,
    min_length: int = 4,
    literal_name: str | None = None,
    translatable_name: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    direct: bool = False,
) -> tuple[int, Path, Path]:
    """混合模式：翻译已有 en_us.json + 提取 class 硬编码字符串 + 修补 JAR

    direct=True: class 文件直接替换中文，en_us.json 保持原样
    direct=False: 转换 literal→translatable+lang key，嵌入 lang 文件到 JAR
    """
    from .classfile.parser import ClassFileParser
    from .classfile.writer import ClassFileWriter
    from .classfile.bytecode_patcher import BytecodePatcher

    # 1. 读取 en_us.json
    en_us = load_en_us_from_jar(jar_path, en_us_path)
    en_us_keys = list(en_us.keys())
    en_us_values = [en_us[k] for k in en_us_keys]

    # 2. 构建 en_us 反向映射: english_text -> lang_key（用于 class 字符串去重）
    en_us_text_to_key: dict[str, str] = {}
    for key, value in en_us.items():
        en_us_text_to_key[value] = key

    # 3. 提取 class 硬编码字符串（带 Utf8 索引）
    extracted = extract_strings_with_indices_from_jar(jar_path, min_length=min_length)

    # 4. 为 class 字符串生成键，避免与 en_us 键冲突
    class_keys_map = _generate_keys_from_indices(extracted) if extracted else {}

    # 为每个 class 字符串分配最终 lang key
    text_to_lang_key: dict[str, str] = {}  # english_text -> final_lang_key
    new_class_texts: list[str] = []  # 不在 en_us.json 中的 class 文本
    new_class_keys: list[str] = []   # 对应的 lang key

    used_keys: set[str] = set(en_us.keys())

    for auto_key, english_text in class_keys_map.items():
        if english_text in text_to_lang_key:
            continue  # 已分配过
        if english_text in en_us_text_to_key:
            text_to_lang_key[english_text] = en_us_text_to_key[english_text]
        else:
            # 确保 key 不冲突
            final_key = auto_key
            counter = 1
            while final_key in used_keys:
                final_key = f"{auto_key}_{counter}"
                counter += 1
            used_keys.add(final_key)
            text_to_lang_key[english_text] = final_key
            new_class_texts.append(english_text)
            new_class_keys.append(final_key)

    # 5. 批量翻译
    all_source = en_us_values + new_class_texts
    all_translated = translate_fn(all_source) if all_source else []

    translated_en = all_translated[:len(en_us_values)]
    translated_class = all_translated[len(en_us_values):]

    # 6. 构建最终 lang 文件
    result: dict[str, str] = {}
    for key, trans in zip(en_us_keys, translated_en):
        result[key] = trans
    for key, trans in zip(new_class_keys, translated_class):
        result[key] = trans

    # 7. 写 lang 文件
    output_file = _write_lang_file(output_dir, file_format, result)

    # 8. 修补 class 文件
    parser = ClassFileParser()
    writer = ClassFileWriter()
    total_patched = 0
    patched_count = 0

    with zipfile.ZipFile(jar_path, 'r') as zin:
        payload: list[tuple[str, bytes | None]] = []
        for entry in zin.infolist():
            if entry.is_dir():
                payload.append((entry, None))
            elif entry.filename == en_us_path:
                if not direct:
                    continue  # translatable 模式：跳过原 en_us.json，稍后写入更新版
                payload.append((entry.filename, zin.read(entry.filename)))
            elif entry.filename.endswith('.class') and entry.filename in extracted:
                raw = zin.read(entry.filename)
                try:
                    cf = parser.parse(raw)
                    bytecode_patcher = BytecodePatcher(cf)

                    if direct:
                        # 直接翻译模式：翻译 ALL 可翻译字符串（不限于 literal()）
                        class_direct: dict[int, str] = {}
                        for utf8_idx, eng_text in extracted[entry.filename].items():
                            if eng_text in text_to_lang_key:
                                chinese = result.get(text_to_lang_key[eng_text])
                                if chinese:
                                    class_direct[utf8_idx] = chinese
                        if class_direct:
                            n = bytecode_patcher.patch_strings_directly(class_direct)
                            total_patched += n
                            patched_count += 1
                    else:
                        # translatable 模式：只修补 literal() 调用中的字符串
                        literal_calls = bytecode_patcher.find_literal_calls()
                        class_translations: dict[int, str] = {}
                        for utf8_idx, eng_text in extracted[entry.filename].items():
                            if utf8_idx in literal_calls and eng_text in text_to_lang_key:
                                class_translations[utf8_idx] = text_to_lang_key[eng_text]
                        if class_translations:
                            n = bytecode_patcher.patch_to_translatable(
                                class_translations, literal_name, translatable_name
                            )
                            total_patched += n
                            patched_count += 1

                    data = writer.write(cf)
                except Exception as e:
                    print(f"  警告: 修补失败 {entry.filename}: {e}")
                    data = raw
                payload.append((entry.filename, data))
            else:
                payload.append((entry.filename, zin.read(entry.filename)))

    # 将 lang 文件打入 patched JAR（translatable 模式需要，direct 模式不需要）
    if not direct:
        en_us_updated = dict(en_us)
        for key, eng_text in zip(new_class_keys, new_class_texts):
            if key not in en_us_updated:
                en_us_updated[key] = eng_text
        payload.append((f"assets/{output_dir.name}/lang/en_us.json",
                        json.dumps(en_us_updated, ensure_ascii=False, indent=2).encode('utf-8')))
        payload.append((f"assets/{output_dir.name}/lang/zh_cn.json",
                        json.dumps(result, ensure_ascii=False, indent=2).encode('utf-8')))

    # 写 patched JAR（移除无效签名文件）
    _SIG_EXTS = {'SF', 'DSA', 'RSA', 'EC'}
    patch_jar_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(patch_jar_path, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
        for filename, data in payload:
            if data is None:
                continue
            if filename.startswith('META-INF/'):
                ext = filename.rsplit('.', 1)[-1].upper()
                if ext in _SIG_EXTS:
                    continue
            zout.writestr(filename, data)

    print(f"  [HYBRID] en_us 键: {len(en_us_keys)}, "
          f"class 字符串: {len(new_class_texts)}, "
          f"复用已有键: {sum(1 for t in class_keys_map.values() if t in en_us_text_to_key)}")
    print(f"  [PATCH] 修补了 {total_patched} 处 literal() 调用 ({patched_count} 个 class)")

    return len(result), output_file, patch_jar_path


def _generate_keys_from_indices(
    extracted: dict[str, dict[int, str]]
) -> dict[str, str]:
    """从带 Utf8 索引的提取结果生成翻译键

    输入: {"com/example/gui/MainScreen.class": {utf8_idx: "text", ...}}
    输出: {"MainScreen.0": "text", ...}
    """
    result: dict[str, str] = {}

    class_names: list[str] = []
    for filename in extracted:
        name = filename.replace("/", ".").replace("$", "_")
        if name.endswith(".class"):
            name = name[:-6]
        class_names.append(name)

    short_names = [n.split(".")[-1] for n in class_names]
    name_counts: dict[str, int] = {}
    for sn in short_names:
        name_counts[sn] = name_counts.get(sn, 0) + 1

    for filename, indices in extracted.items():
        name = filename.replace("/", ".").replace("$", "_")
        if name.endswith(".class"):
            name = name[:-6]

        short_name = name.split(".")[-1]
        if name_counts.get(short_name, 0) > 1:
            parts = name.split(".")
            if len(parts) >= 2:
                short_name = f"{parts[-2]}_{parts[-1]}"

        # 按 utf8_idx 排序以保证键的确定性
        sorted_items = sorted(indices.items(), key=lambda x: x[0])
        for i, (utf8_idx, text) in enumerate(sorted_items):
            key = f"{short_name}.{i}"
            result[key] = text

    return result


def _generate_keys(extracted: dict[str, list[str]]) -> dict[str, str]:
    """为提取的字符串生成翻译键

    键格式: <SimplifiedClassName>.<index>
    内部类 $ 替换为 _
    重复的类名添加路径段落以区分
    """
    result: dict[str, str] = {}

    # 收集所有类名
    class_names: list[str] = []
    for filename in extracted:
        # com/f0cus/pokebuilder/gui/BuilderMenu.class → BuilderMenu
        name = filename.replace("/", ".").replace("$", "_")
        if name.endswith(".class"):
            name = name[:-6]
        class_names.append(name)

    # 检查是否有重名类
    short_names = [n.split(".")[-1] for n in class_names]
    name_counts: dict[str, int] = {}
    for sn in short_names:
        name_counts[sn] = name_counts.get(sn, 0) + 1

    # 为每个类的字符串生成键
    for filename, strings in extracted.items():
        name = filename.replace("/", ".").replace("$", "_")
        if name.endswith(".class"):
            name = name[:-6]

        short_name = name.split(".")[-1]
        if name_counts.get(short_name, 0) > 1:
            # 重名类，添加父级包名区分
            parts = name.split(".")
            if len(parts) >= 2:
                short_name = f"{parts[-2]}_{parts[-1]}"

        for i, text in enumerate(strings):
            key = f"{short_name}.{i}"
            result[key] = text

    return result


def _translate_with_dedup(
    keys_map: dict[str, str],
    translate_fn: Callable[[list[str]], list[str]],
    progress_callback: Callable[[int, int], None] | None = None,
) -> dict[str, str]:
    """去重后批量翻译，映射回所有 key"""
    # 构建 unique_text -> list_of_keys
    text_to_keys: dict[str, list[str]] = {}
    for key, text in keys_map.items():
        if text not in text_to_keys:
            text_to_keys[text] = []
        text_to_keys[text].append(key)

    # 翻译唯一文本
    unique_texts = list(text_to_keys.keys())
    translated = translate_fn(unique_texts)

    # 映射回所有 key
    result: dict[str, str] = {}
    for text, trans in zip(unique_texts, translated):
        for key in text_to_keys[text]:
            result[key] = trans

    return result


# ==================== 序列化输出 ====================

def _write_lang_file(
    output_dir: Path,
    file_format: str,
    translations: dict[str, str],
) -> Path:
    """根据格式写入语言文件"""
    if file_format in ("yml", "yaml"):
        output_file = output_dir / "lang.yml"
        _write_yaml(output_file, translations)
    else:
        output_file = output_dir / "lang.json"
        _write_json(output_file, translations)
    return output_file


def _write_json(output_file: Path, translations: dict[str, str]) -> None:
    """写入 JSON 格式语言文件"""
    # 按 key 排序以保持可读性
    sorted_data = dict(sorted(translations.items(), key=lambda x: _sort_key(x[0])))
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(sorted_data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _write_yaml(output_file: Path, translations: dict[str, str]) -> None:
    """写入 YAML 格式语言文件（无外部依赖）

    格式:
      key: "value"
      key2: "value with § codes"
    """
    lines = [
        f"# 语言文件 - 自动生成",
        f"# 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"# 条目数: {len(translations)}",
        "",
    ]

    sorted_data = sorted(translations.items(), key=lambda x: _sort_key(x[0]))

    for key, value in sorted_data:
        yaml_value = _yaml_quote(value)
        lines.append(f"{key}: {yaml_value}")

    with open(output_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _yaml_quote(value: str) -> str:
    """判断 YAML 值是否需要引号，返回适当格式的字符串"""
    # 需要引号的情况：
    # 1. 包含 § 或 & 等 YAML/特殊字符
    # 2. 开头/结尾有空格
    # 3. 看起来像数字/布尔/null
    # 4. 完全为空
    if not value:
        return '""'

    needs_quote = (
        value[0] in " \t" or value[-1] in " \t"
        or any(ch in value for ch in ('§', '&', ':', '#', '!', '@', '%', '{', '}', '[', ']', '|', '>', '<'))
        or _looks_like_special(value)
    )

    if needs_quote:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'

    return value


def _looks_like_special(value: str) -> bool:
    """检查字符串是否像 YAML 特殊值（数字/布尔/null）"""
    lower = value.lower().strip()
    if lower in ("true", "false", "null", "~", "yes", "no", "on", "off"):
        return True
    try:
        float(value)
        return True
    except (ValueError, TypeError):
        pass
    return False


def _sort_key(key: str) -> tuple:
    """排序辅助：按键中的类名和序号排序"""
    parts = key.rsplit(".", 1)
    if len(parts) == 2:
        try:
            return (parts[0], int(parts[1]))
        except ValueError:
            pass
    return (key, 0)
