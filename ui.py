"""Jumpdet desktop: full and camera-only editions."""
from datetime import datetime
from pathlib import Path
import sqlite3
import sys
import time

from training import History, Plan, VideoThread, export_csv
from PyQt5.QtCore import Qt, QSettings, QStandardPaths, QTimer
from PyQt5.QtWidgets import (QApplication, QDialog, QFileDialog,
                             QFrame, QMainWindow, QMessageBox, QSpinBox, QStackedWidget, QWidget)

from design import (STYLE, INK, SUB, GREEN, Select, Switch, layout, row, label, button, icon)
from pages import Setup, Live, Reports, Result
from heart import HeartWorker, DEMO


class DevicePanel(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("心率设备")
        self.setMinimumWidth(444)
        box = layout(self, 15, 24)
        box.addWidget(label("连接心率设备", 21, INK, True))
        box.addWidget(label("仅摄像头训练记录实测心率。视频分析不关联心率。", 14, SUB))
        self.devices = Select()
        self.devices.setFixedHeight(43)
        self.devices.addItem("华为手环 8（模拟设备）", DEMO)
        box.addWidget(self.devices)
        actions = row()
        self.scan = button("扫描蓝牙设备", "", "", 42, lambda: app.start_ble(None))
        self.action = button("连接设备", "heart", "dark", 42, self.act)
        actions.addWidget(self.scan, 1)
        actions.addWidget(self.action, 1)
        box.addLayout(actions)
        self.message = label("可连接支持标准心率服务的蓝牙设备。", 14, GREEN)
        self.message.setWordWrap(True)
        box.addWidget(self.message)
        options = row()
        self.notify = Switch("超过设定值时提醒")
        self.notify.setChecked(app.settings.value("notify", True, type=bool))
        options.addWidget(self.notify)
        options.addStretch()
        self.limit = QSpinBox()
        self.limit.setRange(40, 240)
        self.limit.setValue(app.settings.value("limit", 140, type=int))
        self.limit.setButtonSymbols(QSpinBox.NoButtons)
        self.limit.setSuffix(" bpm")
        self.limit.setEnabled(self.notify.isChecked())
        self.notify.toggled.connect(self.limit.setEnabled)
        self.notify.toggled.connect(lambda v: app.settings.setValue("notify", v))
        self.limit.valueChanged.connect(lambda v: app.settings.setValue("limit", v))
        for symbol, action in (("minus", self.limit.stepDown), ("plus", self.limit.stepUp)):
            step = button("", symbol, "square", 34, action)
            step.setFixedWidth(34)
            step.setEnabled(self.notify.isChecked())
            self.notify.toggled.connect(step.setEnabled)
            options.addWidget(step)
            if symbol == "minus":
                options.addWidget(self.limit)
        box.addLayout(options)
        box.addWidget(button("完成", "", "main", 47, self.accept))

    def act(self):
        if self.app.ble:
            self.app.ble.requestInterruption()
            self.action.setEnabled(False)
            self.message.setText("正在断开…")
        else:
            self.app.start_ble(self.devices.currentData())

    def found(self, devices):
        while self.devices.count() > 1:
            self.devices.removeItem(0)
        for service, rssi, name, address in devices:
            self.devices.addItem(f"{name[:20]}   ·   {address[-5:]} " + ("  心率" if service else ""), address)
        self.devices.setCurrentIndex(1 if devices else 0)
        self.message.setText(f"找到{len(devices)}个设备，请选择后连接。" if devices
                             else "未找到设备，请开启心率广播后重新扫描。")

    def state(self, active, connected=False):
        self.devices.setEnabled(not active)
        self.scan.setEnabled(not active)
        self.action.setEnabled(not active or connected)
        self.action.setText("  断开连接" if connected else "  连接设备")


class MainWindow(QMainWindow):
    def __init__(self, camera_only=False, data_dir=None):
        super().__init__()
        self.setWindowTitle("JUMPDET  ·  波比跳训练" + ("  |  摄像头版" if camera_only else ""))
        self.setWindowIcon(icon("logo"))
        self.setMinimumSize(925, 620)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1160, available.width()-30), min(760, available.height()-50))
        self.camera_only = camera_only
        self.worker = self.ble = None
        self.closing = False
        self.bpm = None
        self.last_reading = 0
        self.connected = False
        self.store = None
        folder = Path(data_dir or QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        try:
            folder.mkdir(exist_ok=True, parents=True)
            self.store = History(folder / "sessions.sqlite")
        except (OSError, sqlite3.Error) as error:
            QMessageBox.warning(self, "本地存储不可用", f"本次仅支持手动导出报告。\n{error}")
        self.settings = QSettings(str(folder / "settings.ini"), QSettings.IniFormat)
        container = QWidget()
        self.setCentralWidget(container)
        outer = layout(container, 0)
        bar = QFrame()
        bar.setObjectName("top")
        nav = row(bar, 12, (37, 0, 37, 0))
        logo = label()
        logo.setPixmap(icon("logo").pixmap(36, 36))
        nav.addWidget(logo)
        nav.addWidget(label("JUMPDET", 23, INK, True, "Arial"))
        nav.addSpacing(35)
        self.home_btn = button("训练中心", "pulse", "nav", 72, self.home)
        self.history_btn = button("训练记录", "history", "nav", 72, self.history)
        for b in (self.home_btn, self.history_btn):
            b.setCheckable(True)
            nav.addWidget(b)
        nav.addStretch()
        self.sound = button("", "sound", "square", 39, self.sound_state)
        self.sound.setFixedWidth(41)
        self.sound.setCheckable(True)
        self.sound.setChecked(self.settings.value("sound", True, type=bool))
        self.sound_state()
        nav.addWidget(self.sound)
        self.hr_button = button("连接心率", "heart", "", 39, self.devices)
        nav.addWidget(self.hr_button)
        outer.addWidget(bar)
        self.stack = QStackedWidget()
        self.stack.setContentsMargins(38, 24, 38, 31)
        outer.addWidget(self.stack, 1)
        self.setup = Setup(self)
        self.live = Live(self)
        self.reports = Reports(self)
        self.result = Result(self)
        for page in (self.setup, self.live, self.reports, self.result):
            self.stack.addWidget(page)
        self.device_panel = DevicePanel(self)
        self.countdown = QTimer(self)
        self.countdown.setInterval(1000)
        self.countdown.timeout.connect(self.tick)
        self.pulse = QTimer(self)
        self.pulse.timeout.connect(self.refresh_hr)
        self.pulse.start(1000)
        self.home()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        small = event.size().height() < 710
        self.stack.setContentsMargins(*((26, 12, 26, 15) if small else (38, 24, 38, 31)))
        for b in (self.home_btn, self.history_btn):
            b.setFixedHeight(60 if small else 72)
        for page in (self.setup, self.live):
            page.layout().setSpacing(10 if small else 20)
        self.setup.config.setSpacing(6 if small else 10)
        self.setup.config.setContentsMargins(*((20, 12, 20, 14) if small else (26, 21, 26, 24)))
        self.live.data.setSpacing(6 if small else 10)

    def sound_state(self):
        on = self.sound.isChecked()
        self.sound.setToolTip("关闭声音提示" if on else "开启声音提示")
        self.sound.setIcon(icon("sound" if on else "mute"))
        self.settings.setValue("sound", on)

    def feedback(self, success):
        if not self.sound.isChecked():
            return
        if sys.platform == "win32":
            import winsound
            try:
                winsound.PlaySound("SystemAsterisk" if success else "SystemExclamation",
                                   winsound.SND_ALIAS | winsound.SND_ASYNC)
            except RuntimeError:
                QApplication.beep()
        else:
            QApplication.beep()

    def change_page(self, page, history=False):
        self.stack.setCurrentWidget(page)
        self.home_btn.setChecked(not history)
        self.history_btn.setChecked(history)
        for b in (self.home_btn, self.history_btn, self.hr_button):
            b.setEnabled(page != self.live)
        self.refresh_hr()

    def home(self):
        self.change_page(self.setup)

    def records(self):
        try:
            return self.store.rows() if self.store else []
        except (sqlite3.Error, ValueError) as exc:
            QMessageBox.warning(self, "读取记录失败", str(exc))
            return []

    def history(self):
        self.reports.refresh()
        self.change_page(self.reports, True)

    def remove(self, key):
        try:
            self.store.remove(key)
            self.history()
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "删除失败", str(exc))

    def export(self, rows):
        default = f"波比跳训练_{datetime.now():%Y%m%d_%H%M%S}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出训练记录", default, "CSV文件 (*.csv)")
        if path:
            try:
                export_csv(path, rows)
            except OSError as exc:
                QMessageBox.warning(self, "导出失败", str(exc))
            else:
                QMessageBox.information(self, "导出成功", f"已导出{len(rows)}条记录至\n{path}")

    def show_report(self, r, key, history=False):
        self.result.display(r, key, history)
        self.change_page(self.result, history)

    def open_plan(self, plan):
        if self.worker:
            return
        self.live.reset(plan)
        self.hr_samples = []
        self.simulated = plan.source == "camera" and self.ble is not None and self.ble.address == DEMO
        self.above_limit = False
        self.worker = w = VideoThread(plan, self.setup.skeleton.isChecked())
        w.ready.connect(self.live.ready)
        w.image.connect(self.live.screen.display)
        w.stats.connect(self.live.accept)
        w.finished.connect(self.done)
        self.change_page(self.live)
        w.start()

    def change_overlay(self, checked):
        self.setup.skeleton.setChecked(checked)
        self.settings.setValue("skeleton", checked)
        if self.worker:
            self.worker.skeleton = checked

    def tick(self):
        self.seconds_left -= 1
        if self.seconds_left > 0:
            self.live.action.setText(f"{self.seconds_left} 秒后开始")
            return
        self.countdown.stop()
        self.live.action.setEnabled(True)
        self.begin()

    def begin(self):
        self.worker.begin()
        self.live.finish.setText("结束并查看报告")
        self.live.state.setText("正在识别…")
        self.live.action.setIcon(icon("pause"))
        self.live.action.setText("  暂停")
        self.refresh_hr(sample=True)

    def toggle(self):
        w = self.worker
        if not w or w.cancel.is_set() or not self.live.action.isEnabled():
            return
        if w.started_at is None:
            if w.plan.source == "camera":
                self.seconds_left = 3
                self.live.action.setEnabled(False)
                self.live.action.setText("3 秒后开始")
                self.live.state.setText("请退到全身入镜的位置")
                self.countdown.start()
            else:
                self.begin()
            return
        w.pause(w.pause_at is None)
        self.live.state.setText("已暂停" if w.pause_at else "正在识别…")
        self.live.action.setIcon(icon("play" if w.pause_at else "pause"))
        self.live.action.setText("  继续" if w.pause_at else "  暂停")

    def finish(self):
        self.countdown.stop()
        if self.worker:
            self.live.action.setEnabled(False)
            self.live.finish.setEnabled(False)
            self.live.state.setText("正在结束…")
            self.worker.stop()

    def done(self):
        self.countdown.stop()
        w = self.worker
        self.worker = None
        w.deleteLater()
        self.live.flash.stop()
        self.live.screen.display(None)
        r = w.outcome
        key = None
        if r:
            if self.simulated:
                r["hr_kind"] = "模拟"
            elif self.hr_samples:
                r.update(hr_kind="蓝牙", hr_avg=round(sum(self.hr_samples)/len(self.hr_samples)),
                         hr_max=max(self.hr_samples))
            if self.store and w.plan.source != "sample":
                try:
                    key = self.store.add(r)
                except sqlite3.Error as exc:
                    QMessageBox.warning(self, "记录未保存", f"请在报告页导出CSV。\n{exc}")
        if self.closing:
            self.close()
            return
        if r:
            self.show_report(r, key)
        else:
            self.home()
        if w.error:
            QMessageBox.warning(self, "训练中断" if r else "无法启动", w.error)

    def devices(self):
        self.device_panel.exec_()

    def start_ble(self, address):
        if self.ble:
            return
        panel = self.device_panel
        panel.state(True)
        panel.message.setText("正在连接…" if address else "正在搜索附近的蓝牙设备…")
        self.ble = worker = HeartWorker(address)
        worker.devices.connect(panel.found)
        worker.connected.connect(self.ble_ready)
        worker.reading.connect(self.read_hr)
        worker.error.connect(panel.message.setText)
        worker.finished.connect(self.ble_done)
        worker.start()

    def ble_ready(self):
        self.connected = True
        self.device_panel.state(True, True)
        demo = self.ble.address == DEMO
        self.device_panel.message.setText("已连接模拟设备，数值不计入心率统计。" if demo else "已连接，等待心率数据。")
        self.refresh_hr()

    def ble_done(self):
        if self.ble.isInterruptionRequested():
            self.device_panel.message.setText("已断开连接。")
        self.ble.deleteLater()
        self.ble = None
        self.connected = False
        self.bpm = None
        self.device_panel.state(False)
        self.refresh_hr()
        if self.closing:
            self.close()

    def read_hr(self, bpm):
        self.bpm = bpm or None
        self.last_reading = time.monotonic()
        self.refresh_hr(sample=True)

    def refresh_hr(self, sample=False):
        if time.monotonic() - self.last_reading > 8:
            self.bpm = None
        demo = self.ble is not None and self.ble.address == DEMO
        title = "连接心率"
        if self.connected:
            title = ("模拟 " if demo else "") + (f"{self.bpm} bpm" if self.bpm else "等待心率")
        w = self.worker
        if w and w.plan.source != "camera":
            title = "视频不采集心率"
        self.hr_button.setText("  " + title)
        if not w or w.plan.source != "camera":
            return
        live = self.bpm is not None and self.connected
        self.live.heart.setText(title if live else "—")
        active = w.started_at is not None and w.pause_at is None and not w.cancel.is_set()
        if live and sample and active and not demo:
            self.hr_samples.append(self.bpm)
        panel = self.device_panel
        above = live and active and panel.notify.isChecked() and self.bpm > panel.limit.value()
        self.live.warning.setText(("模拟：" if demo else "") + "已超过心率提醒值" if above else "")
        if above and not self.above_limit:
            self.feedback(False)
        self.above_limit = above

    def closeEvent(self, event):
        if self.worker or self.ble:
            event.ignore()
            self.closing = True
            self.finish()
            if self.ble:
                self.ble.requestInterruption()
            self.setEnabled(False)
            return
        if self.store:
            self.store.db.close()
        self.settings.sync()
        event.accept()


def main(camera_only=False):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setApplicationName("Jumpdet")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if "--self-test" in sys.argv:
        # Offline installation check: no camera, BLE scan, or user history access.
        import tempfile
        if sys.platform == "win32":
            from bleak.backends.winrt.client import BleakClientWinRT
        with tempfile.TemporaryDirectory() as folder:
            window = MainWindow(camera_only, data_dir=folder)
            window.grab()
            job = VideoThread(Plan("sample", "free", 0, fast=True))
            job.begin()
            job.start()
            job.wait()
            window.close()
            if not job.outcome or job.error:
                return 2
            return 0 if job.outcome["end"] == "eof" and len(job.outcome["reps"]) == 1 else 3
    window = MainWindow(camera_only)
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
