"""
mod_detector.py - Mod ID 检测 & 已有 lang 文件解析

从 JAR 中自动检测模组的命名空间 ID 和已有的语言文件。
"""
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from collections import Counter


@dataclass
class ModInfo:
    mod_id: str
    has_en_us: bool
    en_us_path: str | None
    detection_source: str


def detect_mod_info(jar_path: Path, override_id: str | None = None) -> ModInfo:
    """检测 JAR 中的模组信息"""
    if override_id:
        mod_id = override_id
        detection_source = "user_override"
    else:
        mod_id, detection_source = _detect_mod_id(jar_path)

    # 检查是否有现成的 en_us.json
    en_us_path = _find_file_in_jar(jar_path, f"assets/{mod_id}/lang/en_us.json")
    has_en_us = en_us_path is not None

    return ModInfo(
        mod_id=mod_id,
        has_en_us=has_en_us,
        en_us_path=en_us_path,
        detection_source=detection_source,
    )


def _detect_mod_id(jar_path: Path) -> tuple[str, str]:
    """按优先级检测 mod ID，返回 (mod_id, source)"""

    # 1. fabric.mod.json
    fabric_json = _find_file_in_jar(jar_path, "fabric.mod.json")
    if fabric_json:
        data = _read_json_from_jar(jar_path, fabric_json)
        if data and "id" in data:
            return data["id"], "fabric.mod.json"

    # 2. META-INF/mods.toml
    mods_toml = _find_file_in_jar(jar_path, "META-INF/mods.toml")
    if mods_toml:
        tomldata = _read_bytes_from_jar(jar_path, mods_toml)
        if tomldata:
            text = tomldata.decode("utf-8", errors="replace")
            m = re.search(r'modId\s*=\s*"([^"]+)"', text)
            if m:
                return m.group(1), "META-INF/mods.toml"

    # 3. 从 class 文件包前缀推导
    with zipfile.ZipFile(jar_path, "r") as zf:
        class_files = [
            e.filename for e in zf.infolist()
            if e.filename.endswith(".class") and not e.is_dir()
        ]
    if class_files:
        derived = _derive_mod_id_from_classes(class_files[:30])
        if derived:
            return derived, "package_prefix"

    # 4. JAR 文件名作为后备
    stem = jar_path.stem
    return stem, "jar_filename"


def _derive_mod_id_from_classes(class_files: list[str]) -> str | None:
    """从 class 文件路径推导 mod ID"""
    # 收集所有包前缀（前 2-3 段）
    prefixes: list[str] = []
    for path in class_files:
        parts = path.replace("/", ".").split(".")
        # 去掉 .class，找有意义的前缀
        meaningful = [p for p in parts if p and p[0].islower() and p not in ("com", "net", "org", "io", "dev")]
        if len(meaningful) >= 2:
            # 取共同前缀的后两段作为候选
            idx = parts.index(meaningful[0])
            candidate = ".".join(meaningful[:2])
            prefixes.append(candidate)
        elif meaningful:
            prefixes.append(meaningful[0])

    if not prefixes:
        return None

    # 取最常见的
    counter = Counter(prefixes)
    most_common = counter.most_common(1)[0][0]
    # 取最后一段作为 modid（更简短）
    return most_common.split(".")[-1] if "." in most_common else most_common


def load_en_us_from_jar(jar_path: Path, en_us_path: str) -> dict[str, str]:
    """从 JAR 中读取 en_us.json 并返回 key->value 映射"""
    data = _read_json_from_jar(jar_path, en_us_path)
    if data is None:
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)}


def _find_file_in_jar(jar_path: Path, pattern: str) -> str | None:
    """在 JAR 中查找匹配的文件路径（精确匹配或后缀匹配）"""
    with zipfile.ZipFile(jar_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if info.filename == pattern or info.filename.endswith("/" + pattern):
                return info.filename
    return None


def _read_json_from_jar(jar_path: Path, internal_path: str) -> dict | None:
    """从 JAR 中读取并解析 JSON 文件"""
    raw = _read_bytes_from_jar(jar_path, internal_path)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _read_bytes_from_jar(jar_path: Path, internal_path: str) -> bytes | None:
    """从 JAR 中读取指定文件的原始字节"""
    with zipfile.ZipFile(jar_path, "r") as zf:
        try:
            return zf.read(internal_path)
        except KeyError:
            return None
