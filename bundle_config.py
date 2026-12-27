"""Shared PyInstaller inputs for the two single-file Windows builds."""
from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules, get_package_paths

# Include only the graph and weights used by Pose(model_complexity=0).
modules = Path(get_package_paths("mediapipe")[1]) / "modules"
datas = [("assets", "assets")]
for file in ("pose_detection/pose_detection.tflite", "pose_landmark/pose_landmark_cpu.binarypb",
             "pose_landmark/pose_landmark_lite.tflite"):
    src = modules / file
    if not src.is_file():
        raise FileNotFoundError(f"缺少姿态模型文件：{src}。请先按README.md初始化Pose模型。")
    datas.append((str(src), f"mediapipe/modules/{src.parent.name}"))

binaries = collect_dynamic_libs("mediapipe") + collect_dynamic_libs("winrt")
# Bleak dynamically selects WinRT; namespace packages need explicit inclusion.
hiddenimports = collect_submodules("bleak.backends.winrt") + collect_submodules("winrt") + [
    "winrt.windows.devices.bluetooth",
    "winrt.windows.devices.bluetooth.advertisement",
    "winrt.windows.devices.bluetooth.genericattributeprofile",
    "winrt.windows.devices.enumeration",
    "winrt.windows.devices.radios",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.windows.storage.streams",
]
