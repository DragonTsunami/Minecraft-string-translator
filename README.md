# Minecraft Mod 字符串汉化工具

将 Minecraft 模组中的英文字符串翻译为中文，提供三种工作模式：

| 模式 | 命令 | 适用场景 |
|------|------|---------|
| **直接修改 class** | `jar` / `class` / `dir` | 快速汉化，修改后直接使用 |
| **生成语言文件** | `gen-lang` | 模组已有 lang 系统，只缺中文翻译 |
| **生成语言文件 + 修补 class** | `gen-lang --patch-jar` | 模组用 `Component.literal()` 硬编码文本 |

## 特性

- **零外部依赖** — 纯 Python 实现 JVM class 文件解析、字节码修补、YAML 序列化
- **Minecraft 格式保护** — 自动保护 `§`/`&` 颜色代码和运行时占位符不被翻译破坏
- **智能过滤** — 自动排除 Java 标识符、包名、描述符、资源路径等 15+ 种非显示文本
- **4 种翻译后端** — DeepSeek / Google Translate / LibreTranslate / DryRun
- **Mod ID 自动检测** — fabric.mod.json → mods.toml → package prefix → JAR 文件名
- **JSON + YAML 双格式** — `--format json`（默认）或 `--format yml`
- **Class 字节码修补** — `literal()` → `translatable()`，零新增常量池条目
- **签名自动剥离** — 翻译后移除 JAR 签名文件，Minecraft 客户端仍可正常加载
- **安全重跑** — 已翻译文本（≥50% CJK 字符）自动跳过

## 安装

```bash
git clone https://github.com/<your-username>/minecraft_string_translator.git
cd minecraft_string_translator
```

需要 Python 3.10+，无需 `pip install`。

## 快速开始

### 1. 预览可翻译字符串

```bash
python -m minecraft_string_translator list pokebuilder.jar
```

### 2. 生成语言文件（推荐）

```bash
# JSON 格式
python -m minecraft_string_translator gen-lang pokebuilder.jar ./lang_output \
  --backend deepseek --api-key YOUR_KEY

# YAML 格式
python -m minecraft_string_translator gen-lang pokebuilder.jar ./lang_output \
  --format yml --backend deepseek --api-key YOUR_KEY
```

### 3. 生成语言文件 + 修补 class（确保生效）

对于使用 `Text.literal("硬编码文本")` 的模组，仅生成 lang 文件不会生效。使用 `--patch-jar` 自动修补 class 文件：

```bash
python -m minecraft_string_translator gen-lang pokebuilder.jar ./lang_output \
  --patch-jar pokebuilder_patched.jar --backend deepseek --api-key YOUR_KEY
```

输出：
```
lang_output/pokebuilder/
  lang.json              # 语言文件（可直接编辑）
pokebuilder_patched.jar  # 修补后的 JAR（literal→translatable）
```

### 4. 直接翻译 JAR（修改 class 文件）

```bash
python -m minecraft_string_translator jar pokebuilder.jar pokebuilder_zh.jar \
  --backend deepseek --api-key YOUR_KEY
```

## 命令参考

```bash
python -m minecraft_string_translator <子命令> [参数]
```

| 子命令 | 说明 | 示例 |
|--------|------|------|
| `class` | 翻译单个 .class 文件 | `class in.class out.class --backend deepseek` |
| `jar` | 翻译整个 .jar 文件 | `jar in.jar out.jar --include "**/gui/**"` |
| `dir` | 批量翻译目录下的 .class | `dir ./classes/ ./output/` |
| `list` | 预览可翻译字符串 | `list mod.jar -v` |
| `extract` | 提取字符串到 JSON | `extract mod.jar strings.json` |
| `gen-lang` | 生成语言文件 | `gen-lang mod.jar ./lang --format yml --patch-jar out.jar` |

### gen-lang 专属参数

| 参数 | 说明 |
|------|------|
| `--format json\|yml` | 输出格式（默认 json） |
| `--mod-id ID` | 手动指定 Mod ID（跳过自动检测） |
| `--patch-jar PATH` | 输出修补后的 JAR（literal→translatable） |
| `--method-literal NAME` | 手动指定 literal 方法名（默认自动检测） |
| `--method-translatable NAME` | 手动指定 translatable 方法名（默认自动检测） |

### 通用参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--backend` | `dry-run` | deepseek / google / libre / dry-run |
| `--api-key` | — | API 密钥（或设环境变量） |
| `--endpoint` | — | LibreTranslate 端点 URL |
| `--source-lang` | `auto` | 源语言 |
| `--target-lang` | `zh-CN` | 目标语言 |
| `--batch-size` | `50` | 每批翻译的字符串数 |
| `--min-length` | `4` | 短于此值的字符串不翻译 |
| `--dry-run` | — | 预览模式（加 `[ZH]` 前缀，不调 API） |
| `-v, --verbose` | — | 显示每条翻译的原文→译文 |

## 翻译后端

| 后端 | 需要参数 | 环境变量 |
|------|---------|---------|
| `deepseek` | `--api-key` | `DEEPSEEK_API_KEY` |
| `google` | `--api-key` | `GOOGLE_TRANSLATE_API_KEY` |
| `libre` | `--endpoint` | — |
| `dry-run` | — | — |

## 输出示例

### lang.json

```json
{
  "AbilitySelectionMenu.0": "§l§f技能 §7(第\u0001页) » §l\u0001",
  "AbilitySelectionMenu.1": "（当前）",
  "AbilitySelectionMenu.2": "上一页",
  "AbilitySelectionMenu.3": "下一页",
  "BuilderMenu.0": "§c模块已禁用",
  "BuilderMenu.1": "§7此功能已被服务器管理员禁用。"
}
```

### lang.yml

```yaml
# 语言文件 — 自动生成
# 生成时间: 2026-05-16 12:00:00
# 条目数: 203

AbilitySelectionMenu.0: "§l§f技能 §7(第\u0001页) » §l\u0001"
AbilitySelectionMenu.1: （当前）
AbilitySelectionMenu.2: 上一页
```

## Class 修补原理（--patch-jar）

对于使用 `Component.literal("文本")` 硬编码的模组，修补流程：

1. 扫描常量池中的 `InterfaceMethodref`，找到 `method_43470`（Fabric intermediary 中的 `Text.literal`）
2. 扫描字节码，找到 `ldc` + `invokestatic` 调用对
3. 将 `method_43470` 的 Utf8 内容改为 `method_43471`（`Text.translatable`）
4. 将原文字符串的 Utf8 内容替换为 lang key（如 `BuilderMenu.0`）
5. 字节码指令的常量池索引不变 — `ldc` 和 `invokestatic` 操作数自动有效

整个过程**零新增常量池条目**，所有修改在现有 Utf8 内容上完成。

自动检测的方法名映射：

| 映射 | literal | translatable |
|------|---------|-------------|
| Fabric 1.21.x | `method_43470` | `method_43471` |
| Yarn / Mojmap | `literal` | `translatable` |

如使用其他 Minecraft 版本，可通过 `--method-literal` / `--method-translatable` 手动指定。

## 目录结构

```
minecraft_string_translator/
├── README.md
├── .gitignore
├── __init__.py              # 版本号
├── __main__.py              # python -m 入口
├── cli.py                   # 6 个子命令
├── translator.py            # 翻译后端抽象 + 实现
├── strings.py               # 可翻译性检测 + MC 格式保护
├── jar_handler.py           # JAR/ZIP 读写
├── mod_detector.py          # Mod ID 自动检测
├── lang_generator.py        # 语言文件生成 + Class 修补编排
└── classfile/
    ├── models.py            # JVM class 结构 dataclass
    ├── parser.py            # 字节码解析器
    ├── writer.py            # 字节码序列化器
    ├── constant_pool.py     # 常量池翻译编排
    └── bytecode_patcher.py  # literal→translatable 修补
```

## 注意事项

- 翻译后的 JAR 签名失效，Minecraft 客户端不受影响，但无法加载到需要签名验证的服务器
- `--patch-jar` 仅修补使用 `Text.literal(String)` 单参调用的场景
- Windows 终端中文输出依赖 UTF-8 编码（`__main__.py` 已自动配置）
- API Key 建议通过环境变量设置，避免在命令行中暴露

## License

MIT
