# CodexSwitch 打包教程

## 1. 安装依赖

在 PowerShell 里进入项目目录：

```powershell
cd E:\Temp\cswitch
```

安装 PyInstaller：

```powershell
python -m pip install --upgrade pyinstaller
```

## 2. 打包 exe

推荐直接使用当前仓库里的 `CodexSwitch.spec`：

```powershell
python -m PyInstaller --noconfirm --clean .\CodexSwitch.spec
```

也可以不用 spec，手动打包。注意 `--icon` 用于 exe 图标，两个 `--add-data` 用于让程序运行时也能加载窗口图标资源：

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed --name CodexSwitch --icon .\assets\CodexSwitch.ico --add-data ".\assets\CodexSwitch.ico;assets" --add-data ".\assets\CodexSwitch-32.png;assets" .\cswitch.py
```

打包完成后，exe 在：

```text
dist\CodexSwitch.exe
```

## 3. 生成安装程序

先确认已经安装 Inno Setup 6，然后执行：

```powershell
ISCC .\installer.iss
```

安装包输出在：

```text
installer\CodexSwitchSetup.exe
```

## 4. 持久化位置

程序添加的 URL、Key、名称、模型列表、配置文件夹路径会持久化保存，不会因为关闭程序丢失。

Windows 保存路径：

```text
%APPDATA%\CodexSwitch\profiles.json
```

程序启动时会自动读取这个文件；安装到新目录、升级 exe 或重新打开程序都不需要重新填写。

## 5. 图标

应用图标文件在：

```text
assets\CodexSwitch.ico
```

图标源 PNG 在：

```text
assets\CodexSwitch.png
```

如果要重新生成图标：

```powershell
python .\tools\generate_icon.py
```

## 6. 常见问题

如果 `ISCC installer.iss` 报语言文件找不到，说明 Inno Setup 目录里没有对应语言包。当前 `installer.iss` 已不依赖额外语言包，可以直接编译。

如果接口在 PowerShell 的 `curl` 能通，但程序测试失败，程序会自动用系统 `curl.exe` 兜底。Windows 10/11 默认自带 curl。
