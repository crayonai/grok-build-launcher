"""Prepare the installed Grok Build client for the local gateway."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4


BACKEND = "http://127.0.0.1:9182"
DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "GrokBuild-Magpie"
PROFILE = Path(os.environ["APPDATA"]) / "Cursor/User/settings.json"
ENGINE_PATH = "resources/app/molten/dist/engine/engine.cjs"
HTTP_SETTINGS = {"cursor.general.disableHttp2": True, "cursor.general.disableHttp1SSE": False}


def desktop_engine(desktop):
    if not desktop.is_absolute() or not desktop.is_file() or desktop.name.lower() != "cursor.exe":
        raise RuntimeError(f"请选择 Grok Build 安装目录中的 Cursor.exe。\n{desktop}")
    engine = desktop.parent / ENGINE_PATH
    if not engine.is_file():
        raise RuntimeError(f"找不到 Grok Build 引擎，请检查安装目录。\n{engine}")
    return engine


def engine_config(source):
    match = re.search(rb"(?:process\.env\.)?MOLTEN_GLASS_BACKEND_URL\s*=\s*['\"]([^'\"]+)['\"]", source[:4096])
    if match:
        if match.group(1).rstrip(b"/") != BACKEND.encode():
            raise RuntimeError("桌面端已有其他后端地址，请先检查原来的接入配置。")
        return source
    # Only edit the strict-mode CommonJS entry point with both expected capabilities.
    header = b'"use strict";'
    if (not source.startswith(header) or source.count(b"MOLTEN_GLASS_BACKEND_URL") != 1
            or b"--http-compatibility" not in source):
        raise RuntimeError("无法识别此版本的 Grok Build 引擎。请使用已验证的 3.36.4 版本。")
    assignment = f'\nprocess.env.MOLTEN_GLASS_BACKEND_URL = "{BACKEND}";\n'.encode()
    return header + assignment + source[len(header):]


def profile_config(source):
    """Edit just the two root settings, retaining JSONC comments and formatting."""
    text = source.decode("utf-8-sig")
    tokens = list(re.finditer(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/|[^\s]', text))
    tokens = [token for token in tokens if not token.group().startswith("/")]
    if not tokens or tokens[0].group() != "{" or tokens[-1].group() != "}":
        raise RuntimeError(f"无法识别用户设置文件。\n{PROFILE}")
    # Validate JSONC before editing. Strip comments and trailing commas only in the validation copy.
    parts = [token.group() for token in tokens]
    normalized = "".join(part for index, part in enumerate(parts)
                         if part != "," or parts[index + 1] not in ("}", "]"))
    try:
        json.loads(normalized)
    except ValueError as exc:
        raise RuntimeError(f"用户设置文件格式有误，请先修正。\n{PROFILE}") from exc
    depth = 0
    existing = {}
    edits = []
    for index, token in enumerate(tokens):
        item = token.group()
        if item in ("{", "["):
            depth += 1
        elif item in ("}", "]"):
            depth -= 1
        elif depth == 1 and item.startswith('"') and tokens[index + 1].group() == ":":
            key = json.loads(item)
            if key in HTTP_SETTINGS:
                if key in existing:
                    raise RuntimeError(f"用户设置含重复的网络选项，请检查 {PROFILE}")
                value = tokens[index + 2]
                if not text.startswith(("true", "false"), value.start()):
                    raise RuntimeError(f"网络选项必须为布尔值。\n{PROFILE}")
                old = "true" if text.startswith("true", value.start()) else "false"
                new = json.dumps(HTTP_SETTINGS[key])
                existing[key] = old
                if old != new:
                    edits.append((value.start(), value.start() + len(old), new))
    missing = [f'    "{key}": {json.dumps(value)}' for key, value in HTTP_SETTINGS.items() if key not in existing]
    if missing:
        newline = "\r\n" if "\r\n" in text else "\n"
        insertion = newline + ("," + newline).join(missing)
        if len(tokens) > 2:
            insertion += ","
        insertion += newline
        edits.append((tokens[0].end(), tokens[0].end(), insertion))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text.encode("utf-8-sig" if source.startswith(b"\xef\xbb\xbf") else "utf-8")


def pending_changes(desktop):
    engine = desktop_engine(desktop)
    changes = []
    for path, transform in ((engine, engine_config), (PROFILE, profile_config)):
        original = path.read_bytes() if path.exists() else None
        updated = transform(original if original is not None else b"{}")
        if updated != original:
            changes.append((path, original, updated))
    return changes


def replace_file(path, original, updated):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / path.name
        if updated is not None:
            staged.write_bytes(updated)
        if (path.read_bytes() if path.exists() else None) != original:
            raise RuntimeError(f"文件已被其他程序修改，请重新运行启动器。\n{path}")
        if updated is None:
            path.unlink()
        else:
            staged.replace(path)


def apply_changes(changes):
    if not changes:
        return None
    backup = DATA_DIR / "backups" / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8])
    backup.mkdir(parents=True)
    for path, original, _ in changes:
        if original is not None:
            shutil.copy2(path, backup / path.name)
            if (backup / path.name).read_bytes() != original:
                raise RuntimeError(f"备份校验失败。\n{path}")
    applied = []
    try:
        for path, original, updated in changes:
            replace_file(path, original, updated)
            applied.append((path, original, updated))
        for path, _, updated in changes:
            if path.read_bytes() != updated:
                raise RuntimeError(f"写入后校验失败。\n{path}")
    except Exception:
        for path, original, updated in reversed(applied):
            replace_file(path, updated, original)
        raise
    return backup


def desktop_state():
    """Report only the process state and the transport of the local agent."""
    query = (
        '$ErrorActionPreference="Stop"; '
        '$app = Get-Process -Name Cursor -ErrorAction SilentlyContinue; '
        'if ($app) { "running" }; '
        'Get-CimInstance Win32_Process -Filter "Name=\'node.exe\' OR Name=\'Cursor.exe\'" | '
        'Where-Object { $_.CommandLine -match "agent-host-daemon" -and $_.CommandLine -match "127.0.0.1:9182" } | '
        'ForEach-Object { if ($_.CommandLine -match "--http-compatibility[ =]+http1\\.1") '
        '{ "http1.1" } else { "other" } }'
    )
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", query], capture_output=True,
                            timeout=15, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return set(result.stdout.decode("ascii").splitlines())
