# HandFont Studio

把手写字做成可以安装的字体，再用它排一页带公式的笔记。HandFont 从采集表中提取单字轮廓，估计笔宽、倾斜和字面比例，用通用笔画骨架补齐部分缺字。你也可以在离线试写台里逐字查看来源，换一种写法，或把排好的内容放到自己的纸张照片上。

**想先看看效果？** 运行 `python rebuild.py` 即可生成一个独立网页。演示的笔迹和底纸都由程序合成，无需提供照片、下载训练权重或配置模型服务。

## 快速开始

建议使用 64 位 Python 3.11 或 3.12。在项目根目录建立虚拟环境，以下命令适用于 Windows PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-demo.txt
python rebuild.py
```

macOS 和 Linux 用户可用 `python3 -m venv .venv` 建立环境，执行 `source .venv/bin/activate` 后运行相同的安装和构建命令。

用新版 Chrome 或 Edge 打开 **`dist/HandFont.html`**。网页内嵌演示字体和字样，打开后可以断网操作。`studio/index.html` 是构建模板。

1. 在「试写台」选择「从一加到十」，或自己输入 `一半是 $\frac{1}{2}$。`。用 `$$...$$` 让公式单独居中。
2. 从底部的数量统计查看每个字符来自采集样本、算法补写还是系统字体。系统回退字只用于预览，不会自动进入导出的字体。
3. 到「原稿字库」手写补字，或下载补字纸，写完后拍照导入。回到试写台，选择「实拍」检查书写区域，按需拖动四角。
4. 「导出图片」可保存含底纸的 PNG 或透明字层。「下载字体」可保存 OTF。刷新或关闭页面前，请下载草稿以保留修改。

默认演示使用 `common-1000` 字表。需要更大覆盖范围时可以运行 `python rebuild.py --charset common-3500`。每次构建都在临时目录生成演示数据，并重写目标 HTML。如需保留中间结果，可用 `python -m handfont demo --dir ../demo-project --cjk 80 --charset common-1000`，目标目录须为空或尚未创建。

## 制作自己的字体

建议把笔迹工程放在仓库外。以下示例使用同级目录 `../my-hand`。

```sh
python -m handfont init ../my-hand --name MyHand
python -m handfont template -p ../my-hand --cjk 100 --samples 2
```

打印 `../my-hand/template/template.pdf`，按格书写。拍照时保持纸张平整，让四角和页码标记都入镜。`scan` 按模板识别单元格，普通笔记照片需要先整理成模板样本。将下面的图片名替换为实际文件名，可以多次执行 `scan` 导入各页。

```sh
python -m handfont scan -p ../my-hand ../photos/01.jpg ../photos/02.jpg
python -m handfont status -p ../my-hand
python -m handfont fit -p ../my-hand
python -m handfont calibrate -p ../my-hand
python -m handfont build -p ../my-hand --charset common-1000
python studio/pack.py --project ../my-hand --out ../my-hand/Studio.html
```

- 导入全部页面并核对识别结果后再拟合。需要学习汉字部件形状和笔画粗细时，使用 `fit -p ../my-hand --components`。
- `calibrate` 读取数学校准页。若生成模板时加了 `--no-math`，或未填写校准页，可跳过这一步。
- 在 `../my-hand/build/` 获取含 OpenType MATH 表的 OTF。安装 Brotli 后也会生成 WOFF2。不同应用对 MATH 表和变体字形的支持程度不同。
- `../my-hand/Studio.html` 是个人试写台。修改样本后，请重新拟合、构建字体并打包网页。

## 从命令行排版

```sh
python -m handfont math -p ../my-hand '\frac{1}{2}+\sqrt{x}' -o ../my-hand/formula.png
python -m handfont compose -p ../my-hand ../paper.jpg ../note.txt -o ../my-hand/page.jpg
python -m handfont params list -p ../my-hand --prefix math.
```

正文文件使用 UTF-8 编码。排版器支持常用 LaTeX 数学语法，复杂宏包和自定义命令可能无法显示。算法补写会近似笔迹风格，实际字形仍需校对。弯曲纸张、强反光和模糊格线可能影响定位。

## 隐私与可选接口

常规采集、拟合、构建和试写均在本地完成。**个人版网页内嵌字体和单字切片，草稿也可能包含纸张照片。** 请将网页、草稿、模型、扫描件、缓存和导出的个人字体保存在私人目录。只使用有权处理的笔迹和图像。

- 如需本地图形界面，可安装 `gradio`，再运行 `python -m handfont ui -p ../my-hand`。
- Agent 默认关闭。启用远端接口后，工具结果、正文或图像可能发送至配置的服务。密钥通过环境变量 `HANDFONT_API_KEY` 读取。可以先使用 `mock` 提供方测试流程。
- 安装 `mcp` 后，可用 `python -m handfont mcp -p ../my-hand` 启动标准输入输出服务。仅将个人工程连接到可信客户端。

## 项目结构与验证

| 路径 | 内容 |
| --- | --- |
| `handfont/` | 模板、扫描、拟合、字形生成、公式排版与纸张合成 |
| `handfont/data/` | 通用汉字中线、部件、字频和 DejaVu 字体 |
| `studio/` | 浏览器试写台和单文件网页打包器 |
| `tests/` | 合成采集流程、模拟 Agent 和离线浏览器检查 |
| `docs/licenses/` | 第三方资源来源、校验值和许可原文 |

安装 `requirements-demo.txt` 并运行 `python rebuild.py` 后，可执行以下检查。最后一条命令使用已安装的 Chrome，也可以改用 `--channel msedge`。若使用 Playwright 自带的 Chromium，先运行 `python -m playwright install chromium`，再省略 `--channel chrome`。

```sh
python -m pytest -q
python tests/check_studio.py --channel chrome
```

仓库的 `.gitignore` 仅放行指定的源码目录、入口文件和公共资源。新增文档或资源时，请同时核对忽略规则与 `git status --short`。

## 第三方资源与许可

汉字中线与部件数据来自 Make Me a Hanzi，字频排序基于 jieba，拉丁字母及部分数学符号使用 DejaVu 字体。详见[第三方资源与许可](docs/licenses/README.md)及[来源清单](docs/licenses/sources.json)。分发修改后的数据或生成字体前，请核对适用许可中的署名、修改说明和再分发要求。

本仓库尚未为原创代码指定开源许可证。第三方资源各自适用原许可。
