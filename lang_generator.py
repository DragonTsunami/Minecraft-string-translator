"""
lang_generator.py - 语言文件生成的核心逻辑

处理两种模式：
- Case A: 从已有的 en_us.json 翻译值，生成目标语言文件
- Case B: 从 .class 常量池提取字符串，自动生成键 + 翻译

支持 JSON 和 YAML 两种输出格式。
"""
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from .jar_handler import extract_strings_from_jar
from .mod_detector import ModInfo, load_en_us_from_jar


@dataclass
class LangResult:
    mode: str  # "from_en_us" | "from_classfiles"
    input_count: int
    output_dir: Path
    output_file: Path


def generate_lang_files(
    jar_path: Path,
    output_base: Path,
    mod_info: ModInfo,
    translate_fn: Callable[[list[str]], list[str]],
    file_format: str = "json",
    min_length: int = 4,
    progress_callback: Callable[[int, int], None] | None = None,
) -> LangResult:
    """生成语言文件的主编排函数"""
    output_dir = output_base / mod_info.mod_id
    output_dir.mkdir(parents=True, exist_ok=True)

    if mod_info.has_en_us and mod_info.en_us_path:
        # Case A: 翻译已有 en_us.json
        count, output_file = _generate_from_en_us(
            jar_path, mod_info.en_us_path,
            output_dir, translate_fn, file_format, progress_callback
        )
        mode = "from_en_us"
    else:
        # Case B: 从 class 文件提取
        count, output_file = _generate_from_classfiles(
            jar_path, output_dir, translate_fn,
            file_format, min_length, progress_callback
        )
        mode = "from_classfiles"

    return LangResult(
        mode=mode,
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
