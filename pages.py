"""Setup, live recognition, and local training review."""
from pathlib import Path

import cv2
from training import ASSETS, SOURCES, ENDINGS, Plan, clock, pace, preview
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QMovie
from PyQt5.QtWidgets import (QAbstractItemView, QAbstractSpinBox,
                             QDialog, QFileDialog, QHeaderView, QLabel, QMessageBox,
                             QProgressBar, QSpinBox, QTableWidget, QTableWidgetItem, QWidget)

from algorithm import STEPS, CUES
from design import (INK, SUB, GREEN, Guide, Screen, Select, Switch, Tabs, label, button, layout,
                    row, card, icon)


def heading(box, title):
    line = row()
    line.addWidget(label(title, 27, INK, True))
    line.addStretch()
    box.addLayout(line)
    return line


def table(columns):
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(47)
    t.setShowGrid(False)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setCursor(Qt.PointingHandCursor)
    return t


def fill(t, values):
    t.setRowCount(len(values))
    for i, data in enumerate(values):
        for j, value in enumerate(data):
            item = QTableWidgetItem(str(value))
            item.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, j, item)
    t.scrollToTop()


def show_movie(parent):
    d = QDialog(parent)
    d.setWindowTitle("真人动作示范")
    box = layout(d, 14, 20)
    movie = QMovie(str(ASSETS / "burpee_demo.gif"))
    image = QLabel()
    image.setMovie(movie)
    box.addWidget(image)
    for i, cue in enumerate(CUES):
        box.addWidget(label(f"{i+1}    {cue}", 14, INK))
    movie.start()
    d.exec_()


class Setup(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.file = ""
        prefs = app.settings
        self.targets = [prefs.value("reps", 10, type=int), prefs.value("minutes", 5, type=int)]
        outer = layout(self, 20)
        head = heading(outer, "波比跳训练")
        if not app.camera_only:
            self.sample = button("体验示例视频", "play", "", 39,
                                 lambda: app.open_plan(Plan("sample", "free", 0)))
            head.addWidget(self.sample)
        body = row(None, 22)
        outer.addLayout(body, 1)
        hero, content = card(0, 0)
        self.guide = Guide()
        self.guide.real.clicked.connect(lambda: show_movie(self))
        content.addWidget(self.guide)
        body.addWidget(hero, 15)
        panel, config = card((26, 21, 26, 24), 10)
        self.config = config
        body.addWidget(panel, 10)
        config.addWidget(label("训练设置", 20, INK, True))
        config.addStretch()
        config.addWidget(label("画面来源", 14, SUB, True))
        self.source = Tabs([("摄像头", "camera"), ("本地视频", "video")])
        config.addWidget(self.source)
        self.source.setVisible(not app.camera_only)
        self.source.group.idClicked.connect(self.refresh_source)
        self.camera = Select()
        self.camera.addItems(["默认摄像头  ·  0"] + [f"摄像头  ·  {i}" for i in range(1, 8)])
        self.camera.setCurrentIndex(prefs.value("camera", 0, type=int))
        self.camera.setFixedHeight(39)
        config.addWidget(self.camera)
        self.file_picker = button("选择视频文件", "file", "", 39, self.browse)
        config.addWidget(self.file_picker)
        self.fast = Switch("快速分析")
        self.fast.setChecked(prefs.value("fast", False, type=bool))
        self.fast.setToolTip("不等待原速播放，按视频时间统计。")
        config.addStretch()
        config.addWidget(label("训练模式", 14, SUB, True))
        self.mode = Tabs([("定次", ""), ("定时", ""), ("自由", "")], prefs.value("mode", 0, type=int))
        config.addWidget(self.mode)
        self.mode.group.idClicked.connect(self.refresh_goal)
        self.numbers = QWidget()
        amount = layout(self.numbers, 7)
        controls = row(None, 5)
        self.goal = QSpinBox()
        self.goal.setObjectName("goal")
        self.goal.setAlignment(Qt.AlignCenter)
        self.goal.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.goal.setFixedSize(100, 56)
        self.goal.setKeyboardTracking(False)
        self.unit = label("", 15, SUB, True)
        for k in ("minus", "plus"):
            b = button("", k, "square", 42, self.goal.stepUp if k == "plus" else self.goal.stepDown)
            b.setFixedWidth(42)
            b.setToolTip("增加目标" if k == "plus" else "减少目标")
            controls.addWidget(b)
            if k == "minus":
                controls.addStretch()
                controls.addWidget(self.goal)
                controls.addWidget(self.unit)
                controls.addStretch()
        amount.addLayout(controls)
        presets = row(None, 8)
        self.presets = []
        for i in range(4):
            b = button("", style="chip", height=33, slot=lambda _, j=i: self.select_preset(j))
            b.setCheckable(True)
            self.presets.append(b)
            presets.addWidget(b, 1)
        amount.addLayout(presets)
        config.addWidget(self.numbers)
        self.free_info = label("不限次数和时长，随时结束并查看记录。", 14, SUB)
        self.free_info.setMinimumHeight(79)
        self.free_info.setWordWrap(True)
        config.addWidget(self.free_info)
        self.goal.valueChanged.connect(self.update_value)
        config.addStretch()
        extras = row()
        self.skeleton = Switch("显示骨架")
        self.skeleton.setChecked(prefs.value("skeleton", True, type=bool))
        extras.addWidget(self.skeleton)
        extras.addStretch()
        extras.addWidget(self.fast)
        config.addLayout(extras)
        self.start = button("进入预览", "arrow", "main", 52, self.open)
        config.addWidget(self.start)
        self.refresh_source()
        self.refresh_goal()

    def select_preset(self, index):
        self.goal.setValue(self.options[index])
        self.presets[index].setChecked(True)

    def refresh_goal(self):
        m = self.mode.index()
        self.numbers.setVisible(m != 2)
        self.free_info.setVisible(m == 2)
        if m != 2:
            self.options = ((5, 10, 20, 30), (1, 3, 5, 10))[m]
            self.unit.setText(("次", "分钟")[m])
            self.goal.blockSignals(True)
            self.goal.setRange(1, (100, 60)[m])
            self.goal.setValue(self.targets[m])
            self.goal.blockSignals(False)
            self.update_value()

    def update_value(self):
        m = self.mode.index()
        self.targets[m] = self.goal.value()
        for b, n in zip(self.presets, self.options):
            b.setText(str(n) + self.unit.text())
            b.setChecked(n == self.goal.value())

    def refresh_source(self):
        video = self.source.index() == 1
        self.camera.setVisible(not video)
        self.file_picker.setVisible(video)
        self.fast.setVisible(video)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择训练视频", self.file,
                                              "视频文件 (*.mp4 *.mov *.avi *.mkv *.m4v *.webm)")
        if path:
            self.file = path
            self.file_picker.setText("  " + self.fontMetrics().elidedText(Path(path).name, Qt.ElideMiddle, 235))
            self.file_picker.setToolTip(path)
        return bool(path)

    def open(self):
        m = self.mode.index()
        video = self.source.index() == 1
        if video and not Path(self.file).is_file() and not self.browse():
            return
        plan = Plan("video" if video else "camera", ("count", "time", "free")[m],
                    (self.targets[0], self.targets[1]*60, 0)[m], self.camera.currentIndex(),
                    self.file if video else "", video and self.fast.isChecked())
        for k, v in dict(mode=m, camera=plan.camera, minutes=self.targets[1], reps=self.targets[0],
                         fast=self.fast.isChecked(), skeleton=self.skeleton.isChecked()).items():
            self.app.settings.setValue(k, v)
        self.app.open_plan(plan)


class Live(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        outer = layout(self, 20)
        top = heading(outer, "训练监测")
        self.caption = label("", 15, SUB, True)
        top.addWidget(self.caption)
        body = row(None, 20)
        outer.addLayout(body, 1)
        panel, left = card(14, 12)
        body.addWidget(panel, 18)
        self.screen = Screen()
        left.addWidget(self.screen, 1)
        tools = row(None, 10, (6, 0, 6, 3))
        self.state = label("", 14, GREEN, True)
        tools.addWidget(self.state)
        tools.addStretch()
        self.overlay = Switch("显示骨架")
        self.overlay.clicked.connect(app.change_overlay)
        tools.addWidget(self.overlay)
        left.addLayout(tools)
        right, data = card((24, 18, 24, 23), 10)
        body.addWidget(right, 9)
        self.goal = label("", 16, SUB, True)
        data.addWidget(self.goal)
        self.count = label("0", 71, INK, True, "Segoe UI")
        line = row()
        line.addWidget(self.count)
        line.addWidget(label("次", 17, SUB, True))
        line.addStretch()
        data.addLayout(line)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(8)
        self.progress.setTextVisible(False)
        data.addWidget(self.progress)
        data.addStretch()
        self.time = self.metric(data, "用时")
        self.rate = self.metric(data, "平均频次")
        self.heart_row = QWidget()
        self.heart = self.metric(layout(self.heart_row, 0), "心率")
        data.addWidget(self.heart_row)
        self.warning = label("", 14, "#BA472A", True)
        data.addWidget(self.warning)
        data.addStretch()
        self.step = label("", 17, GREEN, True)
        self.cue = label("", 14, SUB)
        self.cue.setWordWrap(True)
        self.cue.setMinimumHeight(44)
        data.addWidget(self.step)
        data.addWidget(self.cue)
        data.addStretch()
        self.action = button("开始训练", "play", "main", 50, app.toggle)
        self.finish = button("返回设置", "", "", 42, app.finish)
        data.addWidget(self.action)
        data.addWidget(self.finish)
        self.data = data
        self.flash = QTimer(self)
        self.flash.setSingleShot(True)
        self.flash.timeout.connect(self.instruct)

    @staticmethod
    def metric(parent, title):
        box = row()
        box.addWidget(label(title, 14, SUB))
        box.addStretch()
        value = label("", 17, INK, True)
        box.addWidget(value)
        parent.addLayout(box)
        return value

    def reset(self, plan):
        self.plan = plan
        self.total = 0
        self.flash.stop()
        self.screen.display(None)
        self.caption.setText(SOURCES[plan.source] + ("   /   快速分析" if plan.fast else ""))
        self.state.setText("正在准备识别引擎…")
        self.goal.setText(plan.goal)
        self.time.setText("00:00")
        self.rate.setText("—")
        self.count.setText("0")
        self.heart_row.setVisible(plan.source == "camera")
        self.heart.setText("—")
        self.warning.clear()
        self.warning.setVisible(plan.source == "camera")
        self.progress.setValue(0)
        self.progress.setVisible(plan.mode != "free")
        self.step.setText("准备开始")
        self.cue.setText("请侧对镜头，保持全身入镜。" if plan.source == "camera"
                         else "预览停在首帧，开始后按视频时间计数。")
        self.action.setEnabled(False)
        self.action.setText("  开始训练" if plan.source == "camera" else "  开始分析")
        self.action.setIcon(icon("play"))
        self.finish.setText("返回设置")
        self.finish.setEnabled(True)
        self.overlay.setChecked(self.app.setup.skeleton.isChecked())

    def ready(self, duration):
        self.total = duration
        self.action.setEnabled(True)
        self.state.setText("摄像头已就绪" if self.plan.source == "camera"
                           else "视频已就绪" + (f"  ·  时长 {clock(duration)}" if duration else ""))

    def accept(self, d):
        self.latest = d
        n, t = d["count"], d["elapsed"]
        self.count.setText(str(n))
        self.progress.setValue(int(100*self.plan.progress(n, t)))
        self.time.setText(clock(t) + (" / " + clock(self.plan.target) if self.plan.mode == "time" else ""))
        self.rate.setText(f"{60*n/t:.1f} 次/分" if t and n else "—")
        if self.app.worker and self.app.worker.pause_at is None:
            status = "正在跟踪" if d["tracked"] else "未能跟踪完整姿态"
            if self.total:
                status += f"     {clock(t)} / {clock(self.total)}"
            self.state.setText(status)
        if d["counted"] or d["missed"]:
            self.step.setText(f"完成第{n}次" if d["counted"] else "动作未完成")
            self.cue.setText("落地后，准备下一次动作。" if d["counted"] else "请依次完成撑地、支撑、回蹲和跳起。")
            self.flash.start(750)
            if not self.plan.fast:
                self.app.feedback(d["counted"])
        if not self.flash.isActive():
            self.instruct()

    def instruct(self):
        d = self.latest
        i = d["step"]
        self.step.setText(f"{i+1} / 4    {STEPS[i]}" if d["tracked"] else "检查取景范围")
        self.cue.setText(CUES[i] if d["tracked"] else "确保肩、手腕、膝盖和脚踝清晰可见。")


class Reports(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = layout(self, 19)
        top = heading(box, "训练记录")
        self.filter = Tabs([("全部", ""), ("摄像头", ""), ("视频", "")])
        self.filter.setFixedWidth(269)
        self.filter.group.idClicked.connect(self.refresh)
        if not app.camera_only:
            top.addWidget(self.filter)
        self.download = button("导出CSV", "export", "", 42, lambda: app.export(self.records))
        top.addWidget(self.download)
        details, content = card(24, 16)
        box.addWidget(details, 1)
        self.summary = label("", 16, INK, True)
        content.addWidget(self.summary)
        self.grid = table(["开始时间", "来源", "目标", "次数", "时长", "状态", ""])
        self.grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.grid.cellClicked.connect(self.show_record)
        content.addWidget(self.grid)
        self.empty = label("还没有训练记录", 19, SUB, True)
        self.empty.setAlignment(Qt.AlignCenter)
        content.addWidget(self.empty, 1)
        tip = row()
        tip.addWidget(label("记录保存在本机，示例视频不写入历史。", 13, SUB))
        tip.addStretch()
        tip.addWidget(button("新建训练", "plus", "dark", 42, app.home))
        content.addLayout(tip)

    def show_record(self, index, col):
        key, r = self.records[index]
        self.app.show_report(r, key, True)

    def refresh(self):
        source = "camera" if self.app.camera_only else ("", "camera", "video")[self.filter.index()]
        self.records = [(key, r) for key, r in self.app.records()
                        if not source or r["plan"]["source"] == source]
        n = len(self.records)
        self.download.setEnabled(n > 0)
        self.grid.setVisible(n > 0)
        self.empty.setVisible(n == 0)
        self.summary.setVisible(n > 0)
        count = sum(len(r["reps"]) for _, r in self.records)
        duration = sum(r["elapsed"] for _, r in self.records)
        self.summary.setText(f"{n}条记录      /      共{count}次      /      {clock(duration)}")
        fill(self.grid, [(r["date"], SOURCES[r["plan"]["source"]], Plan(**r["plan"]).goal,
                          len(r["reps"]), clock(r["elapsed"]), ENDINGS[r["end"]], "查看详情  ›")
                         for _, r in self.records])


class Result(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        box = layout(self, 18)
        top = heading(box, "训练报告")
        self.delete = button("删除记录", "", "danger", 40, self.remove)
        top.addWidget(self.delete)
        top.addWidget(button("导出CSV", "export", "", 40, lambda: app.export([(self.key, self.record)])))
        panel, content = card((24, 17, 24, 17))
        box.addWidget(panel)
        self.info = label("", 15, GREEN, True)
        content.addWidget(self.info)
        metrics = row()
        self.values = []
        for name in ["完整动作", "训练时长", "平均频次", "姿态可跟踪帧", "平均 / 最高心率"]:
            col = layout(None, 3)
            value = label("", 23, INK, True)
            self.values.append(value)
            col.addWidget(value)
            col.addWidget(label(name, 13, SUB))
            metrics.addLayout(col, 1)
        content.addLayout(metrics)
        area = row(None, 18)
        box.addLayout(area, 1)
        times, listing = card(18, 10)
        area.addWidget(times, 11)
        listing.addWidget(label("动作明细", 17, INK, True))
        self.log = table(["次数", "计数时刻", "距上一次"])
        self.log.cellClicked.connect(self.review)
        listing.addWidget(self.log)
        self.none = label("未识别到完整动作", 16, SUB)
        self.none.setAlignment(Qt.AlignCenter)
        listing.addWidget(self.none, 1)
        side, note = card(18, 9)
        area.addWidget(side, 10)
        self.title = label("", 17, INK, True)
        note.addWidget(self.title)
        self.image = Screen()
        note.addWidget(self.image, 1)
        self.comments = label("", 14, SUB)
        self.comments.setWordWrap(True)
        note.addWidget(self.comments)
        self.spacer = QWidget()
        note.addWidget(self.spacer, 1)
        foot = row()
        self.back = button("返回设置", "back", "", 48, self.leave)
        foot.addWidget(self.back)
        foot.addStretch()
        self.again = button("再来一组", "retry", "main", 48, self.repeat)
        self.again.setMinimumWidth(195)
        foot.addWidget(self.again)
        box.addLayout(foot)

    def display(self, r, key, history):
        self.key, self.record, self.from_history = key, r, history
        self.plan = p = Plan(**r["plan"])
        self.delete.setVisible(key is not None)
        self.back.setText("  返回记录" if history else "  返回设置")
        self.again.setText("  再来一组" if p.source == "camera" else "  重新分析")
        src = SOURCES[p.source]
        if p.source == "sample":
            src += "（不计入记录）"
        self.info.setText(f"{src}     /     {p.goal}     /     {ENDINGS[r['end']]}     ·     {r['date']}")
        hr = f"{r['hr_avg']} / {r['hr_max']}" if r["hr_avg"] else "—"
        if r["hr_kind"] == "模拟":
            hr = "模拟 · 未统计"
        times = r["reps"]
        for w, value in zip(self.values, (f"{len(times)}次", clock(r["elapsed"]), f"{pace(r)}次/分",
                                         f"{r['tracked']/r['frames']:.1%}", hr)):
            w.setText(value)
        self.none.setVisible(not times)
        self.log.setVisible(bool(times))
        fill(self.log, [(i+1, f"{t:.2f}秒", f"{t-times[i-1]:.2f}秒" if i else "—")
                        for i, t in enumerate(times)])
        review = bool(times and p.source != "camera")
        self.image.setVisible(review)
        self.spacer.setVisible(not review)
        if review:
            self.log.selectRow(0)
            self.review(0)
        else:
            self.title.setText("训练反馈")
            if r["tracked"] / r["frames"] < .7:
                text = "较多画面未能跟踪完整姿态。调整机位，让手脚始终留在取景框内。"
            elif not times:
                text = "没有记录到完整的四步动作。可先回到训练设置，点选各阶段查看示范。"
            elif len(times) >= 2:
                text = f"相邻两次计数平均间隔{(times[-1]-times[0])/(len(times)-1):.1f}秒。"
            else:
                text = f"第一个完整动作在{times[0]:.1f}秒时完成。"
            self.comments.setText(text + "\n\n可跟踪帧表示关键点清晰的画面占比，不代表计数准确率。")

    def review(self, index, column=0):
        if self.plan.source == "camera":
            return
        self.title.setText(f"计数画面   /   第{index+1}次")
        frame = None
        if Path(self.plan.input).is_file():
            cap = cv2.VideoCapture(self.plan.input)
            try:
                cap.set(cv2.CAP_PROP_POS_FRAMES, self.record["rep_frames"][index])
                ok, frame = cap.read()
            finally:
                cap.release()
        self.image.display(preview(frame) if frame is not None else None)
        self.comments.setText("选择左侧记录，查看对应视频帧。" if frame is not None
                              else "原视频已移动或无法解码，不能查看画面。")

    def remove(self):
        if QMessageBox.question(self, "删除记录", "从本机删除这条训练记录？原视频不受影响。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.app.remove(self.key)

    def leave(self):
        if self.from_history:
            self.app.history()
        else:
            self.app.home()

    def repeat(self):
        if self.plan.source == "video" and not Path(self.plan.path).is_file():
            QMessageBox.information(self, "视频已移动", "请返回设置，重新选择原视频。")
            return
        self.app.open_plan(self.plan)
