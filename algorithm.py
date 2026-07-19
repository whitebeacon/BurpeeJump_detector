"""
波比跳检测算法模块：姿态估计、状态机、计数逻辑（修正版）
- 区分站立与俯卧撑（竖直 vs 水平）
- 跳跃时要求手高于膝盖（手离地）
- 完整动作：站立→蹲下撑地→俯卧撑→恢复蹲姿→跳起，计1次
"""
import time
import math
from collections import deque

import cv2
import mediapipe as mp
import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal

# ========== 可调阈值 ==========
SQUAT_KNEE_ANGLE = 135           # 下蹲膝关节最大角度
STAND_ANGLE = 120                # 腿伸直/髋伸直最小角度
JUMP_DROP_THRESH = 18            # 跳跃落地踝关节下降像素
WRIST_ANKLE_Y_DIST = 120         # 手腕与踝关节y差（手近脚判断）
HEAD_SHOULDER_Y_DIST = 30        # 头与肩y差（身体前倾判断）
STABLE_FRAMES = 2                # 状态切换需连续稳定帧数
BODY_HORIZONTAL_THRESH = 25      # 身体水平时肩‑髋 y 坐标差（像素）
BODY_VERTICAL_ANGLE_THRESH = 30  # 站立时躯干与垂直方向最大偏角（度）
# =============================

heart_rate = None
mp_pose = mp.solutions.pose
pose = mp_pose.Pose(
    static_image_mode=False,
    model_complexity=0,
    smooth_landmarks=True,
    min_detection_confidence=0.5,
    min_tracking_confidence=0.5,
)


def calculate_angle(a, b, c):
    a, b, c = np.array(a), np.array(b), np.array(c)
    ba = a - b
    bc = c - b
    cosine_angle = np.dot(ba, bc) / (np.linalg.norm(ba) * np.linalg.norm(bc) + 1e-6)
    angle = np.arccos(np.clip(cosine_angle, -1.0, 1.0))
    return np.degrees(angle)


def get_landmark_coords(landmarks, idx, shape):
    h, w = shape[:2]
    lm = landmarks[idx]
    return int(lm.x * w), int(lm.y * h)


def body_orientation(landmarks, shape):
    h, w = shape[:2]
    lx = landmarks[11].x * w
    rx = landmarks[12].x * w
    return "side" if abs(rx - lx) < 0.08 * w else "front"


def is_squat(landmarks, shape, orientation):
    """检测下蹲撑地姿态：膝弯曲，手低于膝盖（手触地）"""
    h, w = shape[:2]
    pt = lambda i: get_landmark_coords(landmarks, i, shape)
    if orientation == "front":
        knee_y = (pt(25)[1] + pt(26)[1]) / 2
        wrist_y = (pt(15)[1] + pt(16)[1]) / 2
        left_knee_ang = calculate_angle(pt(23), pt(25), pt(27))
        right_knee_ang = calculate_angle(pt(24), pt(26), pt(28))
        knee_ang = (left_knee_ang + right_knee_ang) / 2
    else:
        use_left = pt(11)[0] < pt(12)[0]
        if use_left:
            knee_y = pt(25)[1]
            wrist_y = pt(15)[1]
            knee_ang = calculate_angle(pt(23), pt(25), pt(27))
        else:
            knee_y = pt(26)[1]
            wrist_y = pt(16)[1]
            knee_ang = calculate_angle(pt(24), pt(26), pt(28))
    return knee_ang < SQUAT_KNEE_ANGLE and wrist_y > knee_y


def is_standing(landmarks, shape, orientation):
    """
    检测直立站立姿态：
    - 膝、髋角度 > STAND_ANGLE（腿伸直）
    - 手腕低于肩膀（手臂下垂）
    - 躯干接近垂直（与垂直方向夹角 < 阈值）
    """
    h, w = shape[:2]
    pt = lambda i: get_landmark_coords(landmarks, i, shape)

    # 计算膝、髋角度（与原来一致）
    if orientation == "front":
        left_knee_ang = calculate_angle(pt(23), pt(25), pt(27))
        right_knee_ang = calculate_angle(pt(24), pt(26), pt(28))
        knee_ang = (left_knee_ang + right_knee_ang) / 2
        left_hip_ang = calculate_angle(pt(11), pt(23), pt(25))
        right_hip_ang = calculate_angle(pt(12), pt(24), pt(26))
        hip_ang = (left_hip_ang + right_hip_ang) / 2
        shoulder_y = (pt(11)[1] + pt(12)[1]) / 2
        wrist_y = (pt(15)[1] + pt(16)[1]) / 2
        # 躯干向量：从髋中点指向肩中点
        hip_mid = np.array([(pt(23)[0] + pt(24)[0]) / 2,
                            (pt(23)[1] + pt(24)[1]) / 2])
        shoulder_mid = np.array([(pt(11)[0] + pt(12)[0]) / 2,
                                 (pt(11)[1] + pt(12)[1]) / 2])
    else:
        use_left = pt(11)[0] < pt(12)[0]
        if use_left:
            knee_ang = calculate_angle(pt(23), pt(25), pt(27))
            hip_ang = calculate_angle(pt(11), pt(23), pt(25))
            shoulder_y = pt(11)[1]
            wrist_y = pt(15)[1]
            hip_mid = np.array(pt(23))
            shoulder_mid = np.array(pt(11))
        else:
            knee_ang = calculate_angle(pt(24), pt(26), pt(28))
            hip_ang = calculate_angle(pt(12), pt(24), pt(26))
            shoulder_y = pt(12)[1]
            wrist_y = pt(16)[1]
            hip_mid = np.array(pt(24))
            shoulder_mid = np.array(pt(12))

    # 关节伸直 & 手臂下垂
    upright = knee_ang > STAND_ANGLE and hip_ang > STAND_ANGLE
    arms_down = wrist_y > shoulder_y

    # 躯干垂直度：计算肩‑髋向量与垂直向下(0,1)的夹角（图像y轴向下）
    torso_vector = shoulder_mid - hip_mid   # 从髋到肩
    # 垂直向下方向向量 (0, 1) 对应图像y增大方向
    vertical = np.array([0, 1])
    # 防止零向量
    if np.linalg.norm(torso_vector) < 1e-6:
        return False
    cos_angle = np.dot(torso_vector, vertical) / np.linalg.norm(torso_vector)
    # 夹角（度）
    angle_from_vertical = np.degrees(np.arccos(np.clip(cos_angle, -1.0, 1.0)))
    is_vertical = angle_from_vertical < BODY_VERTICAL_ANGLE_THRESH

    return upright and arms_down and is_vertical


def is_plank(landmarks, shape, orientation):
    """
    检测俯卧撑姿态（身体水平平行）：
    - 肩‑髋 y 差很小（身体水平）
    - 膝角度 > STAND_ANGLE（腿伸直）
    - 手低于肩膀（撑地），可选：手腕接近地面
    """
    h, w = shape[:2]
    pt = lambda i: get_landmark_coords(landmarks, i, shape)

    if orientation == "front":
        shoulder_mid_y = (pt(11)[1] + pt(12)[1]) / 2
        hip_mid_y = (pt(23)[1] + pt(24)[1]) / 2
        dy = abs(shoulder_mid_y - hip_mid_y)
        knee_ang = (calculate_angle(pt(23), pt(25), pt(27)) +
                    calculate_angle(pt(24), pt(26), pt(28))) / 2
    else:
        use_left = pt(11)[0] < pt(12)[0]
        if use_left:
            shoulder_mid_y = pt(11)[1]
            hip_mid_y = pt(23)[1]
            dy = abs(shoulder_mid_y - hip_mid_y)
            knee_ang = calculate_angle(pt(23), pt(25), pt(27))
        else:
            shoulder_mid_y = pt(12)[1]
            hip_mid_y = pt(24)[1]
            dy = abs(shoulder_mid_y - hip_mid_y)
            knee_ang = calculate_angle(pt(24), pt(26), pt(28))

    # 身体水平且腿伸直
    return dy < BODY_HORIZONTAL_THRESH and knee_ang > STAND_ANGLE


class VideoThread(QThread):
    """视频处理线程，姿态估计 + 五状态机波比跳计数"""
    change_pixmap = pyqtSignal(object)       # 处理后的帧 (BGR) / None 表示结束
    update_stats = pyqtSignal(dict)          # 统计数据

    def __init__(self, cap, video_fps):
        super().__init__()
        self.cap = cap
        self.video_fps = video_fps
        self.running = True
        self.counting_active = False         # 默认暂停计数，等待用户点击"开始运动"
        self.total_count = 0
        self.completion_times = []
        # 状态：0=站立, 1=下蹲撑地, 2=俯卧撑, 3=恢复蹲姿, 4=跳起
        self.state = 0
        self.stable_counter = 0
        self.current_stable_target = -1
        self.ankle_y_history = deque(maxlen=15)
        self.ankle_y_baseline = 0
        self.detected_phase = -1   # 0站 1蹲 2俯卧撑 3跳
        self.phase_hints = []
        self.orientation = "front"

    def get_ankle_y(self, landmarks, shape, orientation):
        pt = lambda i: get_landmark_coords(landmarks, i, shape)
        if orientation == "front":
            return (pt(27)[1] + pt(28)[1]) / 2
        else:
            use_left = pt(11)[0] < pt(12)[0]
            return pt(27)[1] if use_left else pt(28)[1]

    def is_jumping(self, current_ankle_y):
        if len(self.ankle_y_history) < self.ankle_y_history.maxlen:
            return False
        hist_max = max(self.ankle_y_history)
        if hist_max > self.ankle_y_baseline:
            self.ankle_y_baseline = hist_max
        if self.ankle_y_baseline == 0:
            return False
        return (self.ankle_y_baseline - current_ankle_y) > JUMP_DROP_THRESH

    def is_hand_near_ankle(self, landmarks, shape, orientation):
        pt = lambda i: get_landmark_coords(landmarks, i, shape)
        if orientation == "front":
            wrist_y = (pt(15)[1] + pt(16)[1]) / 2
            ankle_y = (pt(27)[1] + pt(28)[1]) / 2
        else:
            use_left = pt(11)[0] < pt(12)[0]
            if use_left:
                wrist_y = pt(15)[1]; ankle_y = pt(27)[1]
            else:
                wrist_y = pt(16)[1]; ankle_y = pt(28)[1]
        return abs(wrist_y - ankle_y) < WRIST_ANKLE_Y_DIST

    def is_head_near_shoulder(self, landmarks, shape, orientation):
        pt = lambda i: get_landmark_coords(landmarks, i, shape)
        nose_y = pt(0)[1]
        if orientation == "front":
            shoulder_y = (pt(11)[1] + pt(12)[1]) / 2
        else:
            use_left = pt(11)[0] < pt(12)[0]
            shoulder_y = pt(11)[1] if use_left else pt(12)[1]
        return abs(nose_y - shoulder_y) < HEAD_SHOULDER_Y_DIST

    def run(self):
        while self.running and self.cap is not None:
            ret, frame = self.cap.read()
            if not ret:
                break

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = pose.process(rgb)
            now = time.time()

            self.completion_times = [t for t in self.completion_times if now - t <= 60]

            self.detected_phase = -1
            self.phase_hints = []

            if results.pose_landmarks:
                landmarks = results.pose_landmarks.landmark
                self.orientation = body_orientation(landmarks, frame.shape)
                ankle_y = self.get_ankle_y(landmarks, frame.shape, self.orientation)
                self.ankle_y_history.append(ankle_y)

                # 各姿态检测
                stand = is_standing(landmarks, frame.shape, self.orientation)
                squat = is_squat(landmarks, frame.shape, self.orientation)
                plank = is_plank(landmarks, frame.shape, self.orientation)
                jumping = self.is_jumping(ankle_y)
                hand_near = self.is_hand_near_ankle(landmarks, frame.shape, self.orientation)
                head_near = self.is_head_near_shoulder(landmarks, frame.shape, self.orientation)

                # 手高于膝盖才允许跳跃（手离地）
                if self.orientation == "front":
                    wrist_y = (get_landmark_coords(landmarks, 15, frame.shape)[1] +
                               get_landmark_coords(landmarks, 16, frame.shape)[1]) / 2
                    knee_y = (get_landmark_coords(landmarks, 25, frame.shape)[1] +
                              get_landmark_coords(landmarks, 26, frame.shape)[1]) / 2
                else:
                    use_left = (get_landmark_coords(landmarks, 11, frame.shape)[0] <
                                get_landmark_coords(landmarks, 12, frame.shape)[0])
                    if use_left:
                        wrist_y = get_landmark_coords(landmarks, 15, frame.shape)[1]
                        knee_y = get_landmark_coords(landmarks, 25, frame.shape)[1]
                    else:
                        wrist_y = get_landmark_coords(landmarks, 16, frame.shape)[1]
                        knee_y = get_landmark_coords(landmarks, 26, frame.shape)[1]
                hands_above_knee = wrist_y < knee_y   # 手高于膝盖（图像中y更小）

                # 有效跳跃：跳跃发生 + 手不近脚 + 头不近肩 + 手高于膝盖
                valid_jump = jumping and not hand_near and not head_near and hands_above_knee

                # 设置检测阶段（用于UI显示，0站立 1蹲 2俯卧撑 3跳）
                if valid_jump:
                    self.detected_phase = 3
                elif plank:
                    self.detected_phase = 2
                elif squat:
                    self.detected_phase = 1
                elif stand:
                    self.detected_phase = 0

                # ========== 五状态机 ==========
                if self.counting_active:
                    target_state = -1
                    if self.state == 0:           # 站立，等待下蹲
                        if squat:
                            target_state = 1
                    elif self.state == 1:         # 下蹲撑地，等待进入俯卧撑
                        if plank:
                            target_state = 2
                    elif self.state == 2:         # 俯卧撑，等待恢复蹲姿
                        if squat:
                            target_state = 3
                    elif self.state == 3:         # 恢复蹲姿，等待跳起
                        if valid_jump:
                            target_state = 4

                    # 稳定帧计数与状态切换
                    if target_state != -1 and target_state != self.state:
                        if target_state == self.current_stable_target:
                            self.stable_counter += 1
                            if self.stable_counter >= STABLE_FRAMES:
                                # 跳起状态完成，计数+1，回到站立
                                if target_state == 4:
                                    self.total_count += 1
                                    self.completion_times.append(now)
                                    self.ankle_y_history.clear()
                                    self.ankle_y_baseline = 0
                                    self.state = 0
                                else:
                                    self.state = target_state
                                self.stable_counter = 0
                                self.current_stable_target = -1
                        else:
                            self.current_stable_target = target_state
                            self.stable_counter = 1
                    else:
                        self.stable_counter = 0
                        self.current_stable_target = -1

                # ========== 动作提示 ==========
                if self.counting_active and self.state == 1 and not plank:
                    # 下蹲后未进入俯卧撑，提示
                    if self.detected_phase == 1:
                        knee_y_val = (get_landmark_coords(landmarks, 25, frame.shape)[1] +
                                      get_landmark_coords(landmarks, 26, frame.shape)[1]) / 2
                        wrist_y_val = (get_landmark_coords(landmarks, 15, frame.shape)[1] +
                                       get_landmark_coords(landmarks, 16, frame.shape)[1]) / 2
                        left_knee = calculate_angle(
                            get_landmark_coords(landmarks, 23, frame.shape),
                            get_landmark_coords(landmarks, 25, frame.shape),
                            get_landmark_coords(landmarks, 27, frame.shape))
                        right_knee = calculate_angle(
                            get_landmark_coords(landmarks, 24, frame.shape),
                            get_landmark_coords(landmarks, 26, frame.shape),
                            get_landmark_coords(landmarks, 28, frame.shape))
                        knee_ang_val = (left_knee + right_knee) / 2
                        if knee_ang_val >= SQUAT_KNEE_ANGLE:
                            self.phase_hints.append("膝盖弯曲不足，请深蹲")
                        if wrist_y_val <= knee_y_val:
                            self.phase_hints.append("双手未触地，手掌应低于膝盖")
                    else:
                        self.phase_hints.append("请进入俯卧撑姿态")
                elif self.counting_active and self.state == 2 and not squat:
                    self.phase_hints.append("请保持身体水平（俯卧撑姿态）")
                elif self.counting_active and self.state == 3 and not valid_jump:
                    self.phase_hints.append("准备跳起，双脚蹬地")
                elif self.counting_active and self.state == 0 and valid_jump:
                    self.phase_hints.append("请先完成下蹲、俯卧撑再跳起")

                mp.solutions.drawing_utils.draw_landmarks(
                    frame, results.pose_landmarks, mp_pose.POSE_CONNECTIONS)
            else:
                self.phase_hints = ["未检测到人体"]

            self.change_pixmap.emit(frame)
            self.update_stats.emit({
                'total': self.total_count,
                'min_count': len(self.completion_times),
                'phase': self.detected_phase,
                'orientation': self.orientation,
                'hints': self.phase_hints.copy()
            })

            time.sleep(max(0, 1.0 / self.video_fps - (time.time() - now)))

        self.change_pixmap.emit(None)
        if self.cap:
            self.cap.release()
            self.cap = None

    def stop(self):
        self.running = False
        self.wait()