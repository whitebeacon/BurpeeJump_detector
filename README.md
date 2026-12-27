# JUMPDET · PC端波比跳检测系统

用摄像头实时计数，或导入训练视频，逐次回看**哪一跳被计入、在第几秒完成**。程序在Windows本机运行，支持定次、定时和自由训练，可选连接蓝牙心率设备。

**[下载Windows版](https://github.com/whitebeacon/BurpeeJump_detector/releases/latest)** · [从源码启动](#从源码启动) · [计数原理、测试与打包](docs/development.md)

![JUMPDET训练中心：分解动作示范、画面来源和训练目标](docs/images/training.png)

## 先试一次，再开始训练

在[发布页](https://github.com/whitebeacon/BurpeeJump_detector/releases/latest)的 **Assets** 中下载一个EXE即可。两个版本都内置姿态模型，无需安装Python。

| 文件 | 适用场景 |
| --- | --- |
| **`Jumpdet-Windows-x64.exe`** | 推荐。摄像头训练、本地视频分析以及内置示例 |
| `Jumpdet-Camera-Windows-x64.exe` | 仅使用摄像头，直接选择设备和训练目标 |

第一次打开完整版，点击 **体验示例视频 → 开始分析**。短片从支撑动作的中途开始，只有后面一轮完成了全部四个阶段，因此报告应显示 **1次**。点击「动作明细」里的第一行，就能看到触发计数的画面。示例不写入训练历史。

| 训练时查看骨架与下一步提示 | 结束后按计数时间回看 |
| :---: | :---: |
| ![训练监测界面](docs/images/analysis.png) | ![示例训练报告](docs/images/report.png) |

## 训练和回看

- **摄像头训练**：固定机位，侧对镜头，保证单人全身入镜。进入预览检查画面，点击「开始训练」，3秒倒计时后开始。暂停会保留已完成次数，继续时从新动作开始。
- **统计整段视频**：选择「本地视频 → 自由」。预览停在首帧，开启「快速分析」可跳过播放等待，仍逐帧识别。定次和定时模式达到目标就结束，适合截取一组训练。
- **心率提醒**：在训练前点击「连接心率」，选择支持标准BLE心率服务的设备并设置提醒值。内置华为手环8为模拟设备，读数不参与心率统计；视频分析不采集心率。
- **训练记录**：按来源筛选，打开详情，重复上次训练或导出CSV。视频回看依赖原文件及路径；删除记录不会删除视频。

本地数据位于 `%LOCALAPPDATA%\Jumpdet`。程序保存训练摘要、计数时间、视频路径与帧号，不录制摄像头画面。「姿态可跟踪帧」表示关键点足够清晰的帧占比，不能用作计数准确率。

## 从源码启动

使用Windows x64、Python 3.11和PowerShell。以下命令从克隆仓库开始，无需激活虚拟环境。

```powershell
git clone https://github.com/whitebeacon/BurpeeJump_detector.git
cd BurpeeJump_detector
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt --index-url https://pypi.org/simple
& $py -c "import mediapipe as mp; mp.solutions.pose.Pose(model_complexity=0).close()"
& $py ui.py
```

首次初始化时，MediaPipe会按需下载Pose Lite权重。只用摄像头时运行 `& $py ui_camera.py`。开发者可继续阅读[项目结构、回归测试与Windows打包步骤](docs/development.md)。
