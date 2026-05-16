"""
translator.py - 翻译后端抽象与实现

提供可插拔的翻译后端架构，支持:
- DryRunBackend: 测试用，不调用 API
- DeepSeekBackend: DeepSeek Chat API（OpenAI 兼容接口）
- GoogleTranslateBackend: Google Cloud Translation API v3
- LibreTranslateBackend: 自托管 LibreTranslate 实例
"""

from abc import ABC, abstractmethod
from typing import Callable
import json
import urllib.request
import urllib.error
import time
import re
import sys


class TranslationError(Exception):
    """翻译失败异常"""
    def __init__(self, message: str, original: str = ""):
        super().__init__(message)
        self.original = original


class TranslationBackend(ABC):
    """翻译后端抽象基类"""

    @abstractmethod
    def translate_batch(self, texts: list[str],
                        source_lang: str = "auto",
                        target_lang: str = "zh-CN") -> list[str]:
        ...


# ==================== Dry Run 后端（测试用） ====================

class DryRunBackend(TranslationBackend):
    """不实际翻译，在原文前加 [ZH] 前缀，方便测试"""

    def __init__(self, prefix: str = "[ZH] "):
        self.prefix = prefix

    def translate_batch(self, texts, source_lang="auto", target_lang="zh-CN"):
        return [f"{self.prefix}{t}" for t in texts]


# ==================== DeepSeek 大模型翻译 ====================

class DeepSeekBackend(TranslationBackend):
    """
    使用 DeepSeek Chat API 进行翻译（OpenAI 兼容接口）。

    需要:
    - api_key: DeepSeek API Key
    - model: 模型名称 (default: deepseek-chat)
    """

    BASE_URL = "https://api.deepseek.com/chat/completions"

    def __init__(self, api_key: str | None = None, model: str = "deepseek-chat"):
        import os
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        self.model = model
        if not self.api_key:
            raise TranslationError(
                "DeepSeek requires an API key (--api-key or DEEPSEEK_API_KEY env)"
            )

    def translate_batch(self, texts, source_lang="auto", target_lang="zh-CN"):
        # 构建翻译 prompt：每行一个原文，要求返回每行翻译
        numbered = "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))

        system_prompt = (
            f"You are a Minecraft mod translator. Translate each line from "
            f"English to {target_lang} (Simplified Chinese).\n"
            f"IMPORTANT RULES:\n"
            f"1. Preserve ALL placeholders like __MC_0__, __MC_1__ — do NOT translate or change them\n"
            f"2. Preserve ALL Minecraft color codes (starting with §) — do NOT translate or change them\n"
            f"3. If a line is already in Chinese or contains only symbols/numbers, keep it unchanged\n"
            f"4. Reply with ONLY the translations, one per line, in format [N] translated_text\n"
            f"5. Do NOT add explanations, notes, or extra text"
        )

        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": numbered},
            ],
            "temperature": 0.3,
            "max_tokens": 4096,
        }

        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(
            self.BASE_URL,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }
        )

        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                resp = json.loads(response.read().decode('utf-8'))
                content = resp["choices"][0]["message"]["content"].strip()
                return self._parse_response(content, texts, expected_count=len(texts))
        except urllib.error.HTTPError as e:
            body_text = e.read().decode('utf-8', errors='replace')
            raise TranslationError(f"DeepSeek API error {e.code}: {body_text}")
        except Exception as e:
            raise TranslationError(f"DeepSeek request failed: {e}")

    def _parse_response(self, content: str, originals: list[str], expected_count: int) -> list[str]:
        """解析大模型返回的文本，提取每行翻译"""
        results: dict[int, str] = {}
        for line in content.split("\n"):
            line = line.strip()
            if not line:
                continue
            m = re.match(r'^\[(\d+)\]\s*(.+)$', line)
            if m:
                results[int(m.group(1))] = m.group(2)

        # 按序号排列
        translations: list[str] = []
        for i in range(expected_count):
            if i in results:
                translations.append(results[i])
            else:
                # 行数不够，用原文补全
                translations.append(originals[i] if i < len(originals) else "")

        return translations[:expected_count]


# ==================== Google Cloud Translation API v3 ====================

class GoogleTranslateBackend(TranslationBackend):
    BASE_URL = "https://translation.googleapis.com/language/translate/v2"

    def __init__(self, api_key: str | None = None, project_id: str | None = None):
        import os
        self.api_key = api_key or os.environ.get("GOOGLE_TRANSLATE_API_KEY", "")
        if not self.api_key:
            raise TranslationError("Google Translate requires an API key")

    def translate_batch(self, texts, source_lang="auto", target_lang="zh-CN"):
        results = []
        url = f"{self.BASE_URL}?key={self.api_key}"
        body = {"q": texts, "target": target_lang, "format": "text"}
        if source_lang and source_lang != "auto":
            body["source"] = source_lang

        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(url, data=data,
                                      headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                resp = json.loads(response.read().decode('utf-8'))
                for t in resp.get("data", {}).get("translations", []):
                    results.append(t.get("translatedText", ""))
        except urllib.error.HTTPError as e:
            body_text = e.read().decode('utf-8', errors='replace')
            raise TranslationError(f"Google Translate API error {e.code}: {body_text}")
        except Exception as e:
            raise TranslationError(f"Google Translate request failed: {e}")
        return results


# ==================== LibreTranslate 自托管后端 ====================

class LibreTranslateBackend(TranslationBackend):
    def __init__(self, endpoint: str = "http://localhost:5000",
                 api_key: str | None = None):
        self.endpoint = endpoint.rstrip('/')
        self.api_key = api_key

    def translate_batch(self, texts, source_lang="auto", target_lang="zh-CN"):
        url = f"{self.endpoint}/translate"
        body = {"q": texts, "source": source_lang, "target": target_lang, "format": "text"}
        if self.api_key:
            body["api_key"] = self.api_key
        data = json.dumps(body).encode('utf-8')
        req = urllib.request.Request(url, data=data,
                                      headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                resp = json.loads(response.read().decode('utf-8'))
                return resp.get("translatedText", texts)
        except urllib.error.HTTPError as e:
            body_text = e.read().decode('utf-8', errors='replace')
            raise TranslationError(f"LibreTranslate error {e.code}: {body_text}")
        except Exception as e:
            raise TranslationError(f"LibreTranslate request failed: {e}")


# ==================== 批量翻译器 ====================

class BatchTranslator:
    def __init__(self, backend: TranslationBackend,
                 max_batch_size: int = 100,
                 max_retries: int = 3,
                 retry_delay: float = 1.0):
        self.backend = backend
        self.max_batch_size = max_batch_size
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def translate(self, texts: list[str],
                  progress_callback: Callable[[int, int], None] | None = None,
                  source_lang: str = "auto",
                  target_lang: str = "zh-CN") -> list[str]:
        if not texts:
            return []
        total = len(texts)
        results: list[str] = []
        for i in range(0, total, self.max_batch_size):
            batch = texts[i:i + self.max_batch_size]
            translated = self._translate_with_retry(batch, source_lang, target_lang)
            results.extend(translated)
            if progress_callback:
                progress_callback(min(i + len(batch), total), total)
        return results

    def _translate_with_retry(self, batch, source_lang, target_lang):
        last_error = None
        for attempt in range(self.max_retries):
            try:
                return self.backend.translate_batch(batch, source_lang, target_lang)
            except TranslationError as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    wait = self.retry_delay * (2 ** attempt)
                    print(f"  翻译失败 (尝试 {attempt + 1}/{self.max_retries}), "
                          f"{wait:.0f}s 后重试...", file=sys.stderr)
                    time.sleep(wait)
            except Exception as e:
                last_error = TranslationError(str(e))
        raise TranslationError(f"翻译失败（已重试 {self.max_retries} 次）: {last_error}")


def create_backend(backend_name: str, **kwargs) -> TranslationBackend:
    backends = {
        "dry-run": DryRunBackend,
        "dryrun": DryRunBackend,
        "deepseek": DeepSeekBackend,
        "google": GoogleTranslateBackend,
        "libre": LibreTranslateBackend,
        "libretranslate": LibreTranslateBackend,
    }
    cls = backends.get(backend_name.lower())
    if cls is None:
        raise ValueError(
            f"Unsupported backend: {backend_name}. "
            f"Available: {', '.join(backends.keys())}"
        )
    return cls(**kwargs)
