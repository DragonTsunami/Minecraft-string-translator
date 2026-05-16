# Minecraft Mod 字符串汉化工具

将 Minecraft 模组中的英文字符串翻译为中文，支持两种工作方式：

- **直接修改 `.class` / `.jar`** — 修改 JVM 字节码常量池，翻译硬编码字符串
- **生成语言文件** — 从 JAR 提取字符串，生成 `lang.json` / `lang.yml`（非破坏性、可编辑）

## 特性

- 零外部依赖，纯 Python 实现 JVM class 文件解析
- 自动保护 Minecraft `§` / `&` 格式化代码和运行时占位符
- 自动排除 Java 标识符、包名、描述符、资源路径等非显示文本
- 支持 4 种翻译后端：DeepSeek、Google Translate、LibreTranslate、DryRun
- Mod ID 自动检测（fabric.mod.json / mods.toml / package prefix）
- 输出 YAML 或 JSON 格式的语言文件
- JAR 签名文件自动剥离
- 已翻译文本（≥50% CJK 字符）自动跳过，安全重跑

## 安装

```bash
git clone https://github.com/<your-username>/minecraft_string_translator.git
cd minecraft_string_translator
```

需要 Python 3.10+，无需安装任何第三方库。

## 命令概览

```bash
python -m minecraft_string_translator <子命令> [参数]
```

| 子命令 | 说明 |
|--------|------|
| `class` | 翻译单个 .class 文件 |
| `jar` | 翻译整个 .jar 文件 |
| `dir` | 批量翻译目录下的所有 .class |
| `list` | 列出可翻译字符串（不修改文件） |
| `extract` | 提取所有可翻译字符串到 JSON |
| `gen-lang` | 生成语言文件 (.json / .yml) |

## 使用示例

### 翻译整个 JAR（修改 class 文件）

```bash
python -m minecraft_string_translator jar pokebuilder.jar pokebuilder_zh.jar \
  --backend deepseek --api-key YOUR_DEEPSEEK_API_KEY
```

### 生成语言文件（非破坏性，推荐）

```bash
# JSON 格式
python -m minecraft_string_translator gen-lang pokebuilder.jar ./config \
  --backend deepseek --api-key YOUR_KEY

# YAML 格式（编辑更友好）
python -m minecraft_string_translator gen-lang pokebuilder.jar ./config \
  --format yml --backend deepseek --api-key YOUR_KEY
```

### 预览可翻译字符串

```bash
python -m minecraft_string_translator list pokebuilder.jar
```

### 输出语言文件示例

```yaml
# lang.yml — 可直接编辑
BuilderMenu.0: "§l§f编辑器 §7» §l\u0001"
BuilderMenu.1: "§a已切换闪光状态！"
BuilderMenu.2: "§c代币不足！"
```

## 翻译后端

| 后端 | 参数 | 说明 |
|------|------|------|
| `deepseek` | `--api-key` | DeepSeek Chat API，OpenAI 兼容 |
| `google` | `--api-key` | Google Cloud Translation API |
| `libre` | `--endpoint` | 自托管 LibreTranslate |
| `dry-run` | — | 仅预览，加 `[ZH]` 前缀 |

设置环境变量可省略 `--api-key`：`DEEPSEEK_API_KEY`、`GOOGLE_TRANSLATE_API_KEY`

## 通用参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--backend` | `dry-run` | 翻译后端 |
| `--api-key` | — | API 密钥 |
| `--batch-size` | `50` | 每次 API 调用处理的字符串数 |
| `--min-length` | `4` | 小于此长度的字符串不翻译 |
| `--dry-run` | — | 预览模式，不写入文件 |
| `-v, --verbose` | — | 显示详细输出 |

## 原理简述

1. 解析 JVM `.class` 文件的常量池，找到 `CONSTANT_String` 引用的 `CONSTANT_Utf8` 条目
2. 通过 `is_translatable()` 过滤非显示文本（标识符、描述符、包名等 15+ 规则）
3. 翻译前用占位符保护 `§`/`&` 格式码和不可打印控制字符，翻译后恢复
4. 翻译结果写回原条目，常量池索引不变（不增删条目），字节码引用自动有效
5. JAR 处理时剥离 META-INF 签名文件（翻译后已失效）

## 输出结构（gen-lang）

```
<output>/<modid>/
  lang.json    # --format json（默认）
  lang.yml     # --format yml
```

可直接放入 Minecraft `resourcepacks/` 目录加载，或在 mod 的 config 目录中使用。

## 注意事项

- 翻译后的 JAR 无法加载到需要签名验证的服务器（Minecraft 客户端通常无此限制）
- 某些 mod 使用 `Component.literal()` 硬编码文本而非语言系统，仅生成 lang 文件无法生效，需要同时翻译 class 文件
- Windows 下输出中文确保终端编码为 UTF-8（工具已自动配置）

## License

MIT
