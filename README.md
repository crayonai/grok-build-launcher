# Grok Build Windows 启动器

通过本机 Cursor BYOK 网关，在 Grok Build 桌面版中使用自己的 OpenAI 兼容模型。支持 Responses 和 Chat Completions。

## 安装环境

- Windows 10 或 11 x64，安装 [Grok Build 桌面版](https://grok.com/product/download) 并登录。已验证版本为 3.36.4。建议选择 Windows (x64) (User)，方便当前用户写入安装目录。
- 安装 [Python 3.11 或更高版本](https://www.python.org/downloads/windows/)，包含 Tkinter 和 SQLite。启用 Python Launcher 或将 Python 加入 PATH。无需安装第三方 Python 库。
- 如果系统缺少 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/en-us/microsoft-edge/webview2/)，请安装 Evergreen x64 版本。
- 准备自己的 OpenAI 兼容接口地址、API Key 和模型 ID。

## 使用

1. 完整解压，退出 Grok Build 和 Cursor，双击 `Start-GrokBuild.cmd`。首次启动会校验并安装 Cursor BYOK 1.1.0。交付包带有网关程序，源码目录缺少程序时会从 [官方版本页](https://github.com/hainuoli/cursor-byok/releases/tag/v1.1.0) 下载并校验。
2. 模型列表为空时会自动打开设置。填写接口地址、密钥和协议，点击“获取模型”或手动输入模型 ID，保存并测试。点击“启动 Grok Build”。之后用 `Model-Settings.cmd` 修改配置。
3. 首次接入或桌面端更新后，启动器会提示需要修改的文件。确认后自动备份并配置本地地址和 HTTP/1.1。用户级网络设置也影响同一配置下的 Cursor 窗口。
4. 在 Grok Build 新建聊天，环境选择“这台电脑”，按显示名选择模型。详细步骤见[操作说明](GrokBuild-操作说明.html)。

使用交付包内的网关时，点击侧栏“模型设置”可直接打开配置窗口，关闭后会刷新模型数量。点击“使用教程”可在窗口内阅读本地 HTML。已有上游版网关的用户需先从托盘退出它，再运行交付包中的启动器，启动器会备份并更新网关程序。

启动器会读取 Windows 安装信息查找 Cursor。手动指定路径时，点击设置窗口右上角的“程序路径…”。配置保存在 `%LOCALAPPDATA%\GrokBuild-Magpie\launcher-paths.json`。也可以用 `.\Start-GrokBuild.cmd --settings` 打开设置。

## 自检和恢复

重启后设置窗口为空、端口被占用或换电脑时，请查看[异常排查](GrokBuild-操作说明.html#troubleshooting)。每台电脑都可以使用自己的本地端口 `9182`，模型配置需在新电脑上重新填写。

在 PowerShell 中运行 `.\Start-GrokBuild.cmd --check`。启动器检查网关、引擎、用户网络配置、模型目录和已启动的聊天进程，并逐个测试已保存的模型。每次测试都会发起实际推理请求。建议在桌面端启动完成后检查。

首次使用的网关会预设 `9182`。如果已经安装过 Cursor BYOK 且服务端口不同，请在其“系统设置”中改为 `9182`，从托盘退出后再运行启动器。

备份目录为 `%LOCALAPPDATA%\GrokBuild-Magpie\backups`。需要还原时，先退出桌面端，把备份中的 `engine.cjs` 和 `settings.json` 复制回各自原来的位置。引擎备份仅适用于同一个安装版本。

## 模型配置

设置窗口将模型保存在 Cursor BYOK 的本地数据库中。首次运行时，如果网关没有模型，且 `~/.grok/config.toml` 中有 `[model."magpie/group/deepseek"]`，启动器会导入该配置。其他用户可直接通过设置窗口添加模型。

网关数据库、密钥和程序包都存放在仓库外。独立 Grok CLI 使用自己的配置文件。

## 源码与维护

启动器源码和文档采用 [MIT 许可证](LICENSE)。`cursor-byok/` 中的网关及其依赖沿用各自的许可证和版权声明。

`cursor-byok/` 包含桌面前端、Rust 服务、协议定义、构建脚本和测试。它与启动器一起提交，普通 Git 克隆或下载源码 ZIP 即可取得完整源码。首次导入基于 `hainuoli/cursor-byok` 的提交 `1f84c61c0095e2ed7d50e9959923d14e1e520e0c`。保留原始 [MIT 许可](cursor-byok/LICENSE) 和 [第三方许可](cursor-byok/THIRD-PARTY-LICENSES.md)。

本地构建默认关闭上游自动更新。仓库内的 `cursor-byok/.github/` 保留原构建资料，GitHub Actions 只识别仓库根目录下的工作流。

在项目根目录使用 PowerShell，安装 Rust stable、Node.js 22 以上版本和 Tauri 2 Windows 构建依赖后运行以下命令。

```powershell
npm --prefix cursor-byok/apps/desktop ci
npm --prefix cursor-byok/apps/desktop run check
npm --prefix cursor-byok/apps/desktop run tauri:build -- --no-bundle
```

构建产物在 `cursor-byok/target/release/cursor-byok-desktop.exe`。退出本机网关后，将自编译程序放到上述安装目录，用 `Get-FileHash` 获取 SHA-256，并将 `start_grok.py` 中的 `GATEWAY_SHA256` 更新为该构建的哈希值。已有安装继续使用之前校验过的 1.1.0 程序。
