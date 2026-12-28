"""Manage the models stored by the local cursor-byok service."""

from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from pathlib import Path
import sqlite3
import subprocess
from tkinter import filedialog, messagebox, ttk
from urllib.error import HTTPError

from start_grok import (DEFAULT_GATEWAY, delete_model, discover_models, find_desktop, load_models,
                        program_paths, save_model, save_paths, test_model)


PROTOCOLS = {
    "OpenAI Responses": "/v1/responses",
    "OpenAI Chat Completions": "/v1/chat/completions",
}


class ModelSettings:
    def __init__(self, root):
        self.root = root
        root.title("Grok Build · 模型和程序设置")
        root.minsize(650, 510)
        root.option_add("*Font", "{Microsoft YaHei UI} 10")
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.models = []
        self.current = None
        self.status = tk.StringVar(value="正在准备本地网关，首次安装可能需要一些时间…")
        self.launch_requested = False
        self.fields = {name: tk.StringVar() for name in (
            "base_url", "api_key", "model_id", "display_name", "protocol", "context_window_tokens"
        )}
        frame = ttk.Frame(root, padding=22)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Grok Build 模型设置", font=("Microsoft YaHei UI", 16, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 16))
        self.paths = ttk.Button(frame, text="程序路径…", command=self.edit_paths)
        self.paths.grid(row=0, column=2, sticky="e", pady=(0, 16))
        self.selector = ttk.Combobox(frame, state="readonly")
        self.selector.bind("<<ComboboxSelected>>", self.select)
        self.new = ttk.Button(frame, text="新增模型", command=self.add)
        self.row(frame, 1, "已保存模型", self.selector, self.new)
        self.address = ttk.Entry(frame, textvariable=self.fields["base_url"])
        self.row(frame, 2, "接口地址", self.address)
        self.key = ttk.Entry(frame, textvariable=self.fields["api_key"], show="●")
        self.reveal = ttk.Button(frame, text="显示", command=self.toggle_key)
        self.row(frame, 3, "API Key", self.key, self.reveal)
        self.protocol = ttk.Combobox(frame, textvariable=self.fields["protocol"],
                                     values=list(PROTOCOLS), state="readonly")
        self.row(frame, 4, "接口协议", self.protocol)
        self.model_id = ttk.Combobox(frame, textvariable=self.fields["model_id"])
        self.fetch = ttk.Button(frame, text="获取模型", command=self.fetch_models)
        self.row(frame, 5, "模型 ID", self.model_id, self.fetch)
        self.label = ttk.Entry(frame, textvariable=self.fields["display_name"])
        self.context = ttk.Entry(frame, textvariable=self.fields["context_window_tokens"])
        self.row(frame, 6, "显示名", self.label)
        self.row(frame, 7, "上下文长度", self.context)
        ttk.Label(frame, text="接口地址填 Base URL，例如 https://example.com/v1。"
                             "\n请选择服务商支持的协议，保存后可测试或启动。",
                  foreground="#425a60").grid(row=8, column=0, columnspan=3, sticky="w", pady=10)
        actions = ttk.Frame(frame)
        actions.grid(row=9, column=0, columnspan=3, sticky="ew", pady=8)
        self.delete = ttk.Button(actions, text="删除模型", command=self.delete_selected)
        self.delete.pack(side="left")
        self.delete.state(["disabled"])
        self.launch = ttk.Button(actions, text="启动 Grok Build", command=self.launch_desktop)
        self.launch.pack(side="right")
        self.save = ttk.Button(actions, text="保存", command=self.save_changes)
        self.save.pack(side="right", padx=(0, 10))
        self.test = ttk.Button(actions, text="测试已保存模型", command=self.test_saved)
        self.test.pack(side="right", padx=(0, 10))
        ttk.Label(frame, textvariable=self.status, foreground="#14634c", wraplength=560).grid(
            row=10, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.buttons = (self.new, self.fetch, self.save, self.test, self.selector, self.address,
                        self.key, self.reveal, self.protocol, self.model_id, self.label, self.context, self.paths,
                        self.launch, self.delete)
        self.gateway_loaded = False
        self.run(load_models, self.loaded)

    def edit_paths(self):
        dialog = tk.Toplevel(self.root, padx=18, pady=10)
        dialog.title("程序路径")
        dialog.transient(self.root)
        dialog.columnconfigure(1, weight=1)
        try:
            desktop, gateway = program_paths()
        except (RuntimeError, OSError):
            desktop, gateway = find_desktop(), DEFAULT_GATEWAY
        fields = []
        for index, (label, path) in enumerate((("Cursor.exe", desktop), ("BYOK 网关", gateway))):
            field = tk.StringVar(value=str(path))
            fields.append(field)
            entry = ttk.Entry(dialog, textvariable=field, width=65)

            def browse(variable=field, filename=path.name):
                selected = filedialog.askopenfilename(
                    parent=dialog, initialdir=Path(variable.get()).parent,
                    filetypes=[(filename, filename), ("应用程序", "*.exe")])
                if selected:
                    variable.set(selected)

            self.row(dialog, index, label, entry, ttk.Button(dialog, text="浏览…", command=browse))

        def save():
            try:
                new_desktop, new_gateway = (Path(field.get().strip().strip('"')) for field in fields)
                save_paths(new_desktop, new_gateway)
            except (OSError, RuntimeError) as exc:
                messagebox.showerror("无法保存路径", str(exc), parent=dialog)
                return
            dialog.destroy()
            if self.gateway_loaded and new_gateway == gateway:
                self.status.set("已保存程序路径。")
                return
            self.status.set("已保存路径，正在读取本地网关…")
            self.run(load_models, self.loaded)

        ttk.Button(dialog, text="保存路径", command=save).grid(row=2, column=2, pady=12)
        dialog.grab_set()

    def row(self, frame, index, title, widget, action=None):
        ttk.Label(frame, text=title).grid(row=index, column=0, sticky="w", padx=(0, 14), pady=6)
        widget.grid(row=index, column=1, columnspan=1 if action else 2, sticky="ew", pady=6)
        if action:
            action.grid(row=index, column=2, sticky="ew", padx=(10, 0))

    def run(self, action, done):
        for button in self.buttons:
            button.state(["disabled"])
        future = self.worker.submit(action)

        def finish():
            if not future.done():
                self.root.after(80, finish)
                return
            for button in self.buttons:
                button.state(["!disabled"])
            if self.current is None:
                self.delete.state(["disabled"])
            try:
                done(future.result())
            except HTTPError as exc:
                self.status.set(f"请求失败（HTTP {exc.code}）。请检查地址、密钥和接口协议。")
            except (ValueError, RuntimeError) as exc:
                self.status.set(str(exc))
            except (OSError, KeyError, sqlite3.Error, subprocess.SubprocessError):
                self.status.set("连接失败。请检查本机网关和接口地址，然后重试。")

        self.root.after(80, finish)

    def loaded(self, models):
        self.gateway_loaded = True
        self.models = [model for model in models if model["type"] == "openai"]
        self.selector["values"] = [model["display_name"] for model in self.models]
        if self.models:
            self.selector.current(0)
            self.select()
        else:
            self.add()

    def select(self, _event=None):
        if self.selector.current() < 0:
            return
        self.current = self.models[self.selector.current()]
        self.delete.state(["!disabled"])
        self.model_id["values"] = []
        for name, field in self.fields.items():
            field.set(self.current.get(name) or "")
        self.fields["protocol"].set(next(label for label, path in PROTOCOLS.items()
                                         if path == self.current["openai_endpoint"]))
        self.key.configure(show="●")
        self.reveal.configure(text="显示")
        self.status.set("已加载 " + self.current["display_name"])

    def add(self):
        self.current = None
        self.delete.state(["disabled"])
        self.selector.set("")
        self.model_id["values"] = []
        for field in self.fields.values():
            field.set("")
        self.fields["protocol"].set("OpenAI Chat Completions")
        self.key.configure(show="●")
        self.reveal.configure(text="显示")
        self.status.set("新增模型时，请填写对应接口的密钥。上下文长度可留空。")
        self.address.focus_set()

    def toggle_key(self):
        hidden = bool(self.key.cget("show"))
        self.key.configure(show="" if hidden else "●")
        self.reveal.configure(text="隐藏" if hidden else "显示")

    def connection(self):
        return {"type": "openai", "base_url": self.fields["base_url"].get().strip().rstrip("/"),
                "api_key": self.fields["api_key"].get().strip()}

    def fetch_models(self):
        connection = self.connection()
        self.status.set("正在获取模型列表…")

        def show(ids):
            self.model_id["values"] = ids
            if ids and not self.model_id.get():
                self.model_id.current(0)
            self.status.set(f"已获取 {len(ids)} 个模型。可在模型 ID 下拉框选择，也可手动输入。")

        self.run(lambda: discover_models(connection), show)

    def draft(self):
        context = self.fields["context_window_tokens"].get().strip()
        if context and (not context.isdecimal() or int(context) <= 0):
            raise ValueError("上下文长度请填写正整数或留空")
        model = dict(self.current or {})
        model.update(self.connection(), model_id=self.model_id.get().strip(),
                     display_name=self.fields["display_name"].get().strip(),
                     openai_endpoint=PROTOCOLS[self.fields["protocol"].get()],
                     context_window_tokens=int(context) if context else None)
        if not self.current:
            model["use_full_url"] = False
            model["display_name"] = model["display_name"] or model["model_id"]
            model["tooltip_data"] = model["display_name"]
            model["sort_order"] = len(self.models)
        return model

    def save_changes(self):
        try:
            model = self.draft()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        previous = self.current
        self.status.set("正在保存…")

        def saved(result):
            index = self.models.index(previous) if previous else len(self.models)
            if previous:
                self.models[index] = result
            else:
                self.models.append(result)
            self.selector["values"] = [entry["display_name"] for entry in self.models]
            self.selector.current(index)
            self.select()
            self.status.set("已保存。请测试模型或启动 Grok Build。")

        self.run(lambda: save_model(model, previous), saved)

    def delete_selected(self):
        model = self.current
        if model is None:
            return
        if not messagebox.askyesno(
            "删除模型",
            f"确定删除已保存的模型 {model['display_name']}？\n模型 ID 为 {model['model_id']}。\n\n"
            "删除后需要重新添加才能使用。未保存的编辑也会丢失。",
            parent=self.root, default=messagebox.NO,
        ):
            return
        self.status.set("正在删除模型…")

        def deleted(models):
            self.loaded(models)
            self.status.set("已删除。请完全退出 Grok Build 和 IDE，再用启动器刷新模型列表。")

        self.run(lambda: delete_model(model), deleted)

    def saved_model(self):
        try:
            draft = self.draft()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        if self.current != draft:
            self.status.set("请先保存模型。")
            return
        return self.current

    def launch_desktop(self):
        if self.saved_model():
            self.launch_requested = True
            self.root.destroy()

    def test_saved(self):
        model = self.saved_model()
        if not model:
            return
        self.status.set("正在发送测试请求…")
        self.run(lambda: test_model(model), lambda ms: self.status.set(f"测试成功，耗时 {ms} 毫秒。"))


def open_settings():
    window = tk.Tk()
    settings = ModelSettings(window)
    window.mainloop()
    return settings.launch_requested


if __name__ == "__main__":
    if open_settings():
        from start_grok import launch
        launch()
