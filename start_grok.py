"""Start the local BYOK service and the installed Grok Build desktop on Windows."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4


GATEWAY = Path(os.environ["LOCALAPPDATA"]) / "GrokBuild-Magpie/cursor-byok/cursor-byok-desktop.exe"
GATEWAY_SHA256 = "d9624f9bad01d05af8b612e94d9237b65284594502bae992b1ef9b3ea8fc44d7"
DESKTOP = Path(os.environ["ProgramFiles"]) / "Cursor/Cursor.exe"
ENGINE = DESKTOP.parent / "resources/app/molten/dist/engine/engine.cjs"
LOCAL = "http://127.0.0.1:9182/__byok-api__"
MODELS = LOCAL + "/api/models"
OPENER = build_opener(ProxyHandler({}))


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
    if model["api_backend"] != "responses" or not model["api_key"].strip():
        raise RuntimeError("Check the Magpie model in ~/.grok/config.toml")
    return {
        "display_name": "Magpie DeepSeek", "group_name": "Magpie", "type": "openai",
        "base_url": model["base_url"].rstrip("/"), "api_key": model["api_key"], "model_id": model["model"],
        "tooltip_data": "Magpie / DeepSeek", "openai_endpoint": "/v1/responses",
        "context_window_tokens": model["context_window"],
    }


def listener():
    query = (
        "$p = Get-NetTCPConnection -State Listen -LocalPort 9182 -ErrorAction SilentlyContinue; "
        "if ($p) { (Get-Process -Id $p.OwningProcess -ErrorAction Stop).Path }; exit 0"
    )
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", query],
                            capture_output=True, check=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.decode("mbcs").strip()


def start_gateway():
    if not GATEWAY.is_file() or hashlib.sha256(GATEWAY.read_bytes()).hexdigest() != GATEWAY_SHA256:
        raise RuntimeError("The verified cursor-byok 1.1.0 executable is missing or has changed.")
    owner = listener()
    if not owner:
        env = os.environ.copy()
        env["NO_PROXY"] = "localhost,127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
        subprocess.Popen([GATEWAY], cwd=GATEWAY.parent, env=env)
        for _ in range(20):
            time.sleep(0.5)
            owner = listener()
            if owner:
                break
    if not owner or Path(owner) != GATEWAY:
        raise RuntimeError("Port 9182 is unavailable. Check the running gateway and its service port.")
    request(LOCAL + "/healthz")


def load_models():
    start_gateway()
    models = request(MODELS)
    if not models:
        initial = initial_model()
        if initial:
            models = request(MODELS, {"models": [initial]})
    return models


def validate_connection(model):
    url = urlsplit(model["base_url"])
    if (url.scheme not in ("http", "https") or not url.hostname or url.username
            or url.password or url.query or url.fragment or url.port == 0):
        raise ValueError("接口地址请填写 HTTP 或 HTTPS 的 Base URL，例如 https://example.com/v1")
    if url.path.endswith(("/responses", "/chat/completions", "/models")):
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


def test_model(model):
    result = request(f"{MODELS}/{model['model_hash']}/test/{uuid4()}", {}, timeout=55)
    if not result.get("output", "").strip():
        raise RuntimeError("模型测试没有返回文本")
    return result["duration_ms"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Test the local gateway without opening Grok Build.")
    args = parser.parse_args()
    if not args.check:
        if not DESKTOP.is_file() or not ENGINE.is_file():
            raise RuntimeError("Grok Build desktop was not found.")
        if not re.search(rb"MOLTEN_GLASS_BACKEND_URL\s*=\s*['\"]http://127\.0\.0\.1:9182['\"]",
                         ENGINE.read_bytes()[:4096]):
            raise RuntimeError("The installed Grok Build does not use the local endpoint on port 9182.")
    print("Checking local gateway...", flush=True)
    models = load_models()
    if not models:
        raise RuntimeError("Open Model-Settings.cmd to add a model first.")
    if args.check:
        for model in models:
            print(f"Testing {model['display_name']}...", flush=True)
            print(f"Model test passed ({test_model(model)} ms).", flush=True)
        return
    print("Models: " + ", ".join(model["display_name"] for model in models), flush=True)
    subprocess.Popen([DESKTOP, "--glass"], cwd=DESKTOP.parent)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        print(f"Request failed with HTTP {exc.code} at {exc.url.split('/api/')[0]}", file=sys.stderr)
        sys.exit(1)
    except (OSError, URLError, RuntimeError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Startup failed: {exc}", file=sys.stderr)
        sys.exit(1)
