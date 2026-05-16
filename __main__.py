"""python -m minecraft_string_translator 入口"""
import sys
import os

# 确保 Windows 控制台输出 UTF-8
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from .cli import main

if __name__ == '__main__':
    main()
