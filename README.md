# X 互动分析 · Windows / macOS 本地版

面向单个 X 账号，在本机分析个人存档、点赞与回复记录。数据保存在本机 SQLite。与 X 公司无隶属关系。

## 安装与启动

从 GitHub 的 Code → Download ZIP 下载并完整解压，或使用 Git 克隆。请将项目放在有写权限的私人目录，避开公共共享目录和自动同步盘。首次安装需要联网。按系统选择 [macOS](#macos) 或 [Windows](#windows)。

### macOS

1. 从 [Python 官网](https://www.python.org/downloads/macos/) 安装 Python 3.12 的 macOS 64-bit universal2 安装包，适用于 Apple 芯片和 Intel Mac。安装后重新打开「终端」。
2. 在终端输入 `cd `（末尾留一个空格），将解压后含有 `macos.sh` 的文件夹拖进终端，按回车。后续命令都在这个目录运行。
3. 首次使用依次执行以下命令。第一行应显示 Python 3.12.x。安装脚本在项目内创建独立的 `.venv`，无需 sudo 或手动激活环境。

```bash
python3.12 --version
bash macos.sh install
bash macos.sh start
```

**以后启动**只需进入项目目录，运行 `bash macos.sh start`。保持终端窗口打开。退出时在该窗口按 Control+C，或在另一个终端进入同一目录后运行 `bash macos.sh stop`。

- 提示找不到 `python3.12` 时，确认已安装 3.12 并重开终端。提示找不到 `macos.sh` 时，用 `ls` 检查当前文件夹。
- 换电脑或移动项目后，如虚拟环境失效，请退出程序，仅将 `.venv` 移到别处，重新执行安装命令。保留 `local/`，其中有账号和数据库。
- 如需网页功能，将 Google Chrome 安装到「应用程序」。只分析存档无需安装 Chrome。

### Windows

在 Windows 11 上安装 64 位 Python 3.12。首次运行 `install.bat` 安装依赖，以后双击 `start.bat` 启动，运行 `stop.bat` 退出。

## 从个人存档开始

1. 首次启动时输入本人的 X 用户名，例如 @your_name，核对后输入 `YES`。无需提供密码。
2. 浏览器将打开 [本机看板](http://127.0.0.1:8765/)。若没有自动打开，点击链接或手动访问 `http://127.0.0.1:8765/`。同一时间只能运行一个实例。
3. 按 [X 官方说明](https://help.x.com/en/managing-your-account/how-to-download-your-x-archive) 下载自己的存档并解压。在「数据导入」粘贴包含 data 的存档根目录。保留原始 account.js 供核对，单独导入的名单或分卷也需要在同一目录保留此文件。只使用你本人从 X 下载的存档。
4. 从「社交关系图 → 我主动互动」开始。可以在「点赞分析 → 我赞别人」中使用「匹配存档作者」补齐部分作者。存档通常不含完整的收到的点赞人和回复，空白不代表没有互动。双向图只显示双方都存在点赞或回复记录的账号。

默认暂停采集。导入和离线分析不需要 X API、扩展或 Chrome 登录。程序读取受支持的账户、个人资料、帖子、点赞、关注者与关注列表文件，不导入私信。请预留导入与数据库快照所需的磁盘空间。

## 常用命令

| 操作 | macOS 终端 | Windows |
|---|---|---|
| 安装或更新依赖 | `bash macos.sh install` | `install.bat` |
| 启动看板 | `bash macos.sh start` | `start.bat` |
| 停止服务 | `bash macos.sh stop` | `stop.bat` |
| 检查数据库 | `bash macos.sh check` | `check.bat` |
| 创建本地快照 | `bash macos.sh backup` | `backup.bat` |
| 查看本机状态 | `bash macos.sh diagnose` | `diagnose.bat` |

## 联网功能和风险

- 可选 X API 读取会向 X 发送请求，可能产生费用。令牌仅在本次运行中使用。先查看本地缺口，在 X 开发者控制台核实价格和限额，确认后再启动。不要把令牌写入代码、配置或问题报告。
- [X 自动化规则](https://help.x.com/en/rules-and-policies/x-automation) 禁止通过非 API 方式自动操作网页，可能导致永久封号。建议使用存档和获准的官方 API。代码中保留了网页采集和真实关系操作，开启前自行核对适用规则和授权。取消关注和移除关注者会改变真实账号关系，数据库备份不能撤销操作。
- 浏览器功能需要 Chrome。源码目录 src/extension 是模板，生成的本地扩展目录为 local/app/extension。配对码来自本机看板系统设置，应视为秘密。扩展连接本机服务、读取支持的 X 页面并可能从 pbs.twimg.com 获取头像。通知及近期同步默认关闭，打开通知页可能标记已读。扩展状态与待同步数据保存在 Chrome 内，删除项目不会清除 Chrome 内的扩展数据。
- 仅在可信的个人设备使用。服务只监听本机 127.0.0.1:8765，不提供多用户身份验证。其他本机程序可能读取数据或触发操作。不要映射端口或做公网代理。

## 数据与升级

一个项目目录只绑定一个用户名。首次配置后生成 local/owner.txt 和 local/app，源码模板保留在 src。不要修改 owner.txt 切换账号。需要另一个账号时使用全新的目录，保持数据库、浏览器登录和扩展配置独立。配置后重新加载已安装的扩展。

local/ 包含账号、配对码、数据库、备份、日志、运行副本及专用浏览器登录配置。不要提交、分享或上传该目录。备份默认在 local/app/data/backups。升级前先备份并退出，更新源码时保留 local 目录。不要直接打包已经运行过的整个项目。导出文件、截图和错误报告需自行脱敏。

## 开发与本地测试

修改 src 目录的源文件。sources.txt 是运行文件列表。新增文件还需同步检查 .gitignore。源码中的 xlocal_owner 和 XLOCAL_OWNER 是启动时替换的账号占位符。启动脚本仅生成本地副本，不会将用户名写回源码。测试使用模拟资料和临时数据库。

macOS

    .venv/bin/python -X utf8 test_public.py
    .venv/bin/python -X utf8 -m unittest discover -s src/tests -t src

Windows

    .venv\Scripts\python -X utf8 test_public.py
    .venv\Scripts\python -X utf8 -m unittest discover -s src/tests -t src

## 许可证与隐私

本公开版代码采用 [MIT 许可证](LICENSE)。分发时请保留版权与许可声明。第三方依赖各自适用其许可证。许可证不覆盖用户存档、账号资料、登录凭据或第三方内容。

完整存档导入后会离线匹配点赞作者。采集页只展示常用任务，其他模式可从「更多任务」展开。账号备注仅保存在本机数据库，随本机备份保留，不包含在常规 CSV 和 JSON 导出中。认人以账号数字 ID 为准。
