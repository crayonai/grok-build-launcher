# Grok Build Windows 启动器

通过本机 Cursor BYOK 网关，在 Grok Build 桌面版中使用自己的 OpenAI 兼容模型。支持 Responses 和 Chat Completions。

## 使用

1. 双击 `Model-Settings.cmd`，选择已有模型或新增模型。填写接口基础地址、API Key、协议和模型 ID，保存后测试。
2. 双击 `Start-GrokBuild.cmd`，在 Grok Build 中选择刚才保存的显示名。
3. 如果模型列表没有更新，退出 Grok Build 后重新启动。详细步骤见[操作说明](GrokBuild-操作说明.html)。

在 PowerShell 中运行 `.\Start-GrokBuild.cmd --check` 可逐个测试已保存的模型。每次测试都会发起实际推理请求。

## 在另一台电脑上配置

- Windows 需安装 Python 3.11 或更新版本，包含 Tkinter，且 `python` 和 `pythonw` 都在 PATH 中。
- 下载 [Cursor BYOK 1.1.0 Windows 版](https://github.com/hainuoli/cursor-byok/releases/tag/v1.1.0)，将压缩包解压到 `%LOCALAPPDATA%\GrokBuild-Magpie\cursor-byok`。启动器会校验其中的 `cursor-byok-desktop.exe`。
- 将 Cursor BYOK 的本地服务端口设为 `9182`，重启服务后确认它监听 `127.0.0.1:9182`。若首次启动使用随机端口，可在本地服务的 `/__byok-api__/api/settings/ports` 读取设置，保留 `proxy_port`，将 `service_port` 改为 `9182` 后用 PUT 保存。
- 已验证的桌面环境是 Grok Build 3.35.11，安装在 `%ProgramFiles%\Cursor`。桌面端须已配置本地后端 `http://127.0.0.1:9182`。启动脚本会检查这个条件。全新安装需要先完成桌面端接入。

## 模型配置

设置窗口将模型保存在 Cursor BYOK 的本地数据库中。首次运行时，如果网关没有模型，且 `~/.grok/config.toml` 中有 `[model."magpie/group/deepseek"]`，启动器会导入该配置。其他用户可直接通过设置窗口添加模型。

网关数据库、密钥和程序包都存放在仓库外。独立 Grok CLI 使用自己的配置文件。
