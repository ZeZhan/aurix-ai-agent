# AURIX MCP Server

<p align="right"><a href="./README.md">English</a> | <b>简体中文</b></p>

为 AURIX AI 扩展提供项目创建、构建、烧录、示例导入和文档检索能力，
可在 Copilot Chat 中直接使用。

## 功能

| 工具 | 用途 |
|------|------|
| `ads_create_project` | 创建 AURIX 项目。解压和部署等耗时阶段每 15 秒报告一次进度；以工具最终返回的结果为准。 |
| `build_run` | 构建项目 |
| `flash_program` | 烧录固件 |
| `illd_provision` | 添加所需的 iLLD 源码 |
| `project_scan` | 查看项目结构、iLLD 版本和可用的板级引脚标签 |
| `examples_search` | 查找 AURIX 示例 |
| `examples_import` | 将示例导入工作区 |
| `examples_read_source` | 查看示例源码 |
| `documentation_search` | 检索 AURIX 文档并提供来源引用 |

### 每次刷写都需要确认

`flash_list_devices` 只读，不弹窗。`flash_program` 在本地 Windows 桌面逐次显示目标板、当前 ID、序列号（若有）、工程路径、镜像和校验设置。默认为「否」；取消、120 秒未确认、无交互桌面、检测失败或确认后目标变化均不写板。用户同意仅对本次操作有效，不能通过工具参数或自定义命令跳过。

纯 TriCore 工程仅在 ELF 唯一时自动选择，否则需指定工程内的镜像。生成的 TC4D7 TriCore + PPU 工程须省略 `image`；两份 HEX 都存在时才会一次性刷写。暂不支持局部更新、CDSP/SCR、批量或自动重试。当前不请求显式回读校验；工具报告编程成功不等于已校验或已经在板上运行。独立调试器扩展的下载不经过此工具。

## 使用

1. 安装 [AURIX AI 扩展](../aurix-ai-agent-extension/README.zh-CN.md)。
2. 打开项目，在 Configurator 中选择板卡并设置 AURIX IDE 路径。
3. 在 Copilot Chat 的 Agent 模式中启用 AURIX MCP 工具，然后直接描述需求。

例如：

- “查找适用于 TC375 Lite 的 LED 闪烁示例。”
- “构建当前项目。”
- “查看当前项目使用的 iLLD 版本。”

扩展会自动启动服务器，无需手动安装 Python 或配置运行环境。
查询板级引脚时，请提供具体板卡型号和硬件版本，并核对结果的来源及适用范围。

### 创建 TC4D7 TriCore + PPU 工程骨架

向 `ads_create_project` 传入 `{"device":"TC4D7","additionalArchitectures":["ppu"],"workspace":"C:\\work\\MyTc4d7App"}`。请使用新项目目录；已有的编辑器和 agent 配置可以保留。不传 `additionalArchitectures` 或传 `[]` 时，仍按原方式创建纯 TriCore 工程。

双目标工程识别 ACS 1.0.24 按设备拆分的 SimpleMain 模板，以及 ACS Limited 1.0.25 的平铺模板；链接脚本、TriCore GCC 和 ARC LLVM 均取自选中的安装。当前不支持 ADS 的 ARC/GNU 或 MetaWare 工程布局；选中这类安装会在部署前提示原因，无须重装 ADS。

所选 ACS 安装需要提供 TC4DA SimpleMain 模板、含 TC4Dx 和 ArcEV 的 iLLD 以及链接脚本。TriCore 代码放根目录，PPU 入口为 `PPU/Ppu_Main.c`；共享头文件放在 `PpuShared/SharedData/`，两个目标共用 `Libraries/` 和 `Configurations/`。目标组合记录在 `.aurix-ai/project-targets.json`。

调用 `build_run` 时只传 `workspace`。根目录的 Makefile 分别用 TriCore GCC 和所选 ACS 的 ARC LLVM 生成 `build/tricore/TC4D7_tricore.{elf,hex,map}` 和 `build/ppu/TC4D7_ppu.{elf,hex,map}`。两套编译器均使用本机安装，不随扩展分发。新加的应用 `.c` 文件放工程根目录（TriCore）或直接放在 `PPU/`；再次构建只更新受影响的产物。如果之前已生成没有 Makefile 的 PPU 骨架，用相同参数再调用一次 `ads_create_project` 即可补上，不替换源码。本阶段不合并烧录镜像，不创建 CDSP 或 SCR 目标。
