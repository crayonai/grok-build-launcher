"""Start the local BYOK service and the installed Grok Build desktop on Windows."""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
import winreg
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from desktop_setup import BACKEND, DATA_DIR, apply_changes, desktop_engine, desktop_state, pending_changes
PATHS_FILE = DATA_DIR / "launcher-paths.json"
DEFAULT_GATEWAY = DATA_DIR / "cursor-byok/cursor-byok-desktop.exe"
GATEWAY_SHA256 = "1664e1968f42a1db39cc233cc8072f7889a313257694f00bb04792c87016a274"
CONTEXT_GATEWAY_SHA256 = "040d6701da7a3dd8e4d4871c9baec7eff904b2bc36a7f5f358a5c2ab9e6ffc00"
PREVIOUS_GATEWAY_HASHES = {
    "45c90655df03e2e968e5a4a03bbfdc82d734a1087522d83698cc4620c20fcc7e",
    "d8b5cebe23edd44f8802c9b295d20d720c3c6abee28eaaa56d438cd6bfcd0556",
    "d9624f9bad01d05af8b612e94d9237b65284594502bae992b1ef9b3ea8fc44d7",
    "9738e54bdf58a16a94c616af05af8595b97bafeebe93afcea373f2d991d59235",
}
GATEWAY_URL = "https://github.com/hainuoli/cursor-byok/releases/download/v1.1.0/cursor-byok-1.1.0-windows-amd64.zip"
GATEWAY_DB = Path.home() / ".cursor-byok-v3/cursor-byok.db"
LOCAL = BACKEND + "/__byok-api__"
MODELS = LOCAL + "/api/models"
OPENER = build_opener(ProxyHandler({}))


def find_desktop():
    candidates = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall") as uninstall:
                for index in range(winreg.QueryInfoKey(uninstall)[0]):
                    try:
                        with winreg.OpenKey(uninstall, winreg.EnumKey(uninstall, index)) as app:
                            name = winreg.QueryValueEx(app, "DisplayName")[0]
                            if name in ("Cursor", "Cursor (User)", "Cursor (System)", "Grok Build",
                                        "Grok Build (User)", "Grok Build (System)"):
                                location = winreg.QueryValueEx(app, "InstallLocation")[0]
                                candidates.append(Path(location) / "Cursor.exe")
                    except OSError:
                        continue
        except OSError:
            continue
    default = Path(os.environ["ProgramFiles"]) / "Cursor/Cursor.exe"
    candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs/Cursor/Cursor.exe")
    candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs/Grok Build/Cursor.exe")
    candidates.append(Path(os.environ["ProgramFiles"]) / "Grok Build/Cursor.exe")
    return next((path for path in candidates if path.is_file()), default)


def program_paths():
    if not PATHS_FILE.exists():
        return find_desktop(), DEFAULT_GATEWAY
    try:
        paths = json.loads(PATHS_FILE.read_text(encoding="utf-8"))
        return Path(paths["desktop"]), Path(paths["gateway"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"路径配置有误，请在模型设置中重新保存程序路径。\n{PATHS_FILE}") from exc


def check_desktop(desktop):
    changes = pending_changes(desktop)
    if changes:
        paths = "\n".join(str(path) for path, _, _ in changes)
        raise RuntimeError(f"本地接入需要修复。请退出 Grok Build 后运行 Start-GrokBuild.cmd。\n{paths}")


def check_gateway(gateway):
    if not gateway.is_absolute() or not gateway.is_file():
        raise RuntimeError(f"找不到 BYOK 网关，请在模型设置中选择程序路径。\n{gateway}")
    with gateway.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest not in (GATEWAY_SHA256, CONTEXT_GATEWAY_SHA256) and digest not in PREVIOUS_GATEWAY_HASHES:
            raise RuntimeError(f"BYOK 网关校验失败，请选择已验证的 1.1.0 版本。\n{gateway}")
    return digest


def save_paths(desktop, gateway):
    desktop_engine(desktop)
    if gateway != DEFAULT_GATEWAY or gateway.exists():
        check_gateway(gateway)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = DATA_DIR / f"{uuid4()}.tmp"
    temporary.write_text(json.dumps({"desktop": str(desktop), "gateway": str(gateway)}, ensure_ascii=False),
                         encoding="utf-8")
    temporary.replace(PATHS_FILE)


def request(url, payload=None, *, method=None, timeout=10):
    headers = {"Content-Type": "application/json"}
    data = json.dumps(payload).encode() if payload is not None else None
    with OPENER.open(Request(url, data=data, headers=headers, method=method), timeout=timeout) as response:
        data = response.read()
        return json.loads(data) if data else None


def initial_model():
    path = Path.home() / ".grok/config.toml"
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        model = tomllib.load(stream).get("model", {}).get("magpie/group/deepseek")
    if not model:
        return None
    if model.get("api_backend") != "responses" or not model.get("api_key", "").strip():
        return None
    return {
        "display_name": "Magpie DeepSeek", "group_name": "Magpie", "type": "openai",
        "base_url": model["base_url"].rstrip("/"), "api_key": model["api_key"], "model_id": model["model"],
        "tooltip_data": "Magpie / DeepSeek", "openai_endpoint": "/v1/responses",
        "context_window_tokens": model.get("context_window"),
    }


def install_gateway(upgrade=False):
    """Use the bundled copy for offline setup, or the pinned release when running from source."""
    bundled = Path(__file__).parent / DEFAULT_GATEWAY.name
    DEFAULT_GATEWAY.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEFAULT_GATEWAY.parent) as folder:
        staged = Path(folder) / DEFAULT_GATEWAY.name
        if bundled.is_file():
            staged.write_bytes(bundled.read_bytes())
        else:
            print("正在下载 Cursor BYOK 1.1.0…", flush=True)
            try:
                with build_opener().open(GATEWAY_URL, timeout=35) as response:
                    archive = Path(folder) / "gateway.zip"
                    archive.write_bytes(response.read(110 * 1024 * 1024))
                with ZipFile(archive) as package:
                    entry = package.getinfo(staged.name)
                    if entry.file_size > 100 * 1024 * 1024:
                        raise RuntimeError("网关安装包大小异常。")
                    staged.write_bytes(package.read(entry))
            except (OSError, BadZipFile, KeyError) as exc:
                raise RuntimeError("下载网关失败，请检查网络连接或使用包含网关的完整包。") from exc
        digest = check_gateway(staged)
        if upgrade:
            if digest != GATEWAY_SHA256 or check_gateway(DEFAULT_GATEWAY) not in PREVIOUS_GATEWAY_HASHES:
                raise RuntimeError("网关版本已变化，请重新启动。")
            backup = DATA_DIR / "backups" / uuid4().hex / DEFAULT_GATEWAY.name
            backup.parent.mkdir(parents=True)
            backup.write_bytes(DEFAULT_GATEWAY.read_bytes())
            check_gateway(backup)
            staged.replace(DEFAULT_GATEWAY)
            return
        try:
            staged.rename(DEFAULT_GATEWAY)
        except FileExistsError:
            check_gateway(DEFAULT_GATEWAY)


def prepare_gateway_port(database):
    """Seed only the port setting. BYOK 1.1.0 creates this table with IF NOT EXISTS."""
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "service_settings" not in tables:
            raise RuntimeError(f"无法识别本机网关数据库，请检查 BYOK 设置。\n{database}")
        db.execute("CREATE TABLE IF NOT EXISTS service_settings (setting_key TEXT PRIMARY KEY, "
                   "value_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL)")
        row = db.execute("SELECT value_json FROM service_settings WHERE setting_key='network_ports'").fetchone()
        ports = json.loads(row[0]) if row else {"proxy_port": 0}
        if not isinstance(ports, dict):
            raise RuntimeError("无法读取 BYOK 的端口配置。")
        if ports.get("service_port") == 9182:
            return
        if ports.get("service_port"):
            raise RuntimeError(f"已有 BYOK 服务端口为 {ports['service_port']}。"
                               "请在 BYOK 系统设置中改为 9182，再退出并重新启动。")
        ports["service_port"] = 9182
        db.execute("INSERT OR REPLACE INTO service_settings VALUES ('network_ports', ?, ?)",
                   (json.dumps(ports), int(time.time() * 1000)))


def listener():
    # A port with no listener is normal on cold start. Filtering after enumeration
    # avoids Get-NetTCPConnection's no-match error for -LocalPort.
    query = (
        "$ErrorActionPreference = 'Stop'; "
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); "
        "$p = Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 9182; "
        "if ($p) { "
        "$path = (Get-Process -Id $p.OwningProcess).Path; "
        "if (!$path) { throw 'Cannot identify port owner' }; $path "
        "}; exit 0"
    )
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", query],
                                capture_output=True, check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("无法查询本机 9182 端口的监听进程，请检查 Windows 网络服务和访问权限。") from exc
    return result.stdout.decode("utf-8").strip()


def start_gateway():
    _, gateway = program_paths()
    if gateway == DEFAULT_GATEWAY and not gateway.exists():
        install_gateway()
    digest = check_gateway(gateway)
    owner = listener()
    if owner and Path(owner) != gateway:
        raise RuntimeError(f"9182 端口已被其他程序占用。\n{owner}")
    if not owner:
        bundled = Path(__file__).parent / gateway.name
        if gateway == DEFAULT_GATEWAY and digest in PREVIOUS_GATEWAY_HASHES and bundled.is_file():
            install_gateway(upgrade=True)
        prepare_gateway_port(GATEWAY_DB)
        env = os.environ.copy()
        env["GROK_BUILD_LAUNCHER"] = str(Path(__file__).resolve())
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        env["GROK_BUILD_PYTHON"] = str(pythonw if pythonw.is_file() else Path(sys.executable))
        env["NO_PROXY"] = "localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
        process = subprocess.Popen([gateway], cwd=gateway.parent, env=env)
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            time.sleep(0.5)
            owner = listener()
            if owner or process.poll() is not None:
                break
    if not owner or Path(owner) != gateway:
        raise RuntimeError("BYOK 网关未在 9182 端口启动。请检查端口占用、WebView2 运行时及网关路径。")
    request(LOCAL + "/healthz")


def load_models():
    start_gateway()
    models = request(MODELS)
    if not models:
        initial = initial_model()
        if initial:
            models = request(MODELS, {"models": [initial]})
    return models


def check_catalog(models):
    url = BACKEND + "/aiserver.v1.AiService/AvailableModels"
    query = Request(url, b"", headers={"Content-Type": "application/proto", "Connect-Protocol-Version": "1"})
    with OPENER.open(query, timeout=15) as response:
        catalog = response.read()
    missing = [model["display_name"] for model in models if model["model_hash"].encode() not in catalog]
    if missing:
        raise RuntimeError("网关返回的模型目录缺少 " + "、".join(missing))
    print("网关模型目录已包含全部已保存模型。", flush=True)


def check_session(models):
    state = desktop_state()
    if "running" not in state:
        print("桌面端未运行，已检查文件配置和网关目录。启动后可再次检查实际聊天进程。")
        return
    if "http1.1" not in state or "other" in state:
        raise RuntimeError("当前聊天进程未使用本地网关和 HTTP/1.1。请从文件菜单退出后重新启动。")
    print("聊天进程已连接本地后端，使用 HTTP/1.1。")
    cache = Path.home() / ".grok/build-desktop/model-catalog.json"
    if not cache.exists():
        print("尚未生成桌面模型缓存。")
        return
    data = cache.read_bytes()
    missing = [model["display_name"] for model in models if model["model_hash"].encode() not in data]
    if missing:
        raise RuntimeError("桌面模型缓存缺少 " + "、".join(missing) + "。请退出并重新启动 Grok Build。")
    print("桌面模型缓存包含全部已保存模型。")


def prepare_desktop(desktop):
    changes = pending_changes(desktop)
    state = desktop_state()
    if "running" in state and (changes or "http1.1" not in state or "other" in state):
        raise RuntimeError("请先从 Grok Build 的文件菜单选择退出，关闭所有 Cursor 窗口后再运行启动器。")
    if not changes:
        return
    from tkinter import messagebox
    paths = "\n".join(str(path) for path, _, _ in changes)
    approved = messagebox.askyesno(
        "配置 Grok Build 本地接入",
        f"准备备份并修改以下文件，连接 {BACKEND} 并使用 HTTP/1.1。\n\n{paths}\n\n"
        "用户级网络设置会影响同一配置下的 Cursor 窗口。是否继续？")
    if not approved:
        raise RuntimeError("已取消本地接入设置。")
    backup = apply_changes(changes)
    print(f"已完成本地接入。备份目录 {backup}", flush=True)


def validate_connection(model):
    url = urlsplit(model["base_url"])
    if (url.scheme not in ("http", "https") or not url.hostname or url.username
            or url.password or url.query or url.fragment or url.port == 0):
        raise ValueError("接口地址请填写 HTTP 或 HTTPS 的 Base URL，例如 https://example.com/v1")
    if not model.get("use_full_url") and url.path.endswith(("/responses", "/chat/completions", "/models")):
        raise ValueError("请填写基础地址，末尾去掉 /responses、/chat/completions 或 /models")
    if not model["api_key"].strip():
        raise ValueError("请填写 API Key")
    if any(c in model["api_key"] for c in ("\n", "\r")):
        raise ValueError("API Key 不能包含换行")


def discover_models(model):
    validate_connection(model)
    return request(MODELS + "/discover", model, timeout=25)["models"]


def save_model(model, previous=None):
    validate_connection(model)
    if not model["display_name"].strip() or not model["model_id"].strip():
        raise ValueError("请填写显示名和模型 ID")
    models = request(MODELS)
    if previous and previous not in models:
        raise ValueError("模型已被其他窗口修改，请重新打开设置")
    if any(item != previous and item["display_name"].casefold() == model["display_name"].casefold()
           for item in models):
        raise ValueError("该显示名已存在，请换一个名称")
    if previous:
        return request(MODELS + "/" + previous["model_hash"], model, method="PUT")
    return request(MODELS, {"models": [model]})[0]


def delete_model(model):
    if model not in request(MODELS):
        raise ValueError("模型已被其他窗口修改或删除，请重新打开设置。")
    request(MODELS + "/" + model["model_hash"], method="DELETE")
    return request(MODELS)


def test_model(model):
    try:
        result = request(f"{MODELS}/{model['model_hash']}/test/{uuid4()}", {}, timeout=55)
    except HTTPError as exc:
        if exc.code != 502:
            raise
        try:
            message = json.loads(exc.read(8192)).get("message", "")
        except (ValueError, AttributeError):
            raise exc
        match = re.search(r"OpenAI (?:Responses|Chat) (\d{3})\b", message)
        if not match:
            raise
        status = match.group(1)
        endpoint = model["openai_endpoint"]
        hint = ""
        if status == "404":
            hint = "请核对接口地址和协议。"
            if endpoint == "/v1/responses":
                hint += "如果服务支持 Chat Completions，请切换协议并保存后再试。"
        raise RuntimeError(f"模型服务的 {endpoint} 返回 HTTP {status}。{hint}") from exc
    if not result.get("output", "").strip():
        raise RuntimeError("模型测试没有返回文本")
    return result["duration_ms"]


def launch():
    desktop, _ = program_paths()
    prepare_desktop(desktop)
    subprocess.Popen([desktop, "--glass"], cwd=desktop.parent)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", action="store_true", help="Open model and program settings.")
    parser.add_argument("--check", action="store_true", help="Check the desktop, gateway and saved models.")
    args = parser.parse_args()
    if args.settings:
        from model_settings import open_settings
        if open_settings():
            launch()
        return
    print("正在检查本地网关…", flush=True)
    models = load_models()
    if not models:
        if args.check:
            raise RuntimeError("请先打开 Model-Settings.cmd 添加模型。")
        print("尚未配置模型，正在打开模型设置。", flush=True)
        from model_settings import open_settings
        if open_settings():
            launch()
        return
    desktop, _ = program_paths()
    if args.check:
        check_desktop(desktop)
        check_catalog(models)
        check_session(models)
        for model in models:
            print(f"正在测试 {model['display_name']}…", flush=True)
            print(f"模型测试成功，耗时 {test_model(model)} 毫秒。", flush=True)
        return
    print("已保存模型 " + ", ".join(model["display_name"] for model in models), flush=True)
    launch()


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        print(f"本地网关请求失败，HTTP {exc.code}。请检查模型和网关设置。", file=sys.stderr)
        sys.exit(1)
    except (OSError, URLError, RuntimeError, KeyError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"启动失败：{exc}\n双击 Model-Settings.cmd 可打开模型和程序路径设置。", file=sys.stderr)
        sys.exit(1)
