# CodexSwitch

CodexSwitch 是一个用于快速切换 Codex 中转链接与 API 密钥的小工具。

它主要解决手动修改 `config.toml` 和 `auth.json` 过程繁琐、容易写错、也容易在来回切换时影响当前工作空间的问题。你可以把常用的中转地址、API Key 和模型配置保存成列表，需要切换时一键应用到 Codex 配置目录。

> 自用工具，仅作学习交流用途。请妥善保管自己的 API Key，不要将真实密钥提交到公开仓库。

## 功能

- 自动检测或手动选择 Codex 配置目录
- 保存多个中转地址与 API Key 配置
- 拉取模型列表并验证接口可用性
- 支持测试指定模型的聊天接口
- 一键写入 `config.toml` 与 `auth.json`
- 本地持久化保存配置列表，避免重复填写

## 使用

直接运行源码：

```powershell
python .\cswitch.py
```

打包为 Windows 可执行文件：

```powershell
python -m PyInstaller --noconfirm --clean .\CodexSwitch.spec
```

打包完成后，程序位于：

```text
dist\CodexSwitch.exe
```

更完整的打包与安装包生成说明见 [PACKAGING.md](./PACKAGING.md)。

## 数据保存

程序添加的 URL、Key、名称、模型列表和配置文件夹路径会保存在本机用户目录下：

```text
%APPDATA%\CodexSwitch\profiles.json
```

当前项目目录中的 `auth.json`、`config.toml` 等本地配置文件已被 `.gitignore` 过滤，避免误提交真实密钥或个人配置。

## 说明

本项目不会提供任何 API 服务或密钥，仅用于辅助管理本机 Codex 配置。请确保你使用的中转服务、API Key 和模型访问方式符合相关服务条款。
