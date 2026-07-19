"""
波比跳运动检测系统 — 摄像头直连版
- 主页：模式选择、心率设备连接、动作说明、波比跳动画
- 锻炼页：视频预览、实时计数/计时、心率监控、姿态识别
- 结果页：锻炼数据总结
- 直接调用摄像头，无需选择数据来源
"""

import sys
import os
import math
import struct
import asyncio
import winsound

import cv2
from PyQt5 import QtCore
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QLabel, QPushButton, QTextEdit,
    QWidget, QVBoxLayout, QHBoxLayout, QFrame, QGroupBox, QSizePolicy,
    QListWidget, QListWidgetItem, QStackedWidget,
    QSpinBox, QRadioButton, QButtonGroup, QMessageBox,
)
from PyQt5.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt5.QtGui import (
    QImage, QPixmap, QFont, QPainter, QColor, QLinearGradient, QPen, QBrush,
    QMovie,
)

from algorithm import VideoThread

# ======================== BLE 常量 ========================
HEART_RATE_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

from bleak import BleakScanner, BleakClient

# ======================== GIF 动图路径 ========================
_GIF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_BURPEE_GIF_PATH = os.path.join(_GIF_DIR, "burpee_demo.gif")


def _load_gif_movie(label: QLabel, gif_path: str, scaled_size=None) -> QMovie | None:
    """加载 GIF 动图到 QLabel，返回 QMovie 对象（需保持引用防止被回收）"""
    if not os.path.exists(gif_path):
        label.setText(f"📁 请将 GIF 文件放置到:\n{gif_path}")
        label.setStyleSheet("color: #64748B; font-size: 12px; background-color: #0F172A;"
                           "border-radius: 14px; padding: 20px;")
        label.setAlignment(Qt.AlignCenter)
        return None
    movie = QMovie(gif_path)
    if scaled_size:
        movie.setScaledSize(scaled_size)
    label.setMovie(movie)
    label.setAlignment(Qt.AlignCenter)
    movie.start()
    return movie


# ======================== BLE 心率工作线程 ========================
class BLEHeartRateWorker(QThread):
    """在独立线程中运行 asyncio 事件循环，处理 BLE 扫描/连接/心率通知"""
    device_discovered = pyqtSignal(str, str, int)     # name, address, rssi
    scan_finished = pyqtSignal()
    device_connected = pyqtSignal(str, str)            # address, name
    device_disconnected = pyqtSignal(str)              # address
    heart_rate_received = pyqtSignal(int)              # bpm
    connection_error = pyqtSignal(str)
    status_update = pyqtSignal(str)
    hr_device_ready = pyqtSignal(bool)                 # True=已连接, False=未连接

    def __init__(self):
        super().__init__()
        self._loop = None
        self._client: BleakClient | None = None
        self._scanning = False
        self._running = True

    # ---- 公开命令 ----
    def scan_devices(self, duration: float = 8.0):
        self._scanning = True
        asyncio.run_coroutine_threadsafe(self._scan(duration), self._loop)

    def connect_device(self, address: str):
        asyncio.run_coroutine_threadsafe(self._connect(address), self._loop)

    def disconnect_device(self):
        asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)

    # ---- asyncio 协程 ----
    async def _scan(self, duration: float):
        self.status_update.emit("正在扫描心率设备...")
        try:
            def detection_callback(device, advertisement_data):
                if not self._scanning or not device.name:
                    return
                has_hr = False
                if advertisement_data.service_uuids:
                    has_hr = any(
                        HEART_RATE_SERVICE_UUID.lower() in str(uuid).lower()
                        for uuid in advertisement_data.service_uuids
                    )
                name_lower = device.name.lower()
                is_hr_name = any(
                    kw in name_lower
                    for kw in ['hr', 'heart', '心率', 'polar', 'wahoo', 'garmin',
                               'fitbit', 'whoop', 'magene', '迈金', 'decathlon',
                               'chest', 'arm', 'band', 'coospo', '迈欧', '华为']
                )
                if has_hr or is_hr_name:
                    rssi = advertisement_data.rssi or -100
                    self.device_discovered.emit(device.name, device.address, rssi)

            async with BleakScanner(detection_callback) as scanner:
                await asyncio.sleep(duration)
            self.scan_finished.emit()
            self.status_update.emit("扫描完成 — 请在列表中选择设备连接")
        except Exception as e:
            self.connection_error.emit(f"扫描失败: {e}")
            self.status_update.emit("扫描出错")
        finally:
            self._scanning = False

    async def _connect(self, address: str):
        await self._disconnect()
        self.status_update.emit(f"正在连接 {address} ...")
        try:
            self._client = BleakClient(
                address, disconnected_callback=self._on_disconnected, timeout=15.0)
            await self._client.connect()
            if not self._client.is_connected:
                self.connection_error.emit("连接失败: 无法建立连接")
                self.status_update.emit("连接失败")
                return
            name = self._client.address
            self.device_connected.emit(address, name)
            self.hr_device_ready.emit(True)
            self.status_update.emit(f"已连接: {name}")
            await self._client.start_notify(
                HEART_RATE_MEASUREMENT_UUID, self._hr_notification_handler)
        except asyncio.TimeoutError:
            self.connection_error.emit("连接超时 — 请靠近设备后重试")
            self.status_update.emit("连接超时")
            await self._disconnect()
        except Exception as e:
            self.connection_error.emit(f"连接失败: {e}")
            self.status_update.emit("连接出错")
            await self._disconnect()

    async def _disconnect(self):
        if self._client and self._client.is_connected:
            try:
                await self._client.stop_notify(HEART_RATE_MEASUREMENT_UUID)
            except Exception:
                pass
            try:
                await self._client.disconnect()
            except Exception:
                pass
        if self._client:
            addr = self._client.address or ""
            self._client = None
            import algorithm
            algorithm.heart_rate = None
            self.device_disconnected.emit(addr)
            self.hr_device_ready.emit(False)
            self.status_update.emit("已断开连接")

    def _hr_notification_handler(self, sender_handle, data):
        if len(data) < 2:
            return
        flags = data[0]
        if flags & 0x01 == 0:
            hr_value = data[1]
        else:
            hr_value = struct.unpack_from("<H", data, 1)[0]
        if hr_value > 0:
            import algorithm
            algorithm.heart_rate = hr_value
            self.heart_rate_received.emit(hr_value)

    def _on_disconnected(self, client):
        addr = client.address or ""
        self._client = None
        import algorithm
        algorithm.heart_rate = None
        self.device_disconnected.emit(addr)
        self.hr_device_ready.emit(False)
        self.status_update.emit("设备已断开 (远程)")

    # ---- 线程生命周期 ----
    def run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.call_later(0.2, self._check_stop)
        try:
            self._loop.run_forever()
        finally:
            if self._client and self._client.is_connected:
                asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            self._loop.run_until_complete(
                asyncio.gather(*pending, return_exceptions=True))
            self._loop.close()

    def _check_stop(self):
        if not self._running:
            self._loop.stop()
        else:
            self._loop.call_later(0.2, self._check_stop)

    def stop(self):
        self._running = False
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
        self.wait(3000)


# ======================== 流动霓虹背景 ========================
class FluidBackground(QWidget):
    """流动渐变霓虹背景"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0.0

    def set_phase(self, phase):
        self._phase = phase
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        p = self._phase
        w, h = self.width(), self.height()
        grad = QLinearGradient(
            w * (0.2 + 0.3 * math.sin(p * 0.35)),
            h * (0.1 + 0.3 * math.cos(p * 0.4)),
            w * (0.8 + 0.2 * math.cos(p * 0.5)),
            h * (0.9 + 0.1 * math.sin(p * 0.3)),
        )
        grad.setColorAt(0.0, QColor(8, 8, 35))
        grad.setColorAt(0.25, QColor(15, 10, 45))
        grad.setColorAt(0.5, QColor(10, 8, 50))
        grad.setColorAt(0.75, QColor(18, 6, 38))
        grad.setColorAt(1.0, QColor(8, 8, 35))
        painter.fillRect(self.rect(), grad)


# ======================== 流动霓虹边框容器 ========================
class FluidFrame(QFrame):
    """带流动霓虹边框的视频容器"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0.0

    def set_phase(self, phase):
        self._phase = phase
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        p = self._phase
        w, h = self.width(), self.height()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#101827"))
        painter.drawRoundedRect(self.rect(), 18, 18)
        grad = QLinearGradient(
            0, h * (0.2 + 0.4 * math.sin(p * 0.5)),
            w, h * (0.6 + 0.4 * math.cos(p * 0.45)),
        )
        grad.setColorAt(0.0, QColor(99, 102, 241, 30))
        grad.setColorAt(0.25, QColor(139, 92, 246, 80))
        grad.setColorAt(0.5, QColor(59, 130, 246, 120))
        grad.setColorAt(0.75, QColor(139, 92, 246, 80))
        grad.setColorAt(1.0, QColor(99, 102, 241, 30))
        pen = QPen(grad, 1.5)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 18, 18)


# ======================== 主页 ========================
class HomePage(QWidget):
    """主页：模式选择 + 心率设备 + 动作说明（摄像头直连，无需选择数据来源）"""
    start_exercise = pyqtSignal(dict)  # 传递锻炼配置

    def __init__(self, hr_worker: BLEHeartRateWorker, parent=None):
        super().__init__(parent)
        self._hr_worker = hr_worker
        self._hr_connected = False
        self._selected_hr_address: str | None = None
        self._selected_hr_name: str | None = None
        self.init_ui()
        self._connect_hr_signals()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # ---- 标题 ----
        title = QLabel("🏋️ 智能波比跳训练计数与运动健康提醒装置")
        title.setFont(QFont("微软雅黑", 24, QFont.Bold))
        title.setStyleSheet("color: #E2E8F0;")
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        sub = QLabel("标准波比跳运动检测 · 实时心率监控 · 智能计数")
        sub.setFont(QFont("微软雅黑", 11))
        sub.setStyleSheet("color: #94A3B8;")
        sub.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(sub)

        # ---- 内容区 ----
        content = QHBoxLayout()
        content.setSpacing(16)

        # ==== 左侧：演示动画 + 模式 ====
        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        # 波比跳演示 GIF 动图
        demo_group = QGroupBox("🎬 标准波比跳演示")
        demo_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        demo_group.setStyleSheet(self._group_style())
        demo_layout = QVBoxLayout(demo_group)
        self._demo_gif_label = QLabel()
        self._demo_gif_label.setMinimumHeight(260)
        self._demo_gif_label.setStyleSheet(
            "background-color: #0F172A; border-radius: 14px;")
        self._demo_gif_movie = _load_gif_movie(self._demo_gif_label, _BURPEE_GIF_PATH)
        demo_layout.addWidget(self._demo_gif_label)
        left_col.addWidget(demo_group)

        # 锻炼模式
        mode_group = QGroupBox("🎯 锻炼模式")
        mode_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        mode_group.setStyleSheet(self._group_style())
        mode_layout = QVBoxLayout(mode_group)
        mode_layout.setSpacing(10)

        # 定数模式
        count_row = QHBoxLayout()
        self._count_radio = QRadioButton("定数锻炼")
        self._count_radio.setFont(QFont("微软雅黑", 11))
        self._count_radio.setStyleSheet("color: #E2E8F0;")
        self._count_radio.setChecked(True)
        self._count_spin = QSpinBox()
        self._count_spin.setRange(1, 100)
        self._count_spin.setValue(10)
        self._count_spin.setSuffix(" 次")
        self._count_spin.setFont(QFont("微软雅黑", 11))
        self._count_spin.setStyleSheet(self._spin_style())
        self._count_spin.setFixedWidth(100)
        count_row.addWidget(self._count_radio)
        count_row.addStretch()
        count_row.addWidget(QLabel("目标:"))
        count_row.addWidget(self._count_spin)
        mode_layout.addLayout(count_row)

        # 定时模式
        time_row = QHBoxLayout()
        self._time_radio = QRadioButton("定时锻炼")
        self._time_radio.setFont(QFont("微软雅黑", 11))
        self._time_radio.setStyleSheet("color: #E2E8F0;")
        self._time_spin = QSpinBox()
        self._time_spin.setRange(1, 60)
        self._time_spin.setValue(5)
        self._time_spin.setSuffix(" 分钟")
        self._time_spin.setFont(QFont("微软雅黑", 11))
        self._time_spin.setStyleSheet(self._spin_style())
        self._time_spin.setFixedWidth(100)
        time_row.addWidget(self._time_radio)
        time_row.addStretch()
        time_row.addWidget(QLabel("目标:"))
        time_row.addWidget(self._time_spin)
        mode_layout.addLayout(time_row)

        # 模式互斥
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self._count_radio, 0)
        self._mode_group.addButton(self._time_radio, 1)

        left_col.addWidget(mode_group)

        content.addLayout(left_col, 5)

        # ==== 右侧：心率设备 + 动作说明 ====
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        # 心率设备
        hr_group = QGroupBox("📡 心率设备 (可选)")
        hr_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        hr_group.setStyleSheet(self._group_style())
        hr_layout = QVBoxLayout(hr_group)
        hr_layout.setSpacing(8)

        self._hr_scan_btn = QPushButton("🔍 扫描心率设备")
        self._hr_scan_btn.setFont(QFont("微软雅黑", 11, QFont.DemiBold))
        self._hr_scan_btn.setStyleSheet(self._btn_style("#059669", "#10B981", "#047857"))
        self._hr_scan_btn.clicked.connect(self._hr_scan)
        hr_layout.addWidget(self._hr_scan_btn)

        self._hr_list = QListWidget()
        self._hr_list.setFont(QFont("微软雅黑", 9))
        self._hr_list.setMaximumHeight(140)
        self._hr_list.setStyleSheet("""
            QListWidget {
                background-color: #0F172A;
                border: 1px solid #334155;
                border-radius: 10px;
                color: #CBD5E1;
                padding: 4px;
                outline: none;
            }
            QListWidget::item {
                padding: 8px 10px;
                border-radius: 5px;
                margin: 1px 0;
            }
            QListWidget::item:selected {
                background-color: #3730A3;
                color: #E2E8F0;
            }
            QListWidget::item:hover {
                background-color: #1E293B;
            }
        """)
        hr_layout.addWidget(self._hr_list)

        hr_btn_row = QHBoxLayout()
        hr_btn_row.setSpacing(8)
        self._hr_connect_btn = QPushButton("🔗 连接")
        self._hr_connect_btn.setFont(QFont("微软雅黑", 10))
        self._hr_connect_btn.setStyleSheet(self._btn_style("#4F46E5", "#6366F1", "#3730A3"))
        self._hr_connect_btn.clicked.connect(self._hr_connect_selected)
        self._hr_connect_btn.setEnabled(False)

        self._hr_disconnect_btn = QPushButton("🔌 断开")
        self._hr_disconnect_btn.setFont(QFont("微软雅黑", 10))
        self._hr_disconnect_btn.setStyleSheet(
            self._btn_style("#DC2626", "#EF4444", "#B91C1C"))
        self._hr_disconnect_btn.clicked.connect(self._hr_disconnect)
        self._hr_disconnect_btn.setEnabled(False)

        hr_btn_row.addWidget(self._hr_connect_btn)
        hr_btn_row.addWidget(self._hr_disconnect_btn)
        hr_layout.addLayout(hr_btn_row)

        self._hr_status = QLabel("未连接心率设备")
        self._hr_status.setFont(QFont("微软雅黑", 10))
        self._hr_status.setStyleSheet("color: #94A3B8; padding: 4px 0;")
        self._hr_status.setAlignment(Qt.AlignCenter)
        hr_layout.addWidget(self._hr_status)

        right_col.addWidget(hr_group)

        # 动作说明
        guide_group = QGroupBox("📋 动作说明")
        guide_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        guide_group.setStyleSheet(self._group_style())
        guide_layout = QVBoxLayout(guide_group)

        steps = [
            ("1", "站立姿态", "双脚与肩同宽，双臂自然下垂，目视前方"),
            ("2", "下蹲撑地", "屈膝下蹲，双手撑于地面，手掌位于肩部正下方"),
            ("3", "后跳俯卧撑", "双脚向后跳至俯卧撑起始姿态，身体从头到脚呈直线"),
            ("4", "俯卧撑下压", "屈肘降低身体，胸部贴近地面，保持身体平直"),
            ("5", "回跳蹲姿", "双臂推地，双脚向前跳回收至蹲姿"),
            ("6", "垂直跳起", "从蹲姿爆发跳起，双手向上伸直过头顶，落地缓冲"),
        ]
        for num, title_text, desc in steps:
            row = QHBoxLayout()
            row.setSpacing(6)
            badge = QLabel(num)
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignCenter)
            badge.setFont(QFont("微软雅黑", 9, QFont.Bold))
            badge.setStyleSheet(
                "background-color: #4F46E5; color: white; border-radius: 11px;")
            row.addWidget(badge)

            text = QLabel(f"<b style='color:#E2E8F0;'>{title_text}</b>"
                         f"<span style='color:#94A3B8;'> — {desc}</span>")
            text.setFont(QFont("微软雅黑", 9))
            text.setWordWrap(True)
            row.addWidget(text, 1)
            guide_layout.addLayout(row)

        right_col.addWidget(guide_group)

        content.addLayout(right_col, 4)
        main_layout.addLayout(content)

        # ---- 开始按钮 ----
        self._start_btn = QPushButton("▶ 开始锻炼")
        self._start_btn.setFont(QFont("微软雅黑", 16, QFont.Bold))
        self._start_btn.setStyleSheet("""
            QPushButton {
                background-color: #4F46E5; color: white; border: none;
                padding: 16px 48px; border-radius: 14px;
            }
            QPushButton:hover { background-color: #6366F1; }
            QPushButton:pressed { background-color: #3730A3; }
            QPushButton:disabled {
                background-color: #475569; color: #94A3B8;
            }
        """)
        self._start_btn.clicked.connect(self._on_start)
        main_layout.addWidget(self._start_btn, alignment=Qt.AlignCenter)

    def _connect_hr_signals(self):
        self._hr_worker.device_discovered.connect(self._on_hr_discovered)
        self._hr_worker.scan_finished.connect(self._on_hr_scan_finished)
        self._hr_worker.device_connected.connect(self._on_hr_connected)
        self._hr_worker.device_disconnected.connect(self._on_hr_disconnected)
        self._hr_worker.connection_error.connect(self._on_hr_error)
        self._hr_worker.hr_device_ready.connect(self._on_hr_ready)

    # ---- 心率设备 ----
    def _hr_scan(self):
        self._hr_list.clear()
        self._hr_scan_btn.setEnabled(False)
        self._hr_connect_btn.setEnabled(False)
        self._hr_status.setText("正在扫描...")
        self._hr_worker.scan_devices()

    def _on_hr_discovered(self, name, address, rssi):
        for i in range(self._hr_list.count()):
            item = self._hr_list.item(i)
            if item.data(Qt.UserRole) == address:
                return
        item = QListWidgetItem(f"{name}  [{rssi} dBm]")
        item.setData(Qt.UserRole, address)
        item.setToolTip(f"名称: {name}\n地址: {address}\n信号: {rssi} dBm")
        self._hr_list.addItem(item)
        if self._hr_list.count() == 1:
            self._hr_list.setCurrentRow(0)
            self._hr_connect_btn.setEnabled(True)

    def _on_hr_scan_finished(self):
        self._hr_scan_btn.setEnabled(True)
        if self._hr_list.count() > 0:
            self._hr_connect_btn.setEnabled(True)
            self._hr_status.setText("扫描完成 — 请选择设备并连接")
        else:
            self._hr_status.setText("未发现心率设备，请确保设备已开启且靠近电脑")

    def _hr_connect_selected(self):
        item = self._hr_list.currentItem()
        if not item:
            return
        address = item.data(Qt.UserRole)
        name = item.text().split(" [")[0] if " [" in item.text() else "未知"
        self._selected_hr_address = address
        self._selected_hr_name = name
        self._hr_connect_btn.setEnabled(False)
        self._hr_scan_btn.setEnabled(False)
        self._hr_status.setText(f"正在连接 {name} ...")
        self._hr_worker.connect_device(address)

    def _on_hr_connected(self, address, name):
        self._hr_connected = True
        self._hr_disconnect_btn.setEnabled(True)
        self._hr_scan_btn.setEnabled(False)
        display_name = self._selected_hr_name or name
        self._hr_status.setText(f"✅ 已连接: {display_name}")
        self._hr_status.setStyleSheet("color: #34D399; padding: 4px 0;")

    def _on_hr_disconnected(self, address):
        self._hr_connected = False
        self._hr_connect_btn.setEnabled(True)
        self._hr_disconnect_btn.setEnabled(False)
        self._hr_scan_btn.setEnabled(True)
        self._hr_status.setText("未连接心率设备")
        self._hr_status.setStyleSheet("color: #94A3B8; padding: 4px 0;")

    def _on_hr_ready(self, ready):
        pass

    def _hr_disconnect(self):
        self._hr_worker.disconnect_device()

    def _on_hr_error(self, msg):
        self._hr_status.setText(f"❌ {msg}")
        self._hr_status.setStyleSheet("color: #EF4444; padding: 4px 0;")
        self._hr_connect_btn.setEnabled(True)
        self._hr_scan_btn.setEnabled(True)

    # ---- 开始锻炼（直接使用摄像头）----
    def _on_start(self):
        is_count_mode = self._mode_group.checkedId() == 0
        if is_count_mode:
            target = self._count_spin.value()
        else:
            target = self._time_spin.value() * 60  # 转为秒

        config = {
            'mode': 'count' if is_count_mode else 'time',
            'target': target,
            'hr_connected': self._hr_connected,
            'hr_address': self._selected_hr_address,
        }
        self.start_exercise.emit(config)

    # ---- 样式辅助 ----
    def _btn_style(self, bg, hover, pressed):
        return f"""
            QPushButton {{
                background-color: {bg}; color: white; border: none;
                padding: 10px 18px; border-radius: 10px;
            }}
            QPushButton:hover {{ background-color: {hover}; }}
            QPushButton:pressed {{ background-color: {pressed}; }}
            QPushButton:disabled {{
                background-color: #475569; color: #94A3B8;
            }}
            QPushButton:checked {{
                border: 2px solid #818CF8; background-color: {bg};
            }}
        """

    def _spin_style(self):
        return """
            QSpinBox {
                background-color: #0F172A; color: #E2E8F0;
                border: 1px solid #334155; border-radius: 8px;
                padding: 6px 10px;
            }
            QSpinBox:hover { border-color: #6366F1; }
        """

    def _group_style(self):
        return """
            QGroupBox {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 14px;
                margin-top: 16px;
                padding: 16px;
                color: #CBD5E1;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px; top: 4px; padding: 0 6px;
                color: #CBD5E1;
            }
        """


# ======================== 锻炼页 ========================
class ExercisePage(QWidget):
    """锻炼页：视频预览 + 实时数据面板 + 运动控制"""
    exercise_done = pyqtSignal(dict)    # 锻炼结束 → 结果数据
    back_to_home = pyqtSignal()        # 退出返回主页

    def __init__(self, hr_worker: BLEHeartRateWorker, parent=None):
        super().__init__(parent)
        self._hr_worker = hr_worker
        self._config = None
        self._cap = None
        self._thread: VideoThread | None = None
        self._hr_connected = False
        self._hr_values: list[int] = []      # 记录运动期间心率
        self._start_time = None              # 运动开始时间
        self._elapsed_seconds = 0
        self._remaining_seconds = 0
        self._exercise_started = False
        self._exercise_done = False
        self._total_count = 0
        # 跳跃反馈追踪
        self._was_jumping = False
        self._prev_total = 0
        self._count_before_jump = 0
        self._jump_feedback = ""

        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)

        self.init_ui()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # ---- 顶部栏 ----
        top_bar = QHBoxLayout()
        title = QLabel("🏋️ 锻炼中...")
        title.setFont(QFont("微软雅黑", 20, QFont.Bold))
        title.setStyleSheet("color: #E2E8F0;")
        top_bar.addWidget(title)
        top_bar.addStretch()

        self._exit_btn = QPushButton("⏹ 退出锻炼")
        self._exit_btn.setFont(QFont("微软雅黑", 11, QFont.DemiBold))
        self._exit_btn.setStyleSheet("""
            QPushButton {
                background-color: #DC2626; color: white; border: none;
                padding: 10px 22px; border-radius: 10px;
            }
            QPushButton:hover { background-color: #EF4444; }
        """)
        self._exit_btn.clicked.connect(self._on_exit)
        top_bar.addWidget(self._exit_btn)
        main_layout.addLayout(top_bar)

        # ---- 内容区 ----
        content = QHBoxLayout()
        content.setSpacing(16)

        # ==== 左侧：视频 ====
        self._video_frame = FluidFrame()
        video_layout = QVBoxLayout(self._video_frame)
        video_layout.setContentsMargins(10, 10, 10, 10)
        video_layout.setAlignment(Qt.AlignTop)
        self.video_label = QLabel()
        self.video_label.setMinimumSize(320, 240)
        self.video_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.video_label.setAlignment(Qt.AlignCenter)
        self.video_label.setStyleSheet("background-color: #0F172A; border-radius: 14px;")
        self.video_label.setText("视频预览加载中...")
        self.video_label.setStyleSheet(
            "background-color: #0F172A; border-radius: 14px; color: #64748B;")
        video_layout.addWidget(self.video_label)
        content.addWidget(self._video_frame, 3)

        # ==== 右侧：数据面板 ====
        right_panel = QVBoxLayout()
        right_panel.setSpacing(14)

        # 运动数据
        stats_group = QGroupBox("📊 运动数据")
        stats_group.setFont(QFont("微软雅黑", 12, QFont.Bold))
        stats_group.setStyleSheet(self._group_style())
        stats_layout = QVBoxLayout(stats_group)
        label_font = QFont("微软雅黑", 12)
        label_color = "color: #E2E8F0;"

        self._count_label = QLabel("运动次数: 0")
        self._count_label.setFont(label_font)
        self._count_label.setStyleSheet(label_color)

        self._time_label = QLabel("用时: 00:00")
        self._time_label.setFont(label_font)
        self._time_label.setStyleSheet(label_color)

        self._hr_label = QLabel("心率: 未连接设备")
        self._hr_label.setFont(label_font)
        self._hr_label.setStyleSheet("color: #94A3B8;")

        self._phase_label = QLabel("阶段: 等待开始")
        self._phase_label.setFont(label_font)
        self._phase_label.setStyleSheet(label_color)

        self._orient_label = QLabel("朝向: --")
        self._orient_label.setFont(label_font)
        self._orient_label.setStyleSheet(label_color)

        for w in [self._count_label, self._time_label, self._hr_label,
                   self._phase_label, self._orient_label]:
            w.setMinimumHeight(30)
            stats_layout.addWidget(w)
        right_panel.addWidget(stats_group)

        # 动作建议
        hint_group = QGroupBox("💡 动作建议")
        hint_group.setFont(QFont("微软雅黑", 12, QFont.Bold))
        hint_group.setStyleSheet(self._group_style())
        hint_layout = QVBoxLayout(hint_group)
        self._hint_text = QTextEdit()
        self._hint_text.setReadOnly(True)
        self._hint_text.setFont(QFont("微软雅黑", 11))
        self._hint_text.setStyleSheet(
            "background-color: #0F172A; border: 1px solid #334155;"
            "border-radius: 12px; color: #CBD5E1; padding: 10px;")
        self._hint_text.setPlaceholderText("视频加载中，请稍候...")
        self._hint_text.setMinimumHeight(150)
        hint_layout.addWidget(self._hint_text)
        right_panel.addWidget(hint_group)

        # 波比跳演示 GIF
        gif_group = QGroupBox("🎬 动作演示")
        gif_group.setFont(QFont("微软雅黑", 12, QFont.Bold))
        gif_group.setStyleSheet(self._group_style())
        gif_layout = QVBoxLayout(gif_group)
        self._exercise_gif_label = QLabel()
        self._exercise_gif_label.setMinimumHeight(150)
        self._exercise_gif_label.setStyleSheet(
            "background-color: #0F172A; border-radius: 14px;")
        self._exercise_gif_movie = _load_gif_movie(
            self._exercise_gif_label, _BURPEE_GIF_PATH)
        gif_layout.addWidget(self._exercise_gif_label)
        right_panel.addWidget(gif_group)

        content.addLayout(right_panel, 1)
        main_layout.addLayout(content)

        # ---- 底部按钮 ----
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(14)
        btn_layout.setAlignment(Qt.AlignCenter)

        self._start_move_btn = QPushButton("▶ 开始运动")
        self._start_move_btn.setFont(QFont("微软雅黑", 14, QFont.Bold))
        self._start_move_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: white; border: none;
                padding: 14px 36px; border-radius: 12px;
            }
            QPushButton:hover { background-color: #10B981; }
            QPushButton:pressed { background-color: #047857; }
            QPushButton:disabled { background-color: #475569; color: #94A3B8; }
        """)
        self._start_move_btn.clicked.connect(self._on_start_move)
        self._start_move_btn.setEnabled(False)

        self._stop_move_btn = QPushButton("⏹ 停止运动")
        self._stop_move_btn.setFont(QFont("微软雅黑", 14, QFont.Bold))
        self._stop_move_btn.setStyleSheet("""
            QPushButton {
                background-color: #DC2626; color: white; border: none;
                padding: 14px 36px; border-radius: 12px;
            }
            QPushButton:hover { background-color: #EF4444; }
            QPushButton:pressed { background-color: #B91C1C; }
            QPushButton:disabled { background-color: #475569; color: #94A3B8; }
        """)
        self._stop_move_btn.clicked.connect(self._on_stop_move)
        self._stop_move_btn.setEnabled(False)

        btn_layout.addWidget(self._start_move_btn)
        btn_layout.addWidget(self._stop_move_btn)
        main_layout.addLayout(btn_layout)

    # ---- 公开方法 ----
    def setup(self, config: dict):
        """由 MainWindow 调用，传入锻炼配置"""
        self._config = config
        self._hr_connected = config.get('hr_connected', False)
        self._exercise_started = False
        self._exercise_done = False
        self._total_count = 0
        self._hr_values.clear()
        self._elapsed_seconds = 0
        self._remaining_seconds = 0
        self._start_time = None

        # 更新 UI
        mode = config['mode']
        target = config['target']
        if mode == 'count':
            self._count_label.setText(f"运动次数: 0 / {target}")
            self._time_label.setText("用时: 00:00")
        else:
            mins, secs = divmod(target, 60)
            self._count_label.setText("运动次数: 0")
            self._time_label.setText(f"倒计时: {mins:02d}:{secs:02d}")
            self._remaining_seconds = target

        self._update_hr_display()

        # 直接打开摄像头
        self._open_camera()

        # 连接心率信号
        try:
            self._hr_worker.heart_rate_received.disconnect(self._on_heart_rate)
        except Exception:
            pass
        try:
            self._hr_worker.hr_device_ready.disconnect(self._on_hr_ready)
        except Exception:
            pass
        self._hr_worker.heart_rate_received.connect(self._on_heart_rate)
        self._hr_worker.hr_device_ready.connect(self._on_hr_ready)

    def _open_camera(self):
        """直接打开摄像头"""
        if self._cap:
            self._cap.release()
        self._cap = cv2.VideoCapture(0)
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        fps = 30

        if not self._cap.isOpened():
            self.video_label.setText("⚠️ 无法打开摄像头")
            return

        # 启动 VideoThread（默认 counting_active=False，仅预览）
        self._thread = VideoThread(self._cap, fps)
        self._thread.counting_active = False
        self._thread.change_pixmap.connect(self._update_image)
        self._thread.update_stats.connect(self._update_stats)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

        # 摄像头加载后启用开始按钮
        self._start_move_btn.setEnabled(True)
        self._hint_text.setPlaceholderText("准备就绪，点击「开始运动」开始识别...")

    # ---- 运动控制 ----
    def _on_start_move(self):
        if not self._thread or not self._thread.isRunning():
            return
        import time
        self._exercise_started = True
        self._start_time = time.time()
        self._thread.counting_active = True
        self._thread.total_count = 0
        self._thread.completion_times.clear()

        self._was_jumping = False
        self._prev_total = 0
        self._count_before_jump = 0
        self._jump_feedback = ""

        self._start_move_btn.setEnabled(False)
        self._stop_move_btn.setEnabled(True)

        self._progress_timer.start(1000)

    def _on_stop_move(self):
        self._finish_exercise()

    def _on_exit(self):
        if self._exercise_started and not self._exercise_done:
            ret = QMessageBox.question(
                self, "确认退出", "锻炼尚未完成，确定要退出吗？",
                QMessageBox.Yes | QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self._cleanup()
        self.back_to_home.emit()

    # ---- 进度更新 ----
    def _update_progress(self):
        if not self._exercise_started or self._exercise_done:
            return
        import time
        self._elapsed_seconds = int(time.time() - self._start_time)
        mode = self._config['mode']

        if mode == 'time':
            self._remaining_seconds = max(0, self._config['target'] - self._elapsed_seconds)
            mins, secs = divmod(self._remaining_seconds, 60)
            self._time_label.setText(f"倒计时: {mins:02d}:{secs:02d}")
            if self._remaining_seconds <= 0:
                self._finish_exercise()
                return
        else:
            mins, secs = divmod(self._elapsed_seconds, 60)
            self._time_label.setText(f"用时: {mins:02d}:{secs:02d}")

    # ---- 回调 ----
    def _update_image(self, frame):
        if frame is None:
            self.video_label.clear()
            return
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qt_image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        self.video_label.setPixmap(QPixmap.fromImage(qt_image).scaled(
            self.video_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _update_stats(self, data):
        if not self._exercise_started:
            return
        total = data['total']
        phase = data['phase']
        orientation = data['orientation']

        self._total_count = total
        mode = self._config['mode']

        if mode == 'count':
            target = self._config['target']
            self._count_label.setText(f"运动次数: {total} / {target}")
            if total >= target and not self._exercise_done:
                self._finish_exercise()
                return
        else:
            self._count_label.setText(f"运动次数: {total}")

        # 跳跃检测反馈
        is_jumping = (phase == 3)

        if is_jumping and not self._was_jumping:
            self._count_before_jump = self._prev_total

        elif not is_jumping and self._was_jumping:
            if total > self._count_before_jump:
                self._jump_feedback = "✅ 动作标准，继续保持！"
                try:
                    winsound.Beep(1200, 100)
                except Exception:
                    pass
            else:
                self._jump_feedback = "⚠️ 动作不标准，请及时调整！"
                try:
                    winsound.Beep(300, 400)
                except Exception:
                    pass

        self._was_jumping = is_jumping
        self._prev_total = total

        # 阶段 & 朝向
        phase_names = {-1: "未知", 0: "站立", 1: "撑地", 2: "俯卧撑", 3: "跳起"}
        self._phase_label.setText(f"阶段: {phase_names.get(phase, '?')}")
        orient_disp = "正面" if orientation == "front" else "侧面"
        self._orient_label.setText(f"朝向: {orient_disp}")

        # 更新建议
        import algorithm
        current_hr = algorithm.heart_rate

        self._hint_text.clear()
        lines = []

        if self._jump_feedback:
            lines.append(self._jump_feedback)
            QTimer.singleShot(1500, self._clear_jump_feedback)
        else:
            lines.append("动作标准，继续保持！")

        if current_hr and current_hr > 140:
            lines.append("⚠️ 心率过高，请及时休息！")

        self._hint_text.setPlainText("\n".join(lines))

    def _clear_jump_feedback(self):
        self._jump_feedback = ""

    def _on_heart_rate(self, bpm):
        if self._exercise_started:
            self._hr_values.append(bpm)
        self._update_hr_display()

    def _on_hr_ready(self, ready: bool):
        self._hr_connected = ready
        self._update_hr_display()

    def _update_hr_display(self):
        import algorithm
        current_hr = algorithm.heart_rate
        if self._hr_connected and current_hr:
            color = self._hr_color(current_hr)
            self._hr_label.setText(f"心率: {current_hr} bpm")
            self._hr_label.setStyleSheet(f"color: {color};")
        else:
            self._hr_label.setText("心率: 未连接设备")
            self._hr_label.setStyleSheet("color: #94A3B8;")

    def _hr_color(self, bpm):
        if bpm < 60:
            return "#60A5FA"
        elif bpm < 100:
            return "#34D399"
        elif bpm < 140:
            return "#FBBF24"
        elif bpm < 170:
            return "#F87171"
        else:
            return "#EF4444"

    def _on_thread_finished(self):
        self._start_move_btn.setEnabled(False)
        self._stop_move_btn.setEnabled(False)

    # ---- 结束锻炼 ----
    def _finish_exercise(self):
        if self._exercise_done:
            return
        self._exercise_done = True
        self._exercise_started = False
        self._progress_timer.stop()

        if self._thread:
            self._thread.counting_active = False

        import time
        end_time = time.time()
        elapsed = int(end_time - self._start_time) if self._start_time else 0

        avg_hr = None
        max_hr = None
        if self._hr_values:
            avg_hr = round(sum(self._hr_values) / len(self._hr_values))
            max_hr = max(self._hr_values)

        mode = self._config['mode']
        target = self._config['target']

        result = {
            'mode': mode,
            'mode_label': '定数锻炼' if mode == 'count' else '定时锻炼',
            'target': target,
            'total_count': self._total_count,
            'elapsed_seconds': elapsed,
            'avg_hr': avg_hr,
            'max_hr': max_hr,
            'hr_connected': self._hr_connected,
        }
        self.exercise_done.emit(result)

    def _cleanup(self):
        self._progress_timer.stop()
        if self._thread and self._thread.isRunning():
            self._thread.stop()
            self._thread = None
        if self._cap:
            self._cap.release()
            self._cap = None
        try:
            self._hr_worker.heart_rate_received.disconnect(self._on_heart_rate)
        except Exception:
            pass
        try:
            self._hr_worker.hr_device_ready.disconnect(self._on_hr_ready)
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)

    def hideEvent(self, event):
        super().hideEvent(event)

    def _group_style(self):
        return """
            QGroupBox {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 14px;
                margin-top: 16px;
                padding: 16px;
                color: #CBD5E1;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px; top: 4px; padding: 0 6px;
                color: #CBD5E1;
            }
        """


# ======================== 结果页 ========================
class ResultPage(QWidget):
    """结果页：展示锻炼数据总结"""
    back_to_home = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_ui()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(40, 40, 40, 40)
        main_layout.setSpacing(20)
        main_layout.setAlignment(Qt.AlignCenter)

        title = QLabel("🎉 锻炼完成！")
        title.setFont(QFont("微软雅黑", 28, QFont.Bold))
        title.setStyleSheet("color: #E2E8F0;")
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        self._result_card = QGroupBox()
        self._result_card.setStyleSheet("""
            QGroupBox {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 20px;
                padding: 30px;
            }
        """)
        self._result_card.setFixedWidth(480)
        self._card_layout = QVBoxLayout(self._result_card)
        self._card_layout.setSpacing(16)
        self._card_layout.setAlignment(Qt.AlignCenter)

        self._big_count = QLabel("0 次")
        self._big_count.setFont(QFont("Consolas", 56, QFont.Bold))
        self._big_count.setStyleSheet("color: #818CF8;")
        self._big_count.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._big_count)

        info_font = QFont("微软雅黑", 13)
        self._mode_label = QLabel("模式: --")
        self._mode_label.setFont(info_font)
        self._mode_label.setStyleSheet("color: #CBD5E1;")
        self._mode_label.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._mode_label)

        self._time_label = QLabel("总用时: --")
        self._time_label.setFont(info_font)
        self._time_label.setStyleSheet("color: #CBD5E1;")
        self._time_label.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._time_label)

        self._hr_avg_label = QLabel("平均心率: --")
        self._hr_avg_label.setFont(info_font)
        self._hr_avg_label.setStyleSheet("color: #CBD5E1;")
        self._hr_avg_label.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._hr_avg_label)

        self._hr_max_label = QLabel("最高心率: --")
        self._hr_max_label.setFont(info_font)
        self._hr_max_label.setStyleSheet("color: #CBD5E1;")
        self._hr_max_label.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._hr_max_label)

        main_layout.addWidget(self._result_card, alignment=Qt.AlignCenter)

        self._back_btn = QPushButton("↩ 返回主页")
        self._back_btn.setFont(QFont("微软雅黑", 14, QFont.Bold))
        self._back_btn.setStyleSheet("""
            QPushButton {
                background-color: #4F46E5; color: white; border: none;
                padding: 14px 40px; border-radius: 12px;
            }
            QPushButton:hover { background-color: #6366F1; }
            QPushButton:pressed { background-color: #3730A3; }
        """)
        self._back_btn.clicked.connect(self._on_back)
        main_layout.addWidget(self._back_btn, alignment=Qt.AlignCenter)

        main_layout.addStretch()

    def show_result(self, data: dict):
        total = data['total_count']
        self._big_count.setText(f"{total} 次")

        self._mode_label.setText(
            f"模式: {data['mode_label']} (目标: {data['target']}"
            f"{'次' if data['mode']=='count' else '分钟'})")

        mins, secs = divmod(data['elapsed_seconds'], 60)
        self._time_label.setText(f"总用时: {mins:02d}:{secs:02d}")

        if data['hr_connected'] and data['avg_hr'] is not None:
            self._hr_avg_label.setText(f"平均心率: {data['avg_hr']} bpm")
            self._hr_max_label.setText(f"最高心率: {data['max_hr']} bpm")
        else:
            self._hr_avg_label.setText("平均心率: 未连接设备")
            self._hr_max_label.setText("最高心率: --")

    def _on_back(self):
        import algorithm
        algorithm.heart_rate = None
        self.back_to_home.emit()


# ======================== 主窗口 ========================
class MainWindow(QMainWindow):
    """主窗口：管理页面路由和全局状态"""

    PAGE_HOME = 0
    PAGE_EXERCISE = 1
    PAGE_RESULT = 2

    def __init__(self):
        super().__init__()
        self.setWindowTitle("智能波比跳计数与运动健康提醒装置")
        self.setGeometry(100, 100, 1100, 780)

        self._config: dict = {}
        self._anim_phase = 0.0

        # 全局 BLE 心率工作线程
        self._hr_worker = BLEHeartRateWorker()
        self._hr_worker.start()

        self.init_ui()

        # 背景动画
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._animate)
        self._anim_timer.start(40)

    def init_ui(self):
        self._bg = FluidBackground()
        self.setCentralWidget(self._bg)
        bg_layout = QVBoxLayout(self._bg)
        bg_layout.setContentsMargins(0, 0, 0, 0)

        self._stack = QStackedWidget()

        self._home_page = HomePage(self._hr_worker)
        self._home_page.start_exercise.connect(self._go_to_exercise)

        self._exercise_page = ExercisePage(self._hr_worker)
        self._exercise_page.exercise_done.connect(self._go_to_result)
        self._exercise_page.back_to_home.connect(self._go_to_home)

        self._result_page = ResultPage()
        self._result_page.back_to_home.connect(self._go_to_home)

        self._stack.addWidget(self._home_page)     # 0
        self._stack.addWidget(self._exercise_page)  # 1
        self._stack.addWidget(self._result_page)    # 2

        bg_layout.addWidget(self._stack)

    def _animate(self):
        self._anim_phase += 0.03
        self._bg.set_phase(self._anim_phase)
        if hasattr(self._exercise_page, '_video_frame'):
            self._exercise_page._video_frame.set_phase(self._anim_phase)

    # ---- 页面路由 ----
    def _go_to_exercise(self, config: dict):
        self._config = config
        self._exercise_page.setup(config)
        self._stack.setCurrentIndex(self.PAGE_EXERCISE)

    def _go_to_result(self, data: dict):
        self._result_page.show_result(data)
        self._stack.setCurrentIndex(self.PAGE_RESULT)

    def _go_to_home(self):
        self._exercise_page._cleanup()
        import algorithm
        algorithm.heart_rate = None
        self._stack.setCurrentIndex(self.PAGE_HOME)

    # ---- 窗口关闭 ----
    def closeEvent(self, event):
        self._anim_timer.stop()
        self._exercise_page._cleanup()
        self._hr_worker.disconnect_device()
        self._hr_worker.stop()
        event.accept()


# ======================== 入口 ========================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet("""
        QMainWindow {
            background-color: #0B1121;
        }
        QToolTip {
            background-color: #1E293B; color: #E2E8F0;
            border: 1px solid #334155; padding: 6px; border-radius: 6px;
        }
        QMessageBox {
            background-color: #1E293B; color: #E2E8F0;
        }
    """)

    window = MainWindow()
    window.show()
    sys.exit(app.exec_())
