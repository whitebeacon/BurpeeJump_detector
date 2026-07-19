"""
波比跳运动检测系统 — 摄像头直连版
- 主页：模式选择、心率设备连接、动作说明、波比跳动画
- 锻炼页：视频预览、实时计数/计时、心率监控、姿态识别
- 结果页：锻炼数据总结
- 直接调用摄像头，无需选择数据来源
"""

# ======================== 标准库导入 ========================
import sys          # 系统相关，用于命令行参数
import os           # 操作系统接口，用于文件路径操作
import math         # 数学函数，用于动画计算
import struct       # 处理二进制数据，用于解析心率数据包
import asyncio      # 异步编程，用于BLE通信
import winsound     # Windows系统声音播放，用于反馈提示

# ======================== 第三方库导入 ========================
import cv2          # OpenCV，用于视频捕获和图像处理

# PyQt5 核心与控件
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
    QMovie,   # 用于播放GIF动图
)

# 导入自定义算法模块（包含姿态识别逻辑）
from algorithm import VideoThread

# ======================== BLE 心率服务常量 ========================
# 标准蓝牙心率服务UUID和特征值UUID
HEART_RATE_SERVICE_UUID = "0000180d-0000-1000-8000-00805f9b34fb"
HEART_RATE_MEASUREMENT_UUID = "00002a37-0000-1000-8000-00805f9b34fb"

# 导入bleak库用于BLE通信
from bleak import BleakScanner, BleakClient

# ======================== GIF 动图路径配置 ========================
# 获取当前脚本所在目录，并拼接资产文件夹
_GIF_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_BURPEE_GIF_PATH = os.path.join(_GIF_DIR, "burpee_demo.gif")


def _load_gif_movie(label: QLabel, gif_path: str, scaled_size=None) -> QMovie | None:
    """
    加载GIF动图到指定的QLabel中，并返回QMovie对象
    参数:
        label: 用于显示动图的标签
        gif_path: GIF文件路径
        scaled_size: 缩放尺寸，可选
    返回:
        QMovie对象或None（如果文件不存在）
    """
    # 检查文件是否存在
    if not os.path.exists(gif_path):
        # 如果不存在，则在标签中显示提示信息
        label.setText(f"📁 请将 GIF 文件放置到:\n{gif_path}")
        label.setStyleSheet("color: #64748B; font-size: 12px; background-color: #0F172A;"
                           "border-radius: 14px; padding: 20px;")
        label.setAlignment(Qt.AlignCenter)
        return None
    # 创建QMovie对象
    movie = QMovie(gif_path)
    # 如果指定了缩放尺寸，则设置
    if scaled_size:
        movie.setScaledSize(scaled_size)
    # 将动图设置到标签
    label.setMovie(movie)
    label.setAlignment(Qt.AlignCenter)
    # 开始播放
    movie.start()
    return movie


# ======================== BLE 心率工作线程 ========================
class BLEHeartRateWorker(QThread):
    """
    在独立线程中运行asyncio事件循环，处理BLE扫描/连接/心率通知
    继承自QThread，以便不阻塞主界面
    """
    # 自定义信号，用于与主线程通信
    device_discovered = pyqtSignal(str, str, int)     # 发现设备时发射：名称, 地址, RSSI
    scan_finished = pyqtSignal()                      # 扫描完成
    device_connected = pyqtSignal(str, str)           # 设备连接成功：地址, 名称
    device_disconnected = pyqtSignal(str)             # 设备断开：地址
    heart_rate_received = pyqtSignal(int)             # 收到心率值：bpm
    connection_error = pyqtSignal(str)                # 连接错误信息
    status_update = pyqtSignal(str)                   # 状态更新文本
    hr_device_ready = pyqtSignal(bool)                # 心率设备就绪状态 True=已连接

    def __init__(self):
        super().__init__()
        # 异步事件循环对象
        self._loop = None
        # BLE客户端对象
        self._client: BleakClient | None = None
        # 扫描标志
        self._scanning = False
        # 线程运行标志
        self._running = True

    # ---- 公开命令（由主线程调用） ----
    def scan_devices(self, duration: float = 8.0):
        """开始扫描心率设备，持续duration秒"""
        self._scanning = True
        # 将协程调度到事件循环中执行
        asyncio.run_coroutine_threadsafe(self._scan(duration), self._loop)

    def connect_device(self, address: str):
        """连接指定地址的设备"""
        asyncio.run_coroutine_threadsafe(self._connect(address), self._loop)

    def disconnect_device(self):
        """断开当前连接的设备"""
        asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)

    # ---- asyncio 协程（在事件循环中执行） ----
    async def _scan(self, duration: float):
        """扫描协程，使用BleakScanner进行扫描"""
        self.status_update.emit("正在扫描心率设备...")
        try:
            # 定义扫描回调函数，每发现一个设备调用
            def detection_callback(device, advertisement_data):
                # 如果不在扫描状态或设备无名称，忽略
                if not self._scanning or not device.name:
                    return
                # 检查广播数据中是否包含心率服务UUID
                has_hr = False
                if advertisement_data.service_uuids:
                    has_hr = any(
                        HEART_RATE_SERVICE_UUID.lower() in str(uuid).lower()
                        for uuid in advertisement_data.service_uuids
                    )
                # 检查设备名称是否包含常见心率设备关键词
                name_lower = device.name.lower()
                is_hr_name = any(
                    kw in name_lower
                    for kw in ['hr', 'heart', '心率', 'polar', 'wahoo', 'garmin',
                               'fitbit', 'whoop', 'magene', '迈金', 'decathlon',
                               'chest', 'arm', 'band', 'coospo', '迈欧', '华为']
                )
                # 如果满足心率设备特征，发射发现信号
                if has_hr or is_hr_name:
                    rssi = advertisement_data.rssi or -100
                    self.device_discovered.emit(device.name, device.address, rssi)

            # 创建扫描器并扫描指定时长
            async with BleakScanner(detection_callback) as scanner:
                await asyncio.sleep(duration)
            # 扫描结束，发射完成信号
            self.scan_finished.emit()
            self.status_update.emit("扫描完成 — 请在列表中选择设备连接")
        except Exception as e:
            # 异常处理
            self.connection_error.emit(f"扫描失败: {e}")
            self.status_update.emit("扫描出错")
        finally:
            self._scanning = False

    async def _connect(self, address: str):
        """连接指定地址设备协程"""
        # 先断开任何已有连接
        await self._disconnect()
        self.status_update.emit(f"正在连接 {address} ...")
        try:
            # 创建BleakClient，设置断开回调
            self._client = BleakClient(
                address, disconnected_callback=self._on_disconnected, timeout=15.0)
            # 尝试连接
            await self._client.connect()
            # 检查连接状态
            if not self._client.is_connected:
                self.connection_error.emit("连接失败: 无法建立连接")
                self.status_update.emit("连接失败")
                return
            # 连接成功，获取地址作为名称
            name = self._client.address
            self.device_connected.emit(address, name)
            self.hr_device_ready.emit(True)
            self.status_update.emit(f"已连接: {name}")
            # 启动心率测量特征的通知
            await self._client.start_notify(
                HEART_RATE_MEASUREMENT_UUID, self._hr_notification_handler)
        except asyncio.TimeoutError:
            # 连接超时
            self.connection_error.emit("连接超时 — 请靠近设备后重试")
            self.status_update.emit("连接超时")
            await self._disconnect()
        except Exception as e:
            # 其他异常
            self.connection_error.emit(f"连接失败: {e}")
            self.status_update.emit("连接出错")
            await self._disconnect()

    async def _disconnect(self):
        """断开连接协程，清理资源"""
        if self._client and self._client.is_connected:
            try:
                # 停止通知
                await self._client.stop_notify(HEART_RATE_MEASUREMENT_UUID)
            except Exception:
                pass
            try:
                # 断开连接
                await self._client.disconnect()
            except Exception:
                pass
        if self._client:
            addr = self._client.address or ""
            self._client = None
            # 清除全局心率变量（algorithm模块中）
            import algorithm
            algorithm.heart_rate = None
            self.device_disconnected.emit(addr)
            self.hr_device_ready.emit(False)
            self.status_update.emit("已断开连接")

    def _hr_notification_handler(self, sender_handle, data):
        """
        心率通知处理回调
        根据蓝牙心率服务规范解析数据
        """
        if len(data) < 2:
            return
        flags = data[0]
        # 根据flags判断心率值格式（8位或16位）
        if flags & 0x01 == 0:
            hr_value = data[1]          # 8位
        else:
            hr_value = struct.unpack_from("<H", data, 1)[0]  # 16位小端
        if hr_value > 0:
            # 存储到全局变量（供其他模块读取）
            import algorithm
            algorithm.heart_rate = hr_value
            # 发射信号，更新界面
            self.heart_rate_received.emit(hr_value)

    def _on_disconnected(self, client):
        """设备断开的回调（由BleakClient触发）"""
        addr = client.address or ""
        self._client = None
        import algorithm
        algorithm.heart_rate = None
        self.device_disconnected.emit(addr)
        self.hr_device_ready.emit(False)
        self.status_update.emit("设备已断开 (远程)")

    # ---- 线程生命周期 ----
    def run(self):
        """线程主函数，创建新的事件循环并运行"""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        # 每0.2秒检查一次停止标志
        self._loop.call_later(0.2, self._check_stop)
        try:
            self._loop.run_forever()
        finally:
            # 清理资源
            if self._client and self._client.is_connected:
                asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
            # 取消所有未完成任务
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            self._loop.run_until_complete(
                asyncio.gather(*pending, return_exceptions=True))
            self._loop.close()

    def _check_stop(self):
        """定期检查是否应停止事件循环"""
        if not self._running:
            self._loop.stop()
        else:
            self._loop.call_later(0.2, self._check_stop)

    def stop(self):
        """停止线程"""
        self._running = False
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._disconnect(), self._loop)
        self.wait(3000)  # 等待线程结束


# ======================== 流动霓虹背景 ========================
class FluidBackground(QWidget):
    """自定义窗口背景，显示流动渐变霓虹效果"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0.0   # 动画相位

    def set_phase(self, phase):
        """设置动画相位，触发重绘"""
        self._phase = phase
        self.update()

    def paintEvent(self, event):
        """重绘事件，绘制渐变背景"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        p = self._phase
        w, h = self.width(), self.height()
        # 创建线性渐变，起点和终点随相位移动
        grad = QLinearGradient(
            w * (0.2 + 0.3 * math.sin(p * 0.35)),
            h * (0.1 + 0.3 * math.cos(p * 0.4)),
            w * (0.8 + 0.2 * math.cos(p * 0.5)),
            h * (0.9 + 0.1 * math.sin(p * 0.3)),
        )
        # 设置颜色节点（深色系）
        grad.setColorAt(0.0, QColor(8, 8, 35))
        grad.setColorAt(0.25, QColor(15, 10, 45))
        grad.setColorAt(0.5, QColor(10, 8, 50))
        grad.setColorAt(0.75, QColor(18, 6, 38))
        grad.setColorAt(1.0, QColor(8, 8, 35))
        painter.fillRect(self.rect(), grad)


# ======================== 流动霓虹边框容器 ========================
class FluidFrame(QFrame):
    """带有流动霓虹边框的容器，用于视频显示区域"""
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
        # 绘制背景填充（深色）
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#101827"))
        painter.drawRoundedRect(self.rect(), 18, 18)
        # 绘制渐变边框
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
    """
    主页：显示模式选择、心率设备连接、动作说明、波比跳动画
    用户在此设置锻炼参数并开始锻炼
    """
    start_exercise = pyqtSignal(dict)  # 发射信号，携带锻炼配置字典

    def __init__(self, hr_worker: BLEHeartRateWorker, parent=None):
        super().__init__(parent)
        self._hr_worker = hr_worker          # BLE工作线程引用
        self._hr_connected = False           # 心率设备连接状态
        self._selected_hr_address: str | None = None  # 选中的设备地址
        self._selected_hr_name: str | None = None     # 选中的设备名称
        self.init_ui()
        self._connect_hr_signals()           # 连接心率工作线程的信号

    def init_ui(self):
        """初始化用户界面"""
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

        # ---- 内容区（左侧：演示+模式，右侧：心率+说明） ----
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
        # 加载GIF动图
        self._demo_gif_movie = _load_gif_movie(self._demo_gif_label, _BURPEE_GIF_PATH)
        demo_layout.addWidget(self._demo_gif_label)
        left_col.addWidget(demo_group)

        # 锻炼模式选择
        mode_group = QGroupBox("🎯 锻炼模式")
        mode_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        mode_group.setStyleSheet(self._group_style())
        mode_layout = QVBoxLayout(mode_group)
        mode_layout.setSpacing(10)

        # 定数模式：目标次数
        count_row = QHBoxLayout()
        self._count_radio = QRadioButton("定数锻炼")
        self._count_radio.setFont(QFont("微软雅黑", 11))
        self._count_radio.setStyleSheet("color: #E2E8F0;")
        self._count_radio.setChecked(True)   # 默认选中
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

        # 定时模式：目标分钟数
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

        # 将两个单选按钮加入按钮组，实现互斥
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self._count_radio, 0)
        self._mode_group.addButton(self._time_radio, 1)

        left_col.addWidget(mode_group)

        content.addLayout(left_col, 5)

        # ==== 右侧：心率设备 + 动作说明 ====
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        # 心率设备区域
        hr_group = QGroupBox("📡 心率设备 (可选)")
        hr_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        hr_group.setStyleSheet(self._group_style())
        hr_layout = QVBoxLayout(hr_group)
        hr_layout.setSpacing(8)

        # 扫描按钮
        self._hr_scan_btn = QPushButton("🔍 扫描心率设备")
        self._hr_scan_btn.setFont(QFont("微软雅黑", 11, QFont.DemiBold))
        self._hr_scan_btn.setStyleSheet(self._btn_style("#059669", "#10B981", "#047857"))
        self._hr_scan_btn.clicked.connect(self._hr_scan)
        hr_layout.addWidget(self._hr_scan_btn)

        # 设备列表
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

        # 连接/断开按钮行
        hr_btn_row = QHBoxLayout()
        hr_btn_row.setSpacing(8)
        self._hr_connect_btn = QPushButton("🔗 连接")
        self._hr_connect_btn.setFont(QFont("微软雅黑", 10))
        self._hr_connect_btn.setStyleSheet(self._btn_style("#4F46E5", "#6366F1", "#3730A3"))
        self._hr_connect_btn.clicked.connect(self._hr_connect_selected)
        self._hr_connect_btn.setEnabled(False)  # 初始不可用

        self._hr_disconnect_btn = QPushButton("🔌 断开")
        self._hr_disconnect_btn.setFont(QFont("微软雅黑", 10))
        self._hr_disconnect_btn.setStyleSheet(
            self._btn_style("#DC2626", "#EF4444", "#B91C1C"))
        self._hr_disconnect_btn.clicked.connect(self._hr_disconnect)
        self._hr_disconnect_btn.setEnabled(False)  # 初始不可用

        hr_btn_row.addWidget(self._hr_connect_btn)
        hr_btn_row.addWidget(self._hr_disconnect_btn)
        hr_layout.addLayout(hr_btn_row)

        # 状态标签
        self._hr_status = QLabel("未连接心率设备")
        self._hr_status.setFont(QFont("微软雅黑", 10))
        self._hr_status.setStyleSheet("color: #94A3B8; padding: 4px 0;")
        self._hr_status.setAlignment(Qt.AlignCenter)
        hr_layout.addWidget(self._hr_status)

        right_col.addWidget(hr_group)

        # 动作说明区域
        guide_group = QGroupBox("📋 动作说明")
        guide_group.setFont(QFont("微软雅黑", 11, QFont.Bold))
        guide_group.setStyleSheet(self._group_style())
        guide_layout = QVBoxLayout(guide_group)

        # 波比跳六个步骤说明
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
            # 序号徽标
            badge = QLabel(num)
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignCenter)
            badge.setFont(QFont("微软雅黑", 9, QFont.Bold))
            badge.setStyleSheet(
                "background-color: #4F46E5; color: white; border-radius: 11px;")
            row.addWidget(badge)
            # 说明文本
            text = QLabel(f"<b style='color:#E2E8F0;'>{title_text}</b>"
                         f"<span style='color:#94A3B8;'> — {desc}</span>")
            text.setFont(QFont("微软雅黑", 9))
            text.setWordWrap(True)
            row.addWidget(text, 1)
            guide_layout.addLayout(row)

        right_col.addWidget(guide_group)

        content.addLayout(right_col, 4)
        main_layout.addLayout(content)

        # ---- 开始锻炼按钮 ----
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
        """连接心率工作线程的各种信号到对应的槽函数"""
        self._hr_worker.device_discovered.connect(self._on_hr_discovered)
        self._hr_worker.scan_finished.connect(self._on_hr_scan_finished)
        self._hr_worker.device_connected.connect(self._on_hr_connected)
        self._hr_worker.device_disconnected.connect(self._on_hr_disconnected)
        self._hr_worker.connection_error.connect(self._on_hr_error)
        self._hr_worker.hr_device_ready.connect(self._on_hr_ready)

    # ---- 心率设备相关槽函数 ----
    def _hr_scan(self):
        """点击扫描按钮：清空列表，开始扫描"""
        self._hr_list.clear()
        self._hr_scan_btn.setEnabled(False)
        self._hr_connect_btn.setEnabled(False)
        self._hr_status.setText("正在扫描...")
        self._hr_worker.scan_devices()

    def _on_hr_discovered(self, name, address, rssi):
        """发现设备时，添加到列表（避免重复）"""
        for i in range(self._hr_list.count()):
            item = self._hr_list.item(i)
            if item.data(Qt.UserRole) == address:
                return  # 已存在
        item = QListWidgetItem(f"{name}  [{rssi} dBm]")
        item.setData(Qt.UserRole, address)
        item.setToolTip(f"名称: {name}\n地址: {address}\n信号: {rssi} dBm")
        self._hr_list.addItem(item)
        if self._hr_list.count() == 1:
            self._hr_list.setCurrentRow(0)
            self._hr_connect_btn.setEnabled(True)

    def _on_hr_scan_finished(self):
        """扫描完成，更新界面状态"""
        self._hr_scan_btn.setEnabled(True)
        if self._hr_list.count() > 0:
            self._hr_connect_btn.setEnabled(True)
            self._hr_status.setText("扫描完成 — 请选择设备并连接")
        else:
            self._hr_status.setText("未发现心率设备，请确保设备已开启且靠近电脑")

    def _hr_connect_selected(self):
        """连接选中的设备"""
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
        """连接成功"""
        self._hr_connected = True
        self._hr_disconnect_btn.setEnabled(True)
        self._hr_scan_btn.setEnabled(False)
        display_name = self._selected_hr_name or name
        self._hr_status.setText(f"✅ 已连接: {display_name}")
        self._hr_status.setStyleSheet("color: #34D399; padding: 4px 0;")

    def _on_hr_disconnected(self, address):
        """设备断开"""
        self._hr_connected = False
        self._hr_connect_btn.setEnabled(True)
        self._hr_disconnect_btn.setEnabled(False)
        self._hr_scan_btn.setEnabled(True)
        self._hr_status.setText("未连接心率设备")
        self._hr_status.setStyleSheet("color: #94A3B8; padding: 4px 0;")

    def _on_hr_ready(self, ready):
        """心率设备就绪状态变化（目前仅记录，可扩展）"""
        pass

    def _hr_disconnect(self):
        """手动断开连接"""
        self._hr_worker.disconnect_device()

    def _on_hr_error(self, msg):
        """显示错误信息"""
        self._hr_status.setText(f"❌ {msg}")
        self._hr_status.setStyleSheet("color: #EF4444; padding: 4px 0;")
        self._hr_connect_btn.setEnabled(True)
        self._hr_scan_btn.setEnabled(True)

    # ---- 开始锻炼 ----
    def _on_start(self):
        """收集配置，发射start_exercise信号"""
        is_count_mode = self._mode_group.checkedId() == 0
        if is_count_mode:
            target = self._count_spin.value()
        else:
            target = self._time_spin.value() * 60  # 分钟转秒

        config = {
            'mode': 'count' if is_count_mode else 'time',
            'target': target,
            'hr_connected': self._hr_connected,
            'hr_address': self._selected_hr_address,
        }
        self.start_exercise.emit(config)

    # ---- 样式辅助函数 ----
    def _btn_style(self, bg, hover, pressed):
        """返回通用按钮样式表"""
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
        """SpinBox样式"""
        return """
            QSpinBox {
                background-color: #0F172A; color: #E2E8F0;
                border: 1px solid #334155; border-radius: 8px;
                padding: 6px 10px;
            }
            QSpinBox:hover { border-color: #6366F1; }
        """

    def _group_style(self):
        """GroupBox样式"""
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
    """
    锻炼页：显示视频预览、实时数据面板、运动控制按钮
    接收来自VideoThread的姿态识别结果并更新界面
    """
    exercise_done = pyqtSignal(dict)    # 锻炼结束，传递结果数据
    back_to_home = pyqtSignal()         # 返回主页

    def __init__(self, hr_worker: BLEHeartRateWorker, parent=None):
        super().__init__(parent)
        self._hr_worker = hr_worker
        self._config = None                     # 锻炼配置
        self._cap = None                        # OpenCV摄像头对象
        self._thread: VideoThread | None = None # 视频处理线程
        self._hr_connected = False
        self._hr_values: list[int] = []         # 记录运动期间的心率值
        self._start_time = None                 # 运动开始时间（time.time）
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

        # 定时器用于更新进度（倒计时/计时）
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)

        self.init_ui()

    def init_ui(self):
        """初始化锻炼页界面"""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        # ---- 顶部栏：标题 + 退出按钮 ----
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

        # ---- 内容区：视频 + 数据面板 ----
        content = QHBoxLayout()
        content.setSpacing(16)

        # ==== 左侧：视频显示（带流动边框） ====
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

        # ---- 底部控制按钮 ----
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
        self._start_move_btn.setEnabled(False)   # 等待摄像头就绪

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

    # ---- 公开方法：setup ----
    def setup(self, config: dict):
        """
        由主窗口调用，传入配置，初始化锻炼状态并打开摄像头
        """
        self._config = config
        self._hr_connected = config.get('hr_connected', False)
        self._exercise_started = False
        self._exercise_done = False
        self._total_count = 0
        self._hr_values.clear()
        self._elapsed_seconds = 0
        self._remaining_seconds = 0
        self._start_time = None

        # 根据模式更新UI显示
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

        # 连接心率信号（先断开旧连接以防重复）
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
        """打开摄像头并启动视频处理线程"""
        if self._cap:
            self._cap.release()
        self._cap = cv2.VideoCapture(0)   # 默认摄像头
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        fps = 30

        if not self._cap.isOpened():
            self.video_label.setText("⚠️ 无法打开摄像头")
            return

        # 创建视频处理线程，默认 counting_active=False（仅预览）
        self._thread = VideoThread(self._cap, fps)
        self._thread.counting_active = False
        self._thread.change_pixmap.connect(self._update_image)
        self._thread.update_stats.connect(self._update_stats)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

        # 启用开始按钮
        self._start_move_btn.setEnabled(True)
        self._hint_text.setPlaceholderText("准备就绪，点击「开始运动」开始识别...")

    # ---- 运动控制 ----
    def _on_start_move(self):
        """开始运动：激活计数，重置数据，启动计时器"""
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

        self._progress_timer.start(1000)   # 每秒更新一次

    def _on_stop_move(self):
        """停止运动（手动结束）"""
        self._finish_exercise()

    def _on_exit(self):
        """退出锻炼页，如果正在进行则提示确认"""
        if self._exercise_started and not self._exercise_done:
            ret = QMessageBox.question(
                self, "确认退出", "锻炼尚未完成，确定要退出吗？",
                QMessageBox.Yes | QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self._cleanup()
        self.back_to_home.emit()

    # ---- 进度更新（计时器） ----
    def _update_progress(self):
        """每秒更新一次计时或倒计时"""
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

    # ---- 回调函数（来自VideoThread） ----
    def _update_image(self, frame):
        """更新视频帧显示"""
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
        """
        更新统计信息：次数、阶段、朝向
        并处理跳跃反馈（标准/不标准）
        """
        if not self._exercise_started:
            return
        total = data['total']
        phase = data['phase']
        orientation = data['orientation']

        self._total_count = total
        mode = self._config['mode']

        # 检查是否达到目标（定数模式）
        if mode == 'count':
            target = self._config['target']
            self._count_label.setText(f"运动次数: {total} / {target}")
            if total >= target and not self._exercise_done:
                self._finish_exercise()
                return
        else:
            self._count_label.setText(f"运动次数: {total}")

        # 跳跃检测反馈：当phase==3表示跳起
        is_jumping = (phase == 3)

        if is_jumping and not self._was_jumping:
            # 刚进入跳起状态，记录当前次数
            self._count_before_jump = self._prev_total

        elif not is_jumping and self._was_jumping:
            # 离开跳起状态，检查计数是否增加（说明完成了一次完整波比跳）
            if total > self._count_before_jump:
                self._jump_feedback = "✅ 动作标准，继续保持！"
                try:
                    winsound.Beep(1200, 100)  # 短促高音提示
                except Exception:
                    pass
            else:
                self._jump_feedback = "⚠️ 动作不标准，请及时调整！"
                try:
                    winsound.Beep(300, 400)   # 低音长鸣提示
                except Exception:
                    pass

        self._was_jumping = is_jumping
        self._prev_total = total

        # 更新阶段和朝向显示
        phase_names = {-1: "未知", 0: "站立", 1: "撑地", 2: "俯卧撑", 3: "跳起"}
        self._phase_label.setText(f"阶段: {phase_names.get(phase, '?')}")
        orient_disp = "正面" if orientation == "front" else "侧面"
        self._orient_label.setText(f"朝向: {orient_disp}")

        # 更新建议文本
        import algorithm
        current_hr = algorithm.heart_rate

        self._hint_text.clear()
        lines = []

        if self._jump_feedback:
            lines.append(self._jump_feedback)
            # 1.5秒后清除反馈信息
            QTimer.singleShot(1500, self._clear_jump_feedback)
        else:
            lines.append("动作标准，继续保持！")

        if current_hr and current_hr > 140:
            lines.append("⚠️ 心率过高，请及时休息！")

        self._hint_text.setPlainText("\n".join(lines))

    def _clear_jump_feedback(self):
        """清除跳跃反馈信息（定时调用）"""
        self._jump_feedback = ""

    # ---- 心率相关 ----
    def _on_heart_rate(self, bpm):
        """收到新的心率值，记录并更新显示"""
        if self._exercise_started:
            self._hr_values.append(bpm)
        self._update_hr_display()

    def _on_hr_ready(self, ready: bool):
        """心率设备就绪状态变化"""
        self._hr_connected = ready
        self._update_hr_display()

    def _update_hr_display(self):
        """更新心率标签显示，并根据数值改变颜色"""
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
        """根据心率值返回颜色"""
        if bpm < 60:
            return "#60A5FA"   # 蓝色
        elif bpm < 100:
            return "#34D399"   # 绿色
        elif bpm < 140:
            return "#FBBF24"   # 黄色
        elif bpm < 170:
            return "#F87171"   # 橙色
        else:
            return "#EF4444"   # 红色

    # ---- 线程结束 ----
    def _on_thread_finished(self):
        """视频处理线程结束时的清理"""
        self._start_move_btn.setEnabled(False)
        self._stop_move_btn.setEnabled(False)

    # ---- 结束锻炼 ----
    def _finish_exercise(self):
        """结束锻炼，收集数据并发射exercise_done信号"""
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

        # 计算心率的平均值和最大值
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
        """清理资源：停止定时器、线程、释放摄像头"""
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

    # ---- 事件 ----
    def showEvent(self, event):
        """显示时（可扩展）"""
        super().showEvent(event)

    def hideEvent(self, event):
        """隐藏时（可扩展）"""
        super().hideEvent(event)

    def _group_style(self):
        """GroupBox样式"""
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
        """初始化界面"""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(40, 40, 40, 40)
        main_layout.setSpacing(20)
        main_layout.setAlignment(Qt.AlignCenter)

        # 标题
        title = QLabel("🎉 锻炼完成！")
        title.setFont(QFont("微软雅黑", 28, QFont.Bold))
        title.setStyleSheet("color: #E2E8F0;")
        title.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title)

        # 结果卡片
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

        # 大号次数显示
        self._big_count = QLabel("0 次")
        self._big_count.setFont(QFont("Consolas", 56, QFont.Bold))
        self._big_count.setStyleSheet("color: #818CF8;")
        self._big_count.setAlignment(Qt.AlignCenter)
        self._card_layout.addWidget(self._big_count)

        # 其他信息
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

        # 返回主页按钮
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
        """用数据更新界面"""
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
        """返回主页，清除心率全局变量"""
        import algorithm
        algorithm.heart_rate = None
        self.back_to_home.emit()


# ======================== 主窗口 ========================
class MainWindow(QMainWindow):
    """主窗口：管理页面路由和全局状态"""
    # 页面索引常量
    PAGE_HOME = 0
    PAGE_EXERCISE = 1
    PAGE_RESULT = 2

    def __init__(self):
        super().__init__()
        self.setWindowTitle("智能波比跳计数与运动健康提醒装置")
        self.setGeometry(100, 100, 1100, 780)   # 窗口位置和大小

        self._config: dict = {}
        self._anim_phase = 0.0

        # 创建BLE心率工作线程并启动
        self._hr_worker = BLEHeartRateWorker()
        self._hr_worker.start()

        self.init_ui()

        # 背景动画定时器，每40毫秒更新一次
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._animate)
        self._anim_timer.start(40)

    def init_ui(self):
        """初始化主窗口UI，包含堆叠页面"""
        # 背景（流体渐变）
        self._bg = FluidBackground()
        self.setCentralWidget(self._bg)
        bg_layout = QVBoxLayout(self._bg)
        bg_layout.setContentsMargins(0, 0, 0, 0)

        # 堆叠窗口，用于切换页面
        self._stack = QStackedWidget()

        # 创建三个页面
        self._home_page = HomePage(self._hr_worker)
        self._home_page.start_exercise.connect(self._go_to_exercise)

        self._exercise_page = ExercisePage(self._hr_worker)
        self._exercise_page.exercise_done.connect(self._go_to_result)
        self._exercise_page.back_to_home.connect(self._go_to_home)

        self._result_page = ResultPage()
        self._result_page.back_to_home.connect(self._go_to_home)

        # 加入堆栈（索引0,1,2）
        self._stack.addWidget(self._home_page)
        self._stack.addWidget(self._exercise_page)
        self._stack.addWidget(self._result_page)

        bg_layout.addWidget(self._stack)

    def _animate(self):
        """动画更新：背景相位和边框相位"""
        self._anim_phase += 0.03
        self._bg.set_phase(self._anim_phase)
        if hasattr(self._exercise_page, '_video_frame'):
            self._exercise_page._video_frame.set_phase(self._anim_phase)

    # ---- 页面路由 ----
    def _go_to_exercise(self, config: dict):
        """切换到锻炼页，并传入配置"""
        self._config = config
        self._exercise_page.setup(config)
        self._stack.setCurrentIndex(self.PAGE_EXERCISE)

    def _go_to_result(self, data: dict):
        """切换到结果页，并显示数据"""
        self._result_page.show_result(data)
        self._stack.setCurrentIndex(self.PAGE_RESULT)

    def _go_to_home(self):
        """返回主页，清理锻炼页资源"""
        self._exercise_page._cleanup()
        import algorithm
        algorithm.heart_rate = None
        self._stack.setCurrentIndex(self.PAGE_HOME)

    # ---- 窗口关闭 ----
    def closeEvent(self, event):
        """关闭窗口时清理所有资源"""
        self._anim_timer.stop()
        self._exercise_page._cleanup()
        self._hr_worker.disconnect_device()
        self._hr_worker.stop()
        event.accept()


# ======================== 程序入口 ========================
if __name__ == "__main__":
    # 创建QApplication实例
    app = QApplication(sys.argv)
    # 设置整体风格为Fusion
    app.setStyle("Fusion")
    # 全局样式表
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

    # 创建主窗口并显示
    window = MainWindow()
    window.show()
    # 进入应用程序事件循环
    sys.exit(app.exec_())