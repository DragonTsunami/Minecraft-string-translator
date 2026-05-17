"""
cli.py - 命令行界面

提供 class / jar / dir / list / extract / gen-lang 六个子命令。
"""

import argparse
import sys
import os
from pathlib import Path

from .classfile.parser import ClassFileParser, ClassFileError
from .classfile.writer import ClassFileWriter
from .classfile.constant_pool import ConstantPoolTranslator
from .translator import (
    BatchTranslator, TranslationError, create_backend
)
from .jar_handler import JarHandler, extract_strings_from_jar
from .strings import wrap_mc_safe_translate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m minecraft_string_translator",
        description="Minecraft Mod .class 文件汉化工具 — 翻译常量池中的英文字符串为中文",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python -m minecraft_string_translator list mymod.class
  python -m minecraft_string_translator class MyMod.class MyMod_zh.class --dry-run
  python -m minecraft_string_translator dir ./mod_classes/ ./output/ --backend google --api-key YOUR_KEY
  python -m minecraft_string_translator jar mymod.jar mymod_zh.jar --backend libre --endpoint http://localhost:5000
  python -m minecraft_string_translator extract mymod.jar strings.json
  python -m minecraft_string_translator gen-lang mymod.jar ./lang_output --format yml --backend deepseek
        """,
    )

    sub = parser.add_subparsers(dest="command", help="子命令")

    # ====== 通用参数 ======
    def add_common_args(p):
        p.add_argument("--backend", default="dry-run",
                       choices=["dry-run", "deepseek", "google", "libre"],
                       help="翻译后端 (default: dry-run)")
        p.add_argument("--api-key", default=None,
                       help="翻译 API 密钥")
        p.add_argument("--endpoint", default=None,
                       help="LibreTranslate 端点 URL")
        p.add_argument("--source-lang", default="auto",
                       help="源语言 (default: auto)")
        p.add_argument("--target-lang", default="zh-CN",
                       help="目标语言 (default: zh-CN)")
        p.add_argument("--batch-size", type=int, default=50,
                       help="每次 API 调用的字符串数量 (default: 50)")
        p.add_argument("--min-length", type=int, default=4,
                       help="最短可翻译字符串长度 (default: 4)")
        p.add_argument("--dry-run", action="store_true",
                       help="预览模式，不写入文件")
        p.add_argument("--verbose", "-v", action="store_true",
                       help="详细输出")

    # ====== class 子命令 ======
    class_cmd = sub.add_parser("class", help="翻译单个 .class 文件")
    class_cmd.add_argument("input", help="输入 .class 文件路径")
    class_cmd.add_argument("output", help="输出 .class 文件路径")
    add_common_args(class_cmd)

    # ====== jar 子命令 ======
    jar_cmd = sub.add_parser("jar", help="翻译 .jar 文件中的所有 .class")
    jar_cmd.add_argument("input", help="输入 .jar 文件路径")
    jar_cmd.add_argument("output", help="输出 .jar 文件路径")
    jar_cmd.add_argument("--include", default=None,
                         help="仅处理匹配此 glob 模式的 class 文件")
    jar_cmd.add_argument("--exclude", default=None,
                         help="跳过匹配此 glob 模式的 class 文件")
    add_common_args(jar_cmd)

    # ====== dir 子命令 ======
    dir_cmd = sub.add_parser("dir", help="批量翻译目录下的所有 .class 文件")
    dir_cmd.add_argument("input", help="输入目录")
    dir_cmd.add_argument("output", help="输出目录")
    dir_cmd.add_argument("--include", default=None,
                         help="仅处理匹配此 glob 模式的文件")
    add_common_args(dir_cmd)

    # ====== list 子命令 ======
    list_cmd = sub.add_parser("list", help="列出 .class 文件中可翻译的字符串（不修改文件）")
    list_cmd.add_argument("input", help="输入 .class 或 .jar 文件路径")
    list_cmd.add_argument("--min-length", type=int, default=4,
                          help="最短可翻译字符串长度 (default: 4)")
    list_cmd.add_argument("--verbose", "-v", action="store_true",
                          help="显示更多细节")

    # ====== extract 子命令 ======
    extract_cmd = sub.add_parser("extract", help="从 .jar 提取所有可翻译字符串到 JSON")
    extract_cmd.add_argument("input", help="输入 .jar 文件路径")
    extract_cmd.add_argument("output", help="输出 JSON 文件路径")
    extract_cmd.add_argument("--min-length", type=int, default=4,
                             help="最短可翻译字符串长度 (default: 4)")

    # ====== gen-lang 子命令 ======
    gen_lang_cmd = sub.add_parser("gen-lang", help="生成语言文件 (lang.yml / lang.json)")
    gen_lang_cmd.add_argument("input", help="输入 .jar 文件路径")
    gen_lang_cmd.add_argument("output", nargs="?", default="./lang_output",
                              help="输出根目录 (default: ./lang_output)")
    gen_lang_cmd.add_argument("--format", default="json", choices=["json", "yml", "yaml"],
                              help="输出格式: json 或 yml (default: json)")
    gen_lang_cmd.add_argument("--mod-id", default=None,
                              help="手动指定 Mod ID（跳过自动检测）")
    gen_lang_cmd.add_argument("--patch-jar", default=None, metavar="PATH",
                              help="同时输出 patched JAR（literal→translatable）")
    gen_lang_cmd.add_argument("--method-literal", default=None,
                              help="手动指定 literal 方法名（默认自动检测 method_43470/literal）")
    gen_lang_cmd.add_argument("--method-translatable", default=None,
                              help="手动指定 translatable 方法名（默认自动检测 method_43471/translatable）")
    gen_lang_cmd.add_argument("--direct", action="store_true",
                              help="直接翻译模式：中文文本直接写入 literal()（服务端模组，无需客户端 lang 文件）")
    add_common_args(gen_lang_cmd)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    try:
        if args.command == "class":
            _handle_class(args)
        elif args.command == "jar":
            _handle_jar(args)
        elif args.command == "dir":
            _handle_dir(args)
        elif args.command == "list":
            _handle_list(args)
        elif args.command == "extract":
            _handle_extract(args)
        elif args.command == "gen-lang":
            _handle_gen_lang(args)
    except ClassFileError as e:
        print(f"错误: 无效的 class 文件 - {e}", file=sys.stderr)
        sys.exit(1)
    except TranslationError as e:
        print(f"错误: 翻译失败 - {e}", file=sys.stderr)
        sys.exit(2)
    except FileNotFoundError as e:
        print(f"错误: 文件不存在 - {e}", file=sys.stderr)
        sys.exit(3)
    except Exception as e:
        print(f"错误: {e}", file=sys.stderr)
        if getattr(args, 'verbose', False):
            import traceback
            traceback.print_exc()
        sys.exit(4)


def _make_text_translate_fn(args):
    """根据 CLI 参数创建文本级翻译函数 (list[str] -> list[str])"""
    if args.dry_run:
        backend = create_backend("dry-run")
    else:
        backend_kwargs = {}
        if args.api_key:
            backend_kwargs["api_key"] = args.api_key
        if args.endpoint:
            backend_kwargs["endpoint"] = args.endpoint
        backend = create_backend(args.backend, **backend_kwargs)

    batch = BatchTranslator(
        backend=backend,
        max_batch_size=args.batch_size,
        max_retries=3,
        retry_delay=1.0,
    )

    # 包装翻译函数：自动保护/恢复 Minecraft §/& 格式代码
    safe_translate = wrap_mc_safe_translate(
        lambda texts: batch.translate(
            texts,
            source_lang=args.source_lang,
            target_lang=args.target_lang,
        )
    )

    return safe_translate, batch


def _make_translate_fn(args):
    """根据 CLI 参数创建 class 字节级翻译函数 (bytes -> bytes)"""
    text_translate_fn, batch = _make_text_translate_fn(args)

    parser = ClassFileParser()
    writer = ClassFileWriter()

    def translate_class(data: bytes) -> bytes:
        cf = parser.parse(data)
        cpt = ConstantPoolTranslator(cf.constant_pool, text_translate_fn)
        translatable = cpt.find_translatable(min_length=args.min_length)
        originals = {idx: cpt.cp.entries[idx - 1].data.decode('utf-8', errors='replace')
                     for idx in translatable}
        translations = cpt.translate(min_length=args.min_length)
        if args.verbose and translations:
            for idx, text in translations.items():
                orig_text = originals.get(idx, '?')
                print(f"    cp#{idx}: {orig_text[:60]} -> {text[:60]}")
        return writer.write(cf)

    return translate_class, batch


def _handle_class(args):
    translate_fn, _ = _make_translate_fn(args)

    input_path = Path(args.input)
    output_path = Path(args.output)

    data = input_path.read_bytes()
    translated = translate_fn(data)

    if not args.dry_run:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(translated)
        print(f"[OK]已翻译: {input_path} → {output_path}")
    else:
        print(f"[PREVIEW] 预览完成: {input_path} (未写入文件)")


def _handle_jar(args):
    translate_fn, _ = _make_translate_fn(args)

    jar_handler = JarHandler(Path(args.input), Path(args.output))

    # 文件过滤器
    def file_filter(filename: str) -> bool:
        if args.include:
            import fnmatch
            if not fnmatch.fnmatch(filename, args.include):
                return False
        if args.exclude:
            import fnmatch
            if fnmatch.fnmatch(filename, args.exclude):
                return False
        return True

    def progress(name, done, total):
        if total > 0:
            print(f"\r  处理中: {done}/{total} ({100*done//total}%)", end="", flush=True)

    print(f"[JAR] 处理 JAR: {args.input}")
    if args.dry_run:
        print("  [PREVIEW] 预览模式（不会写入文件）")
        # preview: just parse each class and show translatable strings
        from .classfile.parser import ClassFileParser
        from .classfile.constant_pool import ConstantPoolTranslator
        import zipfile

        parser = ClassFileParser()
        total_strings = 0
        with zipfile.ZipFile(args.input, 'r') as zf:
            for entry in zf.infolist():
                if entry.is_dir() or not entry.filename.endswith('.class'):
                    continue
                if not file_filter(entry.filename):
                    continue
                data = zf.read(entry.filename)
                cf = parser.parse(data)
                cpt = ConstantPoolTranslator(cf.constant_pool, lambda x: x)
                translatable = cpt.find_translatable(args.min_length)
                if translatable:
                    total_strings += len(translatable)
                    if args.verbose:
                        print(f"\n  {entry.filename}:")
                        for idx, text in translatable.items():
                            print(f"    cp#{idx}: {text[:80]}")
        print(f"\n  总计: {total_strings} 条可翻译字符串")
    else:
        jar_handler.process(translate_fn, file_filter, progress)
        print()
        print(f"[OK]已翻译: {args.input} → {args.output}")


def _handle_dir(args):
    input_dir = Path(args.input)
    output_dir = Path(args.output)

    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    translate_fn, _ = _make_translate_fn(args)

    class_files = list(input_dir.rglob("*.class"))

    if args.include:
        import fnmatch
        class_files = [f for f in class_files
                       if fnmatch.fnmatch(str(f.relative_to(input_dir)), args.include)]

    print(f"[DIR] 处理目录: {input_dir} ({len(class_files)} 个 .class 文件)")

    for i, cf_path in enumerate(class_files):
        rel = cf_path.relative_to(input_dir)
        out_path = output_dir / rel

        print(f"  [{i+1}/{len(class_files)}] {rel}")
        data = cf_path.read_bytes()
        try:
            translated = translate_fn(data)
        except Exception as e:
            print(f"    ⚠️ 跳过: {e}")
            # 翻译失败时复制原文件
            translated = data

        if not args.dry_run:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(translated)

    if args.dry_run:
        print("[PREVIEW] 预览完成（未写入文件）")
    else:
        print(f"[OK]已翻译 {len(class_files)} 个文件 → {output_dir}")


def _handle_list(args):
    input_path = Path(args.input)

    if input_path.suffix == '.jar':
        print(f"[JAR] 提取 JAR: {input_path}\n")
        strings = extract_strings_from_jar(input_path)
        total = 0
        for filename, texts in strings.items():
            # 应用 min_length 过滤
            from .strings import is_translatable
            filtered = [t for t in texts if is_translatable(t, args.min_length)]
            if not filtered:
                continue
            print(f"  {filename}:")
            for t in filtered:
                print(f"    {t}")
            total += len(filtered)
            if args.verbose:
                print()
        print(f"\n  总计: {total} 条可翻译字符串 (来自 {len(strings)} 个 class 文件)")
    else:
        # 单个 .class 文件
        parser = ClassFileParser()
        data = input_path.read_bytes()
        cf = parser.parse(data)

        from .classfile.constant_pool import ConstantPoolTranslator
        cpt = ConstantPoolTranslator(cf.constant_pool, lambda x: x)
        translatable = cpt.find_translatable(args.min_length)

        print(f"[FILE] {input_path}")
        print(f"   版本: Java {cf.major_version - 44} (major={cf.major_version})")
        print(f"   常量池: {cf.constant_pool.pool_count - 1} 条目")
        print(f"   可翻译字符串: {len(translatable)} 条\n")

        for idx, text in translatable.items():
            utf8 = cf.constant_pool.entries[idx - 1]
            print(f"  cp#{idx}: ({len(utf8.data)} bytes) {text}")

        print(f"\n  总计: {len(translatable)} 条可翻译字符串")


def _handle_extract(args):
    input_path = Path(args.input)
    output_path = Path(args.output)

    strings = extract_strings_from_jar(input_path)

    # 过滤
    from .strings import is_translatable
    filtered = {}
    for filename, texts in strings.items():
        f_texts = [t for t in texts if is_translatable(t, args.min_length)]
        if f_texts:
            filtered[filename] = f_texts

    import json
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(filtered, f, ensure_ascii=False, indent=2)

    total = sum(len(v) for v in filtered.values())
    print(f"[OK]提取 {total} 条字符串 ({len(filtered)} 个 class) → {output_path}")


def _handle_gen_lang(args):
    from .mod_detector import detect_mod_info
    from .lang_generator import generate_lang_files

    jar_path = Path(args.input)
    output_base = Path(args.output)

    # 1. 检测 Mod ID
    mod_info = detect_mod_info(jar_path, override_id=args.mod_id)
    print(f"[MOD] Mod ID: {mod_info.mod_id} (来源: {mod_info.detection_source})")
    print(f"[MOD] 已有 en_us.json: {'是' if mod_info.has_en_us else '否'}")

    # 2. 创建文本级翻译函数
    text_translate_fn, _ = _make_text_translate_fn(args)

    # 3. 生成语言文件（可选 patching）
    patch_jar_path = Path(args.patch_jar) if args.patch_jar else None
    result = generate_lang_files(
        jar_path=jar_path,
        output_base=output_base,
        mod_info=mod_info,
        translate_fn=text_translate_fn,
        file_format=args.format,
        min_length=args.min_length,
        patch_jar_path=patch_jar_path,
        literal_name=args.method_literal,
        translatable_name=args.method_translatable,
        direct=args.direct,
    )

    # 4. 输出结果
    print(f"[OK] 模式: {result.mode}")
    print(f"[OK] 翻译了 {result.input_count} 条字符串")
    print(f"[OK] 输出: {result.output_file}")
    if result.patched_jar:
        print(f"[OK] Patched JAR: {result.patched_jar}")


if __name__ == '__main__':
    main()
