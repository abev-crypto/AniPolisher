import json
import os
import maya.cmds as cmds
import maya.plugin.timeSliderBookmark.timeSliderBookmark as timeSliderBookmark
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin
from PySide2 import QtWidgets, QtCore, QtGui
import shiboken2
import maya.OpenMayaUI as omui
import traceback
import maya.mel as mm
from functools import partial
from functools import wraps
import time
import math
import random

'''
TODO
右クリックで簡易オプション？
クリーンアップコマンドBU
右クリックで次フレーム移動 位置合わせ
ブックマークに名前
スライダ内での 簡単な選択 シュリンクとか レンジ操作
倍に
簡易Picker
TweenMachine？
ブックマーク事に書き出し？ゲームエクスポータのアニメーションクリップにブックマークをセット？
クリップからBM 反対もできたらいいかも！
json書き出し 読み込みでオフセットかけられるように？ クリップ変換行けたらいらんかも
CFを中心に一定の範囲をレンジに
フィールドを+10できるように
固定範囲選択
レンジを操作するとCFが何故か移動している
レンジ以外のキーを削除？して間を埋める？
レンジ編集うまくいかない
やっぱレイヤーのウィジェット合ったほうが、、、作成と全マージだけでも
'''

mid_val = 128
hi_val = 179
high_but_col = 130
high_but_tex = 42
def_but_col = 93
x_but_col = [hi_val, mid_val, mid_val]
y_but_col = [mid_val, hi_val, mid_val]
z_but_col = [mid_val, mid_val, hi_val]
window_name = "AniPolisher"
col_presets = ["#919a95", "#9c6e67", "#3c313d", "#c2b8af"]

def get_maya_main_window():
    main_window_ptr = omui.MQtUtil.mainWindow()
    return shiboken2.wrapInstance(int(main_window_ptr), QtWidgets.QMainWindow)

def undo_chunk(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        cmds.undoInfo(openChunk=True)
        try:
            return func(*args, **kwargs)
        finally:
            cmds.undoInfo(closeChunk=True)
    return wrapper

class AniPolisher(MayaQWidgetDockableMixin, QtWidgets.QMainWindow):
    def __init__(self, parent=get_maya_main_window()):
        super(AniPolisher, self).__init__(parent)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)

        self.setObjectName(window_name)
        self.setWindowTitle(window_name)
        self.setFixedSize(160, 540)  
        self.setContentsMargins(0, 0, 0, 0)
        flags = self.windowFlags() ^ QtCore.Qt.WindowContextHelpButtonHint
        self.setWindowFlags(flags)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, 1)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # フレーム入力 + ALLボタン
        h_layout1 = QtWidgets.QHBoxLayout()
        self.frame_input = SlideLineEdit()
        self.frame_input.setFocusPolicy(QtCore.Qt.NoFocus)
        self.frame_input.setFixedWidth(80)
        self.frame_input.setPlaceholderText("Frame")
        self.getframe_button = QtWidgets.QPushButton("G")
        self.all_button = QtWidgets.QPushButton("ALL")
        self.getframe_button.setFixedWidth(25)
        self.all_button.setFixedWidth(25)
        self.getframe_button.clicked.connect(lambda: self.frame_input.setText(str(self.get_start_frame(getCurrent=True))))
        self.all_button.clicked.connect(lambda: self.execute_snap("all"))

        h_layout1.addWidget(self.frame_input)
        h_layout1.addWidget(self.getframe_button)
        h_layout1.addWidget(self.all_button)
        layout.addLayout(h_layout1)

        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItems(["MatchTransform", "Delete", "Zero", "FlattenKeys", "Immediate"])
        layout.addWidget(self.mode_combo)

        self.num_input = SlideLineEdit()
        self.num_input.setFocusPolicy(QtCore.Qt.NoFocus)
        self.num_input.setFixedWidth(80)
        self.num_input.setText(str(0))
        self.num_input.setVisible(False)
        num_layout = QtWidgets.QHBoxLayout()
        
        self.num_buts = []
        def create_num_but(st):
            nb = QtWidgets.QPushButton(st)
            nb.setFixedSize(20, 20)
            nb.setVisible(False)
            nb.setToolTip("フィールドに入力\nShift 加算\nAlt 減算\nAlt + Shift 乗算")
            def calc(num):
                modifiers = QtWidgets.QApplication.keyboardModifiers()
                alt_pressed = modifiers & QtCore.Qt.AltModifier
                shift_pressed = modifiers & QtCore.Qt.ShiftModifier
                if shift_pressed and alt_pressed:
                    self.num_input.setText(str(int(self.num_input.text()) * num))
                elif alt_pressed:
                    self.num_input.setText(str(int(self.num_input.text()) - num))
                elif shift_pressed:
                    self.num_input.setText(str(int(self.num_input.text()) + num))
                else:
                    self.num_input.setText(str(num))
            nb.clicked.connect(lambda : calc(int(st)))
            self.num_buts += [nb]
            num_layout.addWidget(nb)
        create_num_but("0")
        create_num_but("1")
        create_num_but("2")
        create_num_but("5")
        create_num_but("10")
        create_num_but("45")
        create_num_but("90")
        create_num_but("180")
        def toggle_extra_layout(index):
            v = False
            self.change_tooltip()
            if index == 4:
                v = True
            self.num_input.setVisible(v)
            for nb in self.num_buts:
                nb.setVisible(v)
            
        self.mode_combo.currentIndexChanged.connect(toggle_extra_layout)

        layout.addWidget(self.num_input)
        layout.addLayout(num_layout)

        # 移動だけ合わせる
        self.move_button = QtWidgets.QPushButton("TALL")
        self.move_button.clicked.connect(lambda: self.execute_snap("translate"))

        # 移動XYZ (横並び, 色付き)
        move_layout = QtWidgets.QHBoxLayout()
        self.tx_button = self.create_colored_button("TX", x_but_col, lambda: self.execute_snap("tx"))
        self.ty_button = self.create_colored_button("TY", y_but_col, lambda: self.execute_snap("ty"))
        self.tz_button = self.create_colored_button("TZ", z_but_col, lambda: self.execute_snap("tz"))
        
        move_layout.addWidget(self.move_button)
        move_layout.addWidget(self.tx_button)
        move_layout.addWidget(self.ty_button)
        move_layout.addWidget(self.tz_button)
        layout.addLayout(move_layout)

        # 回転だけ合わせる
        self.rotate_button = QtWidgets.QPushButton("RALL")
        self.rotate_button.clicked.connect(lambda: self.execute_snap("rotate"))

        # 回転XYZ (横並び, 色付き)
        rotate_layout = QtWidgets.QHBoxLayout()
        self.rx_button = self.create_colored_button("RX", x_but_col, lambda: self.execute_snap("rx"))
        self.ry_button = self.create_colored_button("RY", y_but_col, lambda: self.execute_snap("ry"))
        self.rz_button = self.create_colored_button("RZ", z_but_col, lambda: self.execute_snap("rz"))

        rotate_layout.addWidget(self.rotate_button)
        rotate_layout.addWidget(self.rx_button)
        rotate_layout.addWidget(self.ry_button)
        rotate_layout.addWidget(self.rz_button)
        layout.addLayout(rotate_layout)

        self.change_tooltip()
        
        self.presets = []
        self.loadBookmark()
        
        self.listWidget = QtWidgets.QListWidget()
        layout.addWidget(self.listWidget)
        
        range_layout = QtWidgets.QHBoxLayout()
        self.saveButton = QtWidgets.QPushButton("Load")
        self.saveButton.setToolTip("現在のレンジを保存\nAlt ブックマーク再ロード")
        self.rangeSelButton = QtWidgets.QPushButton("S")
        self.rangeSelButton.setToolTip("レンジ範囲のキーを選択\nAlt 移動\nShift 回転\nShift + Alt 移動回転")
        self.rangeSelButton.setFixedWidth(25)
        self.rangeEditButton = QtWidgets.QPushButton("E")
        self.rangeEditButton.setToolTip("現在のレンジを編集\nAlt 開始フレームの若い順にソート\nShift 現在のレンジを削除\nShift + Alt すべて削除")
        self.rangeEditButton.setFixedWidth(25)
        self.rangeNextButton = QtWidgets.QPushButton(">")
        self.rangeNextButton.setToolTip("次のブックマークへ\nAlt レンジ縮小\nShift レンジ拡大\nShift + Alt 現在のレンジにフォーカス\nCtrl レンジの終わりを現在フレームに")
        self.rangeNextButton.setFixedWidth(25)
        self.rangPrevButton = QtWidgets.QPushButton("<")
        self.rangPrevButton.setToolTip("前のブックマークへ\nAlt レンジ縮小\nShift レンジ拡大\nShift + Alt 現在のレンジにフォーカス\nCtrl レンジの頭を現在フレームに")
        self.rangPrevButton.setFixedWidth(25)
        range_layout.addWidget(self.saveButton)
        range_layout.addWidget(self.rangPrevButton)
        range_layout.addWidget(self.rangeNextButton)
        range_layout.addWidget(self.rangeSelButton)
        range_layout.addWidget(self.rangeEditButton)

        layout.addLayout(range_layout)
        
        self.saveButton.clicked.connect(self.saverange)
        self.rangeNextButton.clicked.connect(self.nextrange)
        self.rangPrevButton.clicked.connect(self.prevrange)
        self.rangeSelButton.clicked.connect(self.sel_key_presets)
        self.rangeEditButton.clicked.connect(self.editrange)
        self.listWidget.itemClicked.connect(self.restore_preset)

        self.update_list_widget()

        # 一時的にキーを保存する変数
        self.stored_keyframes = {}
        self.stored_obj = []
        self.locators = []

        clearKey_layout = QtWidgets.QHBoxLayout()
        self.get_button = QtWidgets.QPushButton("G")
        self.get_button.setToolTip("選択物のキーが打たれているフレームを保存\nAlt オブジェクト毎に")
        self.get_button.setFixedWidth(25)
        self.editkeys_button = QtWidgets.QPushButton("E")
        self.editkeys_button.setToolTip("保存したフレームを編集/適応")
        self.editkeys_button.setFixedWidth(25)
        self.set_button = QtWidgets.QPushButton("Reduct")
        self.set_button.setToolTip("保存フレーム以外を削除")

        clearKey_layout.addWidget(self.get_button)
        clearKey_layout.addWidget(self.editkeys_button)
        clearKey_layout.addWidget(self.set_button)
        layout.addLayout(clearKey_layout)

        # ボタンイベント
        self.get_button.clicked.connect(self.get_keyframes)
        self.set_button.clicked.connect(self.set_keyframes)
        self.editkeys_button.clicked.connect(self.edit_keyframes)

        self.nudge_input = SlideLineEdit()
        self.nudge_input.setFocusPolicy(QtCore.Qt.NoFocus)
        self.nudge_input.setFixedWidth(80)
        self.nudge_input.setPlaceholderText("Nudge")
        self.nudge_input.setText("1")
        self.nudgeMinus_button = QtWidgets.QPushButton("<<")
        self.nudgeMinus_button.setToolTip("現在フレームにキーがあれば-N移動\nなければ現在フレームを前のキーに移動\n- Ctrlで次のキー1つ現在フレームに移動\nAlt 以前削除\nShift 以前を押し出し\nShift + Alt 以降を引き出し\nCtrl + Alt + Shift 以降を以前のフレーム前まで引き出し")
        self.nudgePulse_button = QtWidgets.QPushButton(">>")
        self.nudgePulse_button.setToolTip("現在フレームにキーがあればN移動\nなければ現在フレームを次のキーに移動\n- Ctrlで前のキー1つ現在フレームに移動\nAlt 以降削除\nShift 以降を押し出し\nShift + Alt 以前を引き出し\nCtrl + Alt + Shift 以前を以降のフレーム前まで引き出し")
        self.nudgeMinus_button.setFixedSize(30, 20)
        self.nudgePulse_button.setFixedSize(30, 20)

        nudge_layout = QtWidgets.QHBoxLayout()
        nudge_layout.addWidget(self.nudge_input)
        nudge_layout.addWidget(self.nudgeMinus_button)
        nudge_layout.addWidget(self.nudgePulse_button)

        self.nudgeMinus_button.clicked.connect(lambda : self.nudge_keys(-int(self.nudge_input.text())))
        self.nudgePulse_button.clicked.connect(lambda : self.nudge_keys(int(self.nudge_input.text())))

        self.trail_button = QtWidgets.QPushButton("Trail")
        self.trail_button.setToolTip("Shift トレイルオプション\nAlt トレイル全削除")
        self.graph_button = QtWidgets.QPushButton("Graph")
        self.graph_button.setToolTip("Show Window")
        self.hik_button = QtWidgets.QPushButton("HIK")
        self.hik_button.setToolTip("Show Window")
        self.selHik_button = QtWidgets.QPushButton("SelHIK")
        self.selHik_button.setToolTip("すべてのHIKオブジェクトを選択\nAlt IKBlendT 1 選択")
        self.delAnim_button = QtWidgets.QPushButton("DelAnim")
        self.delAnim_button.setToolTip("キー削除\nShift レンジ削除\nShift + Alt 全削除\nAlt Transformキー以外削除")
        self.cleanUp_button = QtWidgets.QPushButton("Clean")
        self.other_button = QtWidgets.QPushButton("Other")
        self.zeroKey_button = QtWidgets.QPushButton("ZeroKey")
        self.hierarchy_button = QtWidgets.QPushButton("Hierarchy")
        self.hierarchy_button.setToolTip("階層選択")
        self.locator_button = QtWidgets.QPushButton("Locator")
        self.locator_button.setToolTip("選択物毎にロケータを同じ位置に作成/削除\nAlt 選択のコレで作成したロケータがあれば移動マッチ\nShift 回転マッチ\nShift + Alt 移動回転マッチ")

        trail_layout = QtWidgets.QHBoxLayout()
        trail_layout.addWidget(self.trail_button)
        trail_layout.addWidget(self.locator_button)

        window_layout = QtWidgets.QHBoxLayout()
        window_layout.addWidget(self.graph_button)
        window_layout.addWidget(self.hik_button)

        sel_layout = QtWidgets.QHBoxLayout()
        sel_layout.addWidget(self.selHik_button)
        sel_layout.addWidget(self.hierarchy_button)

        layout.addLayout(nudge_layout)
        layout.addLayout(window_layout)
        layout.addLayout(trail_layout)
        layout.addLayout(sel_layout)

        del_layout = QtWidgets.QHBoxLayout()
        del_layout.addWidget(self.delAnim_button)
        del_layout.addWidget(self.zeroKey_button)
        layout.addLayout(del_layout)

        menu_layout = QtWidgets.QHBoxLayout()
        menu_layout.addWidget(self.other_button)
        menu_layout.addWidget(self.cleanUp_button)
        layout.addLayout(menu_layout)

        self.graph_button.clicked.connect(lambda : mm.eval("GraphEditor"))
        self.hik_button.clicked.connect(lambda : mm.eval("HIKCharacterControlsTool"))
        self.trail_button.clicked.connect(self.motion_trails)
        self.locator_button.clicked.connect(self.create_locators_with_match_transform)
        self.selHik_button.clicked.connect(sel_all_hik)
        self.hierarchy_button.clicked.connect(lambda : cmds.select(hierarchy=True))
        self.delAnim_button.clicked.connect(delete_non_transform_keys)
        self.zeroKey_button.clicked.connect(set_zero_keys)

        self.other_menu = QtWidgets.QMenu(self.other_button)
        self.ariAniKeyCycle_action = QtWidgets.QAction("AriAniKeyCycle", self.other_button)
        self.ariAniKeyCycle_action.triggered.connect(lambda : mm.eval("AriAniKeyCycle"))
        self.other_menu.addAction(self.ariAniKeyCycle_action)
        self.butterworth_action = QtWidgets.QAction("Butterworth", self.other_button)
        self.butterworth_action.triggered.connect(lambda : mm.eval("performButterworth 4 graphEditor1GraphEd"))
        self.other_menu.addAction(self.butterworth_action)
        self.autotangent_action = QtWidgets.QAction("AutoTangent", self.other_button)
        self.autotangent_action.triggered.connect(self.apply_auto_tangent)
        self.other_menu.addAction(self.autotangent_action)
        self.gaming_action = QtWidgets.QAction("GamingMode", self.other_button)
        self.gaming_action.triggered.connect(self.color_theme)
        self.other_menu.addAction(self.gaming_action)
        self.other_button.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.other_button.customContextMenuRequested.connect(lambda p :self.other_menu.exec_(self.other_button.mapToGlobal(p)))

        self.cleanup_menu = QtWidgets.QMenu(self.cleanUp_button)
        self.eulerFilter_action = QtWidgets.QAction("EulerFilter", self.cleanUp_button)
        self.eulerFilter_action.triggered.connect(self.apply_euler_filter)
        self.cleanup_menu.addAction(self.eulerFilter_action)
        self.independentEuler_action = QtWidgets.QAction("IndependentEuler", self.cleanUp_button)
        self.independentEuler_action.triggered.connect(self.apply_independent_euler)
        self.cleanup_menu.addAction(self.independentEuler_action)
        self.infinityCycle = QtWidgets.QAction("InfinityCycle", self.cleanUp_button)
        self.infinityCycle.triggered.connect(self.apply_infinity_cycle)
        self.cleanup_menu.addAction(self.infinityCycle)
        self.cleanUp_button.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.cleanUp_button.customContextMenuRequested.connect(lambda p :self.cleanup_menu.exec_(self.cleanUp_button.mapToGlobal(p)))

        self.central_widget = QtWidgets.QWidget()
        self.central_widget.setLayout(layout)
        self.setCentralWidget(self.central_widget)

        self.timer = QtCore.QTimer()
        self.color_theme_active = False
        
    def change_tooltip(self):
        fd = "\nAlt 1F前\nShift 1F後\nCtrl + Alt タイムレンジの開始\nCtrl + Shift タイムレンジの終了\n右クリック +次フレームに移動"
        frame_description = "\n装飾キーでフィールドF以外を参照{}\nCtrl + Alt + Shift レンジ開始から終了を指定".format(fd)
        self.getframe_button.setToolTip("現在F自動入力" + fd)
        if self.mode_combo.currentIndex() == 0:
            def tip(st):
                return "フィールドFの{}に現在Fを一致".format(st) + frame_description
        elif self.mode_combo.currentIndex() == 1:
            def tip(st):
                return "フィールドFから現在F間の{}キーを削除".format(st) + frame_description
        elif self.mode_combo.currentIndex() == 2:
            def tip(st):
                return "フィールドFから現在F間の{}キーを0に".format(st) + frame_description
        elif self.mode_combo.currentIndex() == 3:
            def tip(st):
                return "フィールドFから現在F間をフィールドFの{}に揃える".format(st) + frame_description
        elif self.mode_combo.currentIndex() == 4:
            def tip(st):
                return "フィールドFから現在F間の{}をその値に設定".format(st) + frame_description
        self.all_button.setToolTip(tip("移動回転"))
        self.move_button.setToolTip(tip("移動"))
        self.tx_button.setToolTip(tip("X移動"))
        self.ty_button.setToolTip(tip("Y移動"))
        self.tz_button.setToolTip(tip("Z移動"))
        self.rotate_button.setToolTip(tip("回転"))
        self.rx_button.setToolTip(tip("X回転"))
        self.ry_button.setToolTip(tip("Y回転"))
        self.rz_button.setToolTip(tip("Z回転"))

    def color_theme(self):
        def change_color():
            self.central_widget.setStyleSheet("QPushButton { background-color: "+change_gradient()+"; }")
        if self.color_theme_active:
            self.color_theme_active = False
            self.timer.stop()
        else:
            self.color_theme_active = True
            self.timer.timeout.connect(change_color)
            self.timer.start(20)

    @undo_chunk
    def apply_euler_filter(self):
        selection = cmds.ls(selection=True)
        if not selection:
            return
        for obj in selection:
            anim_curves = cmds.listConnections(obj, type='animCurve')
            if anim_curves:
                cmds.filterCurve(anim_curves)

    def apply_auto_tangent(self):
        selection = cmds.ls(selection=True)
        if not selection:
            return
        cmds.keyTangent(selection, itt='auto', ott='auto')

    def apply_independent_euler(self):
        selection = cmds.ls(selection=True)
        if not selection:
            return
        cmds.rotationInterpolation(selection, convert=1)  # 1 = Independent Euler

    @undo_chunk
    def apply_infinity_cycle(self):
        selection = cmds.ls(selection=True)
        if not selection:
            return
        for obj in selection:
            anim_curves = cmds.listConnections(obj, type='animCurve')
            if anim_curves:
                cmds.setAttr(anim_curves[0] + ".preInfinity", 3)  # 3 = Cycle
                cmds.setAttr(anim_curves[0] + ".postInfinity", 3)  # 3 = Cycle

    def get_keyframes(self, forceSingle=False):
        """ 現在キーが打たれているフレームを取得して保存 """
        self.stored_keyframes.clear()
        self.stored_obj = []
        selection = cmds.ls(selection=True)

        if not selection:
            cmds.warning("オブジェクトを選択してください。")
            return
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        alt_pressed = modifiers & QtCore.Qt.AltModifier
        if not alt_pressed or forceSingle:
            self.get_button.setStyleSheet(f"background-color: {conv_color(x_but_col)};")
            keyed_frames = cmds.keyframe(query=True, timeChange=True)
            self.stored_keyframes["___storedKeyframes"] = set(int(frame) for frame in keyed_frames)
            self.stored_obj = selection
        else:
            self.get_button.setStyleSheet(f"background-color: {conv_color(y_but_col)};")
            for obj in selection:
                keyed_frames = cmds.keyframe(obj, query=True, timeChange=True)
                if not keyed_frames:
                    continue  # キーがないオブジェクトはスキップ

                # フレーム番号を整数に変換してセットに保存
                self.stored_keyframes[obj] = set(int(frame) for frame in keyed_frames)

    def edit_keyframes(self):
        if "___storedKeyframes" in self.stored_keyframes:
            if cmds.objExists("___storedKeyframes"):
                cmds.select("___storedKeyframes")
                self.get_keyframes(forceSingle=True)
                cmds.delete("___storedKeyframes")
                self.editkeys_button.setStyleSheet(f"background-color: {conv_color(def_but_col)};")
            else:
                loc = cmds.spaceLocator(name="___storedKeyframes")[0]
                for f in self.stored_keyframes["___storedKeyframes"]:
                    cmds.setKeyframe(loc, time=f)
                self.editkeys_button.setStyleSheet(f"background-color: {conv_color(z_but_col)};")

    @undo_chunk
    def set_keyframes(self):
        """ 保存したフレーム情報を元に不要なキーを削除 """
        if not self.stored_keyframes:
            cmds.warning("まずは 'Get' ボタンを押してキーを取得してください。")
            return
        if self.stored_keyframes["___storedKeyframes"]:
            all_keyframes = cmds.keyframe(query=True, timeChange=True) or []
            all_keyframes = set(int(frame) for frame in all_keyframes)
            frames_to_delete = list(all_keyframes - self.stored_keyframes["___storedKeyframes"])
            if frames_to_delete:
                cmds.select(self.stored_obj)
                for frame in frames_to_delete:
                    cmds.cutKey(time=(frame, frame))
        else:
            for obj, saved_frames in self.stored_keyframes.items():
                all_keyframes = cmds.keyframe(obj, query=True, timeChange=True) or []
                all_keyframes = set(int(frame) for frame in all_keyframes)

                # 不要なキーを抽出（保存していないフレームのみ）
                frames_to_delete = list(all_keyframes - saved_frames)

                if frames_to_delete:
                    for frame in frames_to_delete:
                        cmds.cutKey(obj, time=(frame, frame))  # 1フレームずつ削除

    def restore_preset(self, item):
        self.set_playback(self.listWidget.row(item))

    def save_preset(self):
        start = cmds.playbackOptions(q=True, min=True)
        end = cmds.playbackOptions(q=True, max=True)
        self.append_preset({"name": "", "start": start, "end": end, "color": random.choice(col_presets)})
        self.update_list_widget()

    def edit_preset(self, index):
        dlg = EditRangeDialog(self, index, self.presets[index])
        if dlg.exec_():
            self.append_preset(dlg.get_values(), index=index)
            self.update_list_widget()

    def append_preset(self, preset, index=None):
        for p in self.presets:
            if p['start'] == preset['start'] and p['end'] == preset['end']:
                return
        if index:
            self.presets[index] = preset
        else:
            self.presets.append(preset)
        self.sort_presets()

    def edit_cur_preset(self):
        i = self.get_cur_preset()
        if i:
            self.edit_preset(i)

    def del_cur_preset(self):
        i = self.get_cur_preset()
        if i:
            self.delete_preset(i)

    def cond_range(self):
        return cmds.playbackOptions(query=True, ast=True) != cmds.playbackOptions(query=True, min=True) or cmds.playbackOptions(query=True, aet=True) != cmds.playbackOptions(query=True, max=True)
    
    def get_cur_preset(self, next=False, prev=False, cf=None):
        if not cf:
            cf = cmds.currentTime(q=True)
        prevpreset = None
        for i, preset in enumerate(self.presets):
            if preset['start'] <= cf and cf <= preset['end']:
                if next:
                    if i + 1 > len(self.presets) - 1:
                        return 0
                    return i + 1
                elif prev:
                    if i - 1 < 0:
                        return len(self.presets) - 1
                    return i - 1
                return i
            elif prevpreset:
                if prevpreset['end'] < cf and cf < preset['start']:
                    if next:
                        return i
                    return i - 1
            elif i == 0 and cf < preset['start']:
                return 0
            prevpreset = preset
        return len(self.presets) - 1

    def next_bookmark(self):
        self.tra_bookmark(self.get_cur_preset(next=True))
    
    def prev_bookmark(self):
        self.tra_bookmark(self.get_cur_preset(prev=True))
    
    def tra_bookmark(self, i):
        self.set_playback(i)
        cmds.currentTime(self.presets[i]["start"], edit=True)
        self.listWidget.setCurrentRow(i)

    def set_playback(self, i):
        if cmds.playbackOptions(query=True, min=True) == self.presets[i]["start"] and cmds.playbackOptions(query=True, max=True) == self.presets[i]["end"]:
            cmds.playbackOptions(min=cmds.playbackOptions(query=True, ast=True), max=cmds.playbackOptions(query=True, aet=True))
        else:
            cmds.playbackOptions(min=self.presets[i]["start"], max=self.presets[i]["end"])

    def delete_preset(self, index):
        del self.presets[index]
        self.update_list_widget()
    
    def sort_presets(self):
        self.presets.sort(key=lambda x: -x["start"], reverse=True)

    def playback_inout(self):
        if cmds.playbackOptions(query=True, ast=True) == cmds.playbackOptions(query=True, min=True) or cmds.playbackOptions(query=True, aet=True) == cmds.playbackOptions(query=True, max=True):
            self.set_playback(self.get_cur_preset())
        elif cmds.playbackOptions(query=True, ast=True) != cmds.playbackOptions(query=True, min=True) or cmds.playbackOptions(query=True, aet=True) != cmds.playbackOptions(query=True, max=True):
            cmds.playbackOptions(min=cmds.playbackOptions(query=True, ast=True), max=cmds.playbackOptions(query=True, aet=True))
        else:
            self.set_playback(self.get_cur_preset())

    def set_mintime(self):
        cmds.playbackOptions(min=cmds.currentTime(q=True))
    
    def set_maxtime(self):
        cmds.playbackOptions(max=cmds.currentTime(q=True))

    def edit_next_range(self, v=1):
        v = min(cmds.playbackOptions(query=True, max=True)+v, cmds.playbackOptions(query=True, aet=True))
        cmds.playbackOptions(max=v)
    
    def edit_prev_range(self, v=1):
        v = max(cmds.playbackOptions(query=True, min=True)-v, cmds.playbackOptions(query=True, ast=True))
        cmds.playbackOptions(min=v)
    
    def grow_range(self, prev=False):
        if prev:
            rs = max(cmds.playbackOptions(query=True, min=True)-1, cmds.playbackOptions(query=True, ast=True))
            cmds.playbackOptions(min=self.presets[self.get_cur_preset(cf=rs)]["start"])
        else:
            re = min(cmds.playbackOptions(query=True, max=True)+1, cmds.playbackOptions(query=True, aet=True))
            cmds.playbackOptions(max=self.presets[self.get_cur_preset(cf=re)]["end"])

    def shrink_range(self, prev=False):
        if prev:
            re = cmds.playbackOptions(query=True, max=True)
            cmds.playbackOptions(min=self.presets[self.get_cur_preset(cf=re, next=True)]["start"])
        else:
            rs = cmds.playbackOptions(query=True, min=True)
            cmds.playbackOptions(max=self.presets[self.get_cur_preset(cf=rs, prev=True)]["end"])

    def saverange(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        if modifiers & QtCore.Qt.AltModifier:
            self.loadBookmark()
            self.update_list_widget()
        else:
            self.save_preset()

    def nextrange(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        if modifiers & QtCore.Qt.ShiftModifier and modifiers & QtCore.Qt.AltModifier:
            self.playback_inout()
        elif modifiers & QtCore.Qt.AltModifier:
            self.shrink_range()
        elif modifiers & QtCore.Qt.ShiftModifier:
            self.grow_range()
        elif modifiers & QtCore.Qt.ControlModifier:
            self.set_maxtime()
        else:
            self.next_bookmark()
            
    def prevrange(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        if modifiers & QtCore.Qt.ShiftModifier and modifiers & QtCore.Qt.AltModifier:
            self.playback_inout()
        elif modifiers & QtCore.Qt.AltModifier:
            self.shrink_range(prev=True)
        elif modifiers & QtCore.Qt.ShiftModifier:
            self.grow_range(prev=True)
        elif modifiers & QtCore.Qt.ControlModifier:
            self.set_mintime()
        else:
            self.next_bookmark()

    def editrange(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        if modifiers & QtCore.Qt.ShiftModifier and modifiers & QtCore.Qt.AltModifier:
            self.presets.clear()
            self.listWidget.clear()
        elif modifiers & QtCore.Qt.ShiftModifier:
            self.del_cur_preset()
        elif modifiers & QtCore.Qt.AltModifier:
            self.sort_presets()
            self.update_list_widget()
        else:
            self.edit_cur_preset()

    def sel_key_presets(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        rmin = cmds.playbackOptions(query=True, min=True)
        rmax = cmds.playbackOptions(query=True, max=True)
        if modifiers & QtCore.Qt.ShiftModifier and modifiers & QtCore.Qt.AltModifier:
            select_keys_in_range(rmin, rmax, mode="tr")
        elif modifiers & QtCore.Qt.ShiftModifier:
            select_keys_in_range(rmin, rmax, mode="r")

        elif modifiers & QtCore.Qt.AltModifier:
            select_keys_in_range(rmin, rmax, mode="t")
        else:
            select_keys_in_range(rmin, rmax)
    
    def update_list_widget(self):
        self.listWidget.clear()
        for i, preset in enumerate(self.presets):
            name = preset["name"] if preset["name"] else f"{preset['start']} - {preset['end']}"
            item = QtWidgets.QListWidgetItem()
            widget = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout()
            editButton = QtWidgets.QPushButton("E")
            deleteButton = QtWidgets.QPushButton("D")
            editButton.setFixedSize(15, 15)
            deleteButton.setFixedSize(15, 15)
            editButton.clicked.connect(partial(self.edit_preset, i))
            deleteButton.clicked.connect(partial(self.delete_preset, i))
            label = QtWidgets.QLabel(name)
            if "color" in preset:
                item.setBackground(QtGui.QColor(preset["color"]))
                if is_near_white(preset["color"]):
                    label.setStyleSheet("color: black; font-weight: bold;")
                else:
                    label.setStyleSheet("color: white; font-weight: bold;")
            layout.addWidget(label)
            layout.addWidget(editButton)
            layout.addWidget(deleteButton)
            layout.setContentsMargins(0, 0, 0, 0)
            widget.setLayout(layout)
            item.setSizeHint(widget.sizeHint())
            
            self.listWidget.addItem(item)
            self.listWidget.setItemWidget(item, widget)
        self.syncBookmark()

    def add_frames_to_future_ranges(self, addFrame, prev=False):
        current_frame = cmds.currentTime(q=True)
        for preset in self.presets:
            if prev:
                if preset["start"] < current_frame:
                    preset["start"] += addFrame
                    preset["end"] += addFrame
            else:
                if preset["start"] > current_frame:
                    preset["start"] += addFrame
                    preset["end"] += addFrame
        self.update_list_widget()

    def loadBookmark(self):
        if not cmds.pluginInfo('timeSliderBookmark', q=True, loaded=True):
            cmds.loadPlugin('timeSliderBookmark')
        allbookmarks = cmds.ls(type="timeSliderBookmark")
        self.presets = []
        for bm in allbookmarks:
            c = cmds.getAttr(bm + ".color")[0]
            print(c)
            self.presets.append({
                "name": cmds.getAttr(bm + ".name"), 
                "start": cmds.getAttr(bm + ".timeRangeStart"), 
                "end": cmds.getAttr(bm + ".timeRangeStop"), 
                "color": convert_2_hex([int(c[0] * 255), int(c[1] * 255), int(c[2] * 255)])})
        self.sort_presets()

    def syncBookmark(self):
        if not cmds.pluginInfo('timeSliderBookmark', q=True, loaded=True):
            cmds.loadPlugin('timeSliderBookmark')
        allbookmarks = cmds.ls(type="timeSliderBookmark")
        if allbookmarks:
            cmds.delete(allbookmarks)
        def hex2list(hex):
            hex = hex.lstrip('#')
            r, g, b = tuple(int(hex[i:i+2], 16) / 255 for i in (0, 2, 4))
            return r, g, b
        for preset in self.presets:
            timeSliderBookmark.createBookmark(name=preset["name"], start=preset["start"], 
                                              stop=preset["end"], color=hex2list(preset["color"]) if "color" in preset else (0, 0, 0))

    def create_colored_button(self, label, color, callback):
        btn = QtWidgets.QPushButton(label)
        btn.setStyleSheet(f"background-color: {conv_color(color)}; color: white; font-weight: bold;")
        btn.clicked.connect(callback)
        btn.setFixedWidth(35)
        return btn

    def execute_snap(self, mode):
        start_frame = self.get_start_frame()
        if start_frame is None:
            return
        if self.mode_combo.currentIndex() == 0:
            self.key_and_snap(start_frame, mode)
        elif self.mode_combo.currentIndex() == 1:
            self.delete_keys(start_frame, mode)
        elif self.mode_combo.currentIndex() == 2:
            self.zero_keys(start_frame, mode)
        elif self.mode_combo.currentIndex() == 3:
            self.flatten_keys(start_frame, mode)
        elif self.mode_combo.currentIndex() == 4:
            self.setAttr_keys(start_frame, mode)

    def get_start_frame(self, getCurrent=False):
        """Alt/Shift/Ctrlキーの状態をチェックし、フレーム値を決定する"""
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        current_frame = cmds.currentTime(q=True)
        start_frame, end_frame = cmds.playbackOptions(q=True, min=True), cmds.playbackOptions(q=True, max=True)

        ctrl_pressed = modifiers & QtCore.Qt.ControlModifier
        alt_pressed = modifiers & QtCore.Qt.AltModifier
        shift_pressed = modifiers & QtCore.Qt.ShiftModifier

        if alt_pressed and ctrl_pressed and shift_pressed:
            cmds.currentTime(end_frame, e=1)
            return start_frame
        elif alt_pressed and not ctrl_pressed and not shift_pressed:
            return current_frame - 1  # Alt単体 → 1フレーム前
        elif shift_pressed and not ctrl_pressed and not alt_pressed:
            return current_frame + 1  # Shift単体 → 1フレーム後
        elif ctrl_pressed and alt_pressed:
            return start_frame  # Ctrl + Alt → タイムレンジの開始
        elif ctrl_pressed and shift_pressed:
            return end_frame  # Ctrl + Shift → タイムレンジの終了
        else:
            if getCurrent:
                return current_frame
            frame_text = self.frame_input.text()
            if not frame_text:
                cmds.warning("フレームを入力してください。")
                return None
            return int(float(frame_text))

    @undo_chunk
    def setAttr_keys(self, start_frame, mode):
        sel = cmds.ls(sl=True)
        if not sel:
            cmds.warning("オブジェクトを選択してください。")
            return
        try:
            attrs = self.unpack_attr(mode)
            for obj in sel:
                for attr in attrs:
                    cmds.cutKey(obj, time=(start_frame, cmds.currentTime(q=True)), attribute=attr)
                    cmds.setKeyframe(obj, time=start_frame, attribute=attr, value=int(self.num_input.text()))
                    cmds.setKeyframe(obj, time=cmds.currentTime(q=True), attribute=attr, value=int(self.num_input.text()))

        except Exception as e:
            cmds.warning(f"エラー: {str(e)}")
            print(traceback.format_exc())
    
    @undo_chunk
    def zero_keys(self, start_frame, mode):
        sel = cmds.ls(sl=True)
        if not sel:
            cmds.warning("オブジェクトを選択してください。")
            return
        try:
            attrs = self.unpack_attr(mode)
            for obj in sel:
                for attr in attrs:
                    cmds.cutKey(obj, time=(start_frame, cmds.currentTime(q=True)), attribute=attr)
                    cmds.setKeyframe(obj, time=start_frame, attribute=attr, value=0)
                    cmds.setKeyframe(obj, time=cmds.currentTime(q=True), attribute=attr, value=0)
            cmds.inViewMessage(amg="キーを0にしました", pos="topCenter", fade=True)

        except Exception as e:
            cmds.warning(f"エラー: {str(e)}")
            print(traceback.format_exc())

    @undo_chunk
    def delete_keys(self, start_frame, mode):
        sel = cmds.ls(sl=True)
        if not sel:
            cmds.warning("オブジェクトを選択してください。")
            return
        try:
            attributes = self.unpack_attr(mode)
            for attr in attributes:
                cmds.cutKey(sel, time=(start_frame, cmds.currentTime(q=True)), attribute=attr)  
            cmds.inViewMessage(amg="キーを削除しました", pos="topCenter", fade=True)

        except Exception as e:
            cmds.warning(f"エラー: {str(e)}")
            print(traceback.format_exc())

    @undo_chunk
    def flatten_keys(self, start_frame, mode):
        sel = cmds.ls(sl=True)
        if not sel:
            cmds.warning("オブジェクトを選択してください。")
            return
        try:
            attributes = self.unpack_attr(mode)
            for obj in sel:
                for attr in attributes:
                    value = cmds.getAttr(f"{obj}.{attr}", time=start_frame)
                    cmds.cutKey(obj, time=(start_frame, cmds.currentTime(q=True)), attribute=attr)
                    cmds.setKeyframe(obj, time=start_frame, attribute=attr, value=value)
                    cmds.setKeyframe(obj, time=cmds.currentTime(q=True), attribute=attr, value=value)

            cmds.inViewMessage(amg="キーを固定しました", pos="topCenter", fade=True)

        except Exception as e:
            cmds.warning(f"エラー: {str(e)}")
            print(traceback.format_exc())

    def unpack_attr(self, mode):
        attributes = []
        if mode in ["all", "translate", "rotate"]:
            if mode in ["all", "translate"]:
                attributes += ['translateX', 'translateY', 'translateZ']
            if mode in ["all", "rotate"]:
                attributes += ['rotateX', 'rotateY', 'rotateZ']
        else:
            attributes = [mode]
        return attributes

    @undo_chunk
    def key_and_snap(self, start_frame, mode):
        sel = cmds.ls(sl=True)
        if not sel:
            cmds.warning("オブジェクトを選択してください。")
            return

        auto_key_original = cmds.autoKeyframe(q=True, state=True)

        try:
            cmds.autoKeyframe(state=False)
            current_frame = cmds.currentTime(q=True)
            cmds.currentTime(start_frame, edit=True)

            locators = {}

            for target in sel:
                if mode in ["all", "translate", "rotate"]:
                    attributes = []
                    if mode in ["all", "translate"]:
                        attributes += ['translateX', 'translateY', 'translateZ']
                    if mode in ["all", "rotate"]:
                        attributes += ['rotateX', 'rotateY', 'rotateZ']
                    cmds.setKeyframe(target, attribute=attributes)
                elif mode.startswith(("t", "r")):
                    cmds.setKeyframe(target, attribute=[mode])

                locator = cmds.spaceLocator(name=f"{target}_temp_locator")[0]
                locators[target] = locator

                if mode in ["all", "translate"]:
                    cmds.matchTransform(locator, target, position=True)
                if mode in ["all", "rotate"]:
                    cmds.matchTransform(locator, target, rotation=True)

            cmds.currentTime(current_frame, edit=True)

            for target, locator in locators.items():
                if mode in ["all", "translate"]:
                    cmds.matchTransform(target, locator, position=True)
                if mode in ["all", "rotate"]:
                    cmds.matchTransform(target, locator, rotation=True)

                if mode in ["all", "translate", "rotate"]:
                    attributes = []
                    if mode in ["all", "translate"]:
                        attributes += ['translateX', 'translateY', 'translateZ']
                    if mode in ["all", "rotate"]:
                        attributes += ['rotateX', 'rotateY', 'rotateZ']
                    cmds.setKeyframe(target, attribute=attributes)
                elif mode.startswith(("t", "r")):
                    cmds.setKeyframe(target, attribute=[mode])

            cmds.delete(list(locators.values()))
            cmds.inViewMessage(amg=f"{mode.upper()} キー適用!", pos="topCenter", fade=True)

        except Exception as e:
            cmds.warning(f"エラー: {str(e)}")
            print(traceback.format_exc())

        finally:
            cmds.autoKeyframe(state=auto_key_original)
            cmds.select(sel)

    @undo_chunk
    def nudge_keys(self, f):
        selected_objects = cmds.ls(selection=True)
        if not selected_objects:
            cmds.warning("オブジェクトが選択されていません。")
            return
        current_frame = cmds.currentTime(query=True)
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        ctrl_pressed = modifiers & QtCore.Qt.ControlModifier
        alt_pressed = modifiers & QtCore.Qt.AltModifier
        shift_pressed = modifiers & QtCore.Qt.ShiftModifier
        t = (current_frame, None)
        at = (-999999, current_frame)
        if ((not f > 0) and not alt_pressed) or (f > 0 and alt_pressed):
            t = (-999999, current_frame)
            at = (current_frame, None)

        if shift_pressed:
            # Shiftが押されていた場合、現在フレーム以降の全キーを移動
            if alt_pressed:
                future_keys = cmds.keyframe(query=True, time=at)
                if future_keys:
                    if ctrl_pressed:
                        current_frame = cmds.keyframe(query=True, time=t)
                        if f > 0:
                            f = min(future_keys) - max(current_frame) - 1
                        else:
                            f = max(future_keys) - min(current_frame) + 1
                    elif f > 0:
                        f = min(min(future_keys) - current_frame, f)
                    else:
                        f = max(max(future_keys) - current_frame, f)

            selected_key_attrs = cmds.keyframe(query=True, selected=True, name=True) or []
            selected_key_times = cmds.keyframe(query=True, selected=True) or []
            if isinstance(selected_key_attrs, str):
                selected_key_attrs = [selected_key_attrs]
            if isinstance(selected_key_times, (int, float)):
                selected_key_times = [selected_key_times]

            key_selection = list(zip(selected_key_attrs, selected_key_times))

            if key_selection:
                cmds.selectKey(clear=True)

            try:
                cmds.keyframe(edit=True, time=t, relative=True, timeChange=f)
            finally:
                for attr, key_time in key_selection:
                    cmds.selectKey(attr, add=True, time=(key_time, key_time))

            self.add_frames_to_future_ranges(f, alt_pressed)
        elif alt_pressed:
            # del future
            cmds.cutKey(time=at)
            return
        else:
            selected_keys = cmds.keyframe(query=True, selected=True)
            if selected_keys:
                # 選択されたキーを n_frames だけ移動
                maxr = max(selected_keys)
                minr = min(selected_keys)

                if f > 0:
                    neighbor_range = (maxr + 1, None)
                else:
                    neighbor_range = (-999999, minr - 1)

                neighbor_keys = cmds.keyframe(query=True, time=neighbor_range)

                if neighbor_keys:
                    if f > 0:
                        nearest_key = min(neighbor_keys)
                        if maxr + f > nearest_key:
                            f = nearest_key - maxr
                    else:
                        nearest_key = max(neighbor_keys)
                        if minr + f < nearest_key:
                            f = nearest_key - minr
                cmds.keyframe(edit=True, time=(minr, maxr), relative=True, timeChange=f)
                cmds.currentTime(current_frame+f, e=1)
                return
            current_keys = cmds.keyframe(query=True, time=(current_frame, current_frame))
            if current_keys:
                if f > 0:
                    ct = (current_frame + 1, None)
                else:
                    ct = (-99999, current_frame - 1)
                future_keys = cmds.keyframe(query=True, time=ct)
                # 現在フレームのキーを n_frames だけ移動
                if future_keys:
                    if f > 0:
                        nearest_key = min(future_keys)
                        if current_frame + f > nearest_key:
                            f = nearest_key - current_frame
                    else:
                        nearest_key = max(future_keys)
                        if current_frame + f < nearest_key:
                            f = nearest_key - current_frame
                print(f)
                cmds.keyframe(edit=True, time=(current_frame, current_frame), relative=True, timeChange=f)
                cmds.currentTime(current_frame+f, e=1)
                return
            future_keys = cmds.keyframe(query=True, time=t)
            if future_keys:
                if f > 0:
                    nearest_key = min(future_keys)
                else:
                    nearest_key = max(future_keys)
                if ctrl_pressed:
                    cmds.keyframe(edit=True, time=(nearest_key, nearest_key), absolute=True, timeChange=current_frame)
                    return
                else:
                    cmds.currentTime(nearest_key, e=1)
                    return

    def motion_trails(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        if modifiers & QtCore.Qt.AltModifier:
            trails = cmds.ls(type="motionTrailShape")
            
            if not trails:
                print("Not exist motionTrail")
                return
            
            for trail in trails:
                trans = cmds.listRelatives(trail, parent=True)  # 親ノードを取得
                if trans:
                    cmds.delete(trans)
        elif modifiers & QtCore.Qt.ShiftModifier:
            mm.eval("CreateMotionTrailOptions")
        else:
            mm.eval("CreateMotionTrail")

    def create_locators_with_match_transform(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        alt_pressed = modifiers & QtCore.Qt.AltModifier
        shift_pressed = modifiers & QtCore.Qt.ShiftModifier

        selected_objects = cmds.ls(selection=True)
        if alt_pressed or shift_pressed:
            for obj in selected_objects:
                if cmds.objExists(obj + "_LOC"):
                    if alt_pressed and shift_pressed:
                        cmds.matchTransform(obj + "_LOC", obj, pos=True, rot=True)
                    elif alt_pressed:
                        cmds.matchTransform(obj + "_LOC", obj, pos=True)
                    else:
                        cmds.matchTransform(obj + "_LOC", obj, rot=True)
                    
        elif not selected_objects:
            cmds.spaceLocator()
        elif self.locators:
            self.locator_button.setStyleSheet(f"background-color:  {conv_color(def_but_col)};")
            cmds.delete(self.locators)
            self.locators = []
        else:
            self.locator_button.setStyleSheet(f"background-color:  {conv_color(x_but_col)};")
            for obj in selected_objects:
                if cmds.objExists(obj + "_LOC"):
                    cmds.delete(obj + "_LOC")
                loc = cmds.spaceLocator(name=obj + "_LOC")[0]
                cmds.matchTransform(loc, obj, position=True, rotation=True)
                self.locators.append(loc)
            cmds.select(self.locators, replace=True)

class EditRangeDialog(QtWidgets.QDialog):
    def __init__(self, parent, index, preset):
        super(EditRangeDialog, self).__init__(parent)
        self.setWindowTitle("Edit Range")
        self.index = index
        self.preset = preset
        layout = QtWidgets.QVBoxLayout(self)
        self.colorEdit = QtWidgets.QPushButton("Pick")
        self.colorEdit.clicked.connect(self.pick_color)
        self.hexEdit = QtWidgets.QLineEdit(preset.get("color", random.choice(col_presets)))
        self.colorRandomEdit = QtWidgets.QPushButton("Rand")
        self.colorRandomEdit.clicked.connect(lambda : self.hexEdit.setText(random.choice(col_presets)))
        self.nameEdit = QtWidgets.QLineEdit(preset.get("name", ""))
        self.startEdit = CustomDoubleSpinbox()
        self.startEdit.setRange(-100000, 100000)
        self.startEdit.setValue(preset["start"])
        self.endEdit = CustomDoubleSpinbox()
        self.endEdit.setRange(-100000, 100000)
        self.endEdit.setValue(preset["end"])
        
        colorLayout = QtWidgets.QHBoxLayout()
        colorLayout.addWidget(self.colorEdit)
        colorLayout.addWidget(self.hexEdit)
        colorLayout.addWidget(self.colorRandomEdit)
        layout.addLayout(colorLayout)
        layout.addWidget(QtWidgets.QLabel("Name:"))
        layout.addWidget(self.nameEdit)
        layout.addWidget(QtWidgets.QLabel("Start Frame:"))
        layout.addWidget(self.startEdit)
        layout.addWidget(QtWidgets.QLabel("End Frame:"))
        layout.addWidget(self.endEdit)
        
        self.okButton = QtWidgets.QPushButton("Save")
        self.okButton.clicked.connect(self.accept)
        layout.addWidget(self.okButton)

    def get_values(self):
        return {
            "name": self.nameEdit.text(),
            "start": self.startEdit.value(),
            "end": self.endEdit.value(),
            "color": self.hexEdit.text(),
        }
    
    def pick_color(self):
        # カラーダイアログで色を選択
        color = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.hexEdit.text()), self, "色を選択")
        if color.isValid():
            self.hexEdit.setText(convert_2_hex([color.redF(), color.greenF(), color.blueF()]))
    
class SlideLineEdit(QtWidgets.QLineEdit):
    mouse_gesture_ratio = 1.0
    mouse_count_ratio = 6
    first_move_flag = False
    mouse_flag = False
    key_mod = None
    mode = "int"
    alt = False
    value = 0
    sign = None
    add = None
    edited = False
    round_dec = 3
    editEndEvent = QtCore.Signal()
    slideEvent = QtCore.Signal()
    def __init__(self, parent=None):
        super(SlideLineEdit, self).__init__(parent)
        self.setText("0")
        self.editingFinished.connect(self.endEvent)

    def endEvent(self):
        self.clearFocus()
        v , s = text2num(self.text())
        self.edited = True
        if v != self.value:
            self.value = v
            super(SlideLineEdit, self).setText(self.applyFormat(round(v, self.round_dec)))
            self.sign = s
        self.editEndEvent.emit()

    def mousePressEvent(self, event):
        super(SlideLineEdit, self).mousePressEvent(event)
        self.time = time.time()
        self.first_move_flag = True
        self.pre_pos = list(map(
            float, [QtGui.QCursor.pos().x(), QtGui.QCursor.pos().y() * -1]
        ))
        self.pre_vec = [0, 1]
        self.count = 0
        self.mouse_flag = True
        self.button = event.button()
        self.setText("0")
        self.setStyleSheet(f'background-color: {conv_color(x_but_col)}')
        #return super(SlideLineEdit, self).mousePressEvent(event)
    def mouseReleaseEvent(self, event):
        if self.mouse_flag:
            self.mouse_flag = False
            self.add = None
            self.setText(self.applyFormat(float(self.text()) + self.value))
        if time.time() - self.time < 0.3:
            mod = QtWidgets.QApplication.keyboardModifiers()
            if mod == QtCore.Qt.AltModifier:
                self.value -= 1
                super(SlideLineEdit, self).setText(self.applyFormat(self.value))
            elif mod == QtCore.Qt.ShiftModifier:
                self.value += 1
                super(SlideLineEdit, self).setText(self.applyFormat(self.value))
            else:
                self.selectAll()
                self.setFocus()
        self.setStyleSheet(f'background-color: {conv_color(high_but_tex)}')
        return super(SlideLineEdit, self).mouseReleaseEvent(event)
    def mouseMoveEvent(self, event):
        if not self.mouse_flag:
            return super().mouseMoveEvent(event)
        mod = event.modifiers()
        if mod == QtCore.Qt.ControlModifier:
            self.key_mod = "ctrl"  # 10刻み
        elif mod == QtCore.Qt.ShiftModifier and self.mode == "float":
            self.key_mod = "shift"
        elif mod == QtCore.Qt.AltModifier:
            self.key_mod = "alt"
        delta = self.mouse_vector()
        if delta is not None:
            self.culc_input_event(
                delta=delta, mod=self.key_mod, value=float(self.text())
            )
            if self.text() != "0":
                self.slideEvent.emit()
        return super().mouseMoveEvent(event)

    def applyFormat(self, v):
        if self.mode == "int":
            return str(int(v))
        return str(v)

    def setText(self, text):
        if not self.mouse_flag:
            v , self.sign = text2num(text)
            if v:
                self.value = v
                v = round(v, self.round_dec)
            return super(SlideLineEdit, self).setText(self.applyFormat(v))
        return super(SlideLineEdit, self).setText(text)
    
    def update_round_dec(self, dec):
        self.round_dec = dec
        super(SlideLineEdit, self).setText(self.applyFormat(round(self.value, self.round_dec)))

        # マウスの座標計算してぐるぐる入力を実現
    def mouse_vector(self):
        # 一定間隔ごとに計算
        if self.first_move_flag:
            threshold = 40
        # print threshold
        else:
            threshold = self.mouse_count_ratio
        if self.count <= threshold:
            self.count += 1
            return None
        else:
            self.count = 0
            self.cur_pos = list(map(
                float, [QtGui.QCursor.pos().x(), QtGui.QCursor.pos().y() * -1]
            ))

            if self.cur_pos != self.pre_pos:
                # print 'get mouse pos :', self.pre_pos, 'to', self.cur_pos
                # 現在のベクトルを求める
                self.cur_vec = [
                    self.cur_pos[0] - self.pre_pos[0],
                    self.cur_pos[1] - self.pre_pos[1],
                ]
                # print 'pre_vec', self.pre_vec, 'get_vec :', self.cur_vec
                # 動き出しの符号を決定する
                if self.first_move_flag:
                    self.first_move_flag = False
                    self.operator = self.get_first_operator(self.cur_vec)
                # 正規化して内積をとる
                self.angle = self.culc_angle(self.cur_vec, self.pre_vec)
                if self.angle >= 120:
                    # print 'reverse operator :', self.operator
                    self.operator *= -1
                # print 'get line operation :', self.operator
                self.pre_pos = self.cur_pos
                self.pre_vec = self.cur_vec
                delta = self.operator * self.mouse_gesture_ratio
                # print delta
                return delta
        return None
    
    def get_first_operator(self, a):
        # print 'get first operator'
        # value = a[0]*a[1]
        # SIの対角で符号反転するのが使いづらいので左右で一意に決める
        value = a[0]
        if value > 0:
            return 1.0
        else:
            return -1.0
        
        # 2つのベクトルの角度を算出

    def culc_angle(self, a, b):
        dot = self.dot_poduct(a, b, norm=True)
        try:
            rad = math.acos(dot)
        except Exception as e:
            dot = round(dot, 0)
            rad = math.acos(dot)
        # print u'ラジアン :', rad
        angle = rad * 180 / math.pi
        # print u'角度 :', angle
        return angle
    
    def dot_poduct(self, a, b, norm=False):
        if norm:  # 正規化オプション
            a = self.normalize(a)
            b = self.normalize(b)
        dot = (a[0] * b[0]) + (a[1] * b[1])
        # print u'内積 :', dot
        return dot
    
        # ベクトルを正規化して戻す

    def normalize(self, a):
        length = self.get_length(a)
        return [a[0] / length, a[1] / length]
    
    # 長さを出す

    def get_length(self, a):
        return math.sqrt(a[0] ** 2 + a[1] ** 2)
    
        # 入力を計算して返す
    def culc_input_event(
        self, delta=0, mod=None, value=0, mode="gesture"
    ):
        try:
            if value == "":
                return
            if mod is None or mod == "alt":
                self.add = 1.0 * delta
            if mod == "ctrl":
                self.add = 10.0 * delta
            if mod == "shift":
                self.add = 0.1 * delta
            if mod == "alt":
                self.sign = "*"
            else:
                self.sign = "+"
            value = str(float(value) + self.add)
        except Exception as e:
            print("Input Event Culicurationo Errot:", e)
            print("value :", value, "delta :", delta, "mod :", mod)
            value = ""
        # print event.orient()
        # print value
        # ホイール時は強制的にフォーカス取ってキーイベントを有効にする

        # キー入力の場合は入力終了後にイベントを発生させるためジョブを作る
        if mode == "key":
            cmds.evalDeferred(
                lambda: self.re_input_value(value=value)
            )
        elif mode == "gesture":
            self.re_input_value(value=value)
    
        # []入力の場合はテキストがおかしくなるので入力後にジョブで実行
    def re_input_value(self, value=None):
        #self.setFocus()  # 先にフォーカスとること！じゃないと入力反映が遅れる
        self.setText(str(value))

class RightClickButton(QtWidgets.QPushButton):
    rightClicked = QtCore.Signal()
    def __init__(self, size=17,
    text=None,
    icon=None,
    toggle_icon=None,
    icon_size=None,
    toolTip=None,
    width=None,
    setMax=True,
    shiftable=False,
    checkable=False,
    textc=200, bg=[77, 125, 156], ui_color=68, border_col=100, 
    svg=False,
    parent=None):
        super(RightClickButton, self).__init__(parent)
        if not width:
            width = size
        self.setMinimumHeight(size)
        self.setMinimumWidth(width)
        if setMax:
            self.setMaximumHeight(size)
            self.setMaximumWidth(width)

        if toolTip:
            self.setToolTip(toolTip)

        if text:
            self.setText(text)

        if icon:
            if not icon_size:
                icon_size = size - 3
            if svg:
                self.setIcon(util.get_icon(icon, icon_size))
            else:
                self.setIcon(QtGui.QIcon(icon))

        if toggle_icon or checkable:
            self.setCheckable(True)
            def changeIcon(
                button=self, icon=icon, toggle_icon=toggle_icon, size=icon_size
            ):
                if button.isChecked():
                    if svg:
                        button.setIcon(util.get_icon(toggle_icon, icon_size))
                    else:
                        button.setIcon(QtGui.QIcon(toggle_icon))
                else:
                    if svg:
                        button.setIcon(util.get_icon(icon, icon_size))
                    else:
                        button.setIcon(QtGui.QIcon(icon))
            if toggle_icon:
                self.clicked.connect(changeIcon)
        util.change_button_color(self, textColor=textc, bgColor=ui_color, hiColor=bg, mode='button', toggle=toggle_icon or checkable, hover=True, destroy=True, dsColor=border_col)

        if shiftable:
            self.clicked.connect(util.check_key_modifiers)
    def mouseReleaseEvent(self, e):
        if e.button() == QtCore.Qt.RightButton:
            self.rightClicked.emit()
        else:
            super(RightClickButton, self).mouseReleaseEvent(e)
# 入力文字を分解して数値とシンボルに変える

def text2num(text):
    # 計算式の答えがあればそのまま返す、無い場合は四則演算モードへ
    value = formula_analyze(text)
    if value:
        return value, None
    else:
        if text == " ":
            return 0.0, None
        signs = ["+", "-", "*", "/"]
        try:
            return float(text), None
        except:
            try:
                for s in signs:
                    if text.startswith(s + "="):
                        text = text[2:]
                        sign = s
                    if text.endswith(s):
                        text = text[:-1]
                        sign = s
                    try:
                        if float(text) == 0.0 and s == "/":
                            return None, None
                        return float(text), s
                    except:
                        pass
            except:
                pass
        return None, None
    
def conv_color(color):
    color = to_3_list(color)
    return convert_2_hex(color)
    
def to_3_list(item):
    if not isinstance(item, list):
        item = [item]*3
    return item
    
#16真数に変換する
def convert_2_hex(color):
    hex = "#"
    for var in color:
        # format(10進数, 'x')で16進数変換
        var = format(var, "x")
        if len(var) == 1:
            # 桁数合わせのため文字列置換
            hex = hex + "0" + str(var)
        else:
            hex = hex + str(var)
    return hex

# 計算式を解析して戻す
def formula_analyze(text):
    #print ('input formula :',  text)
    text = text.upper()
    text = text.replace(" ", "")
    text = text.replace("R(", "r(")
    text = text.replace("L(", "l(")
    text = text.replace("/", "/1.0/")  # 強制的にフロート変換する

    R = rand_generater()
    r = rand_generater

    L = linear_generater()
    l = linear_generater

    try:
        # evalで式を評価、失敗したらNoneを返す
        ans = eval(text)
        # print 'culc anser :', ans
        return ans
    except Exception as e:
        print(e)
        return None
    
#shift0.1入力、フォーカス時に窓選択に対応したスピンボックス
class CustomDoubleSpinbox(QtWidgets.QDoubleSpinBox):
    wheeled = QtCore.Signal()
    focused = QtCore.Signal()
    keypressed = QtCore.Signal()
    mousepressed = QtCore.Signal()
    
    def __init__(self, parent=None):
        super(self.__class__, self).__init__(parent)
        self.installEventFilter(self)
        
    #ホイールイベントをのっとる
    def wheelEvent(self,e):
        pass
        
    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.FocusIn:
            self.sel_all_input()
            self.focused.emit()
        if event.type() == QtCore.QEvent.Wheel:
            delta = event.delta()
            delta /= abs(delta)
            mod = QtWidgets.QApplication.keyboardModifiers()
            if mod == QtCore.Qt.ShiftModifier:
                self.setValue(self.value()+delta/10.0)
            elif mod == QtCore.Qt.ControlModifier:
                self.setValue(self.value()+delta*10.0)
            else:
                self.setValue(self.value()+delta)
            cmds.evalDeferred(self.emit_wheel_event)
        if event.type() == QtCore.QEvent.KeyPress:
            self.keypressed.emit()
        if event.type() == QtCore.QEvent.MouseButtonPress:
            self.mousepressed.emit()
        return False
        
    def emit_wheel_event(self):
        self.wheeled.emit()
        
    #ウェイト入力窓を選択するジョブ
    def sel_all_input(self):
        cmds.evalDeferred(self.select_box_all)
        
    #スピンボックスの数値を全選択する
    def select_box_all(self):
        try:
            self.selectAll()
        except:
            pass

# オブジェクト数に対するリニア数リストを返す
def linear_generater(mini=None, maxi=None):
    if mini is None or maxi is None:
        return None
    if cmds.selectMode(q=True, o=True):
        linear_selection = cmds.ls(sl=True, l=True)
    else:
        linear_selection = cmds.ls(hi=True)
    if linear_selection:
        count = len(cmds.ls(sl=True))
        par = (maxi - mini) / float(count - 1)
        l_list = [mini + (par * i) for i in range(count)]
        # print l_list
        return l_list
    
# ランダム数を書式によって生成
def rand_generater(mini=None, maxi=None, seed=None):
    if maxi is None and mini is None:
        return random.random()
    if mini is not None and maxi is None:
        # print 'only mini'
        maxi = mini
        mini = 0.0
        return random.uniform(mini, maxi)
    if mini is not None and maxi is not None:
        # print 'min max'
        if seed is not None:
            # print 'seed'
            random.seed(seed)
        return random.uniform(mini, maxi)

@undo_chunk
def delete_non_transform_keys():
    modifiers = QtWidgets.QApplication.keyboardModifiers()
    alt_pressed = modifiers & QtCore.Qt.AltModifier
    shift_pressed = modifiers & QtCore.Qt.ShiftModifier
    
    selection = cmds.ls(selection=True)
    if not selection:
        cmds.warning("オブジェクトを選択してください")
        return
    if alt_pressed and shift_pressed:
        cmds.cutKey(selection)
    elif shift_pressed:
        cmds.cutKey(selection, time=(cmds.playbackOptions(query=True, min=True), cmds.playbackOptions(query=True, max=True)))
    elif alt_pressed:
        transform_attrs = {"translateX", "translateY", "translateZ",
                        "rotateX", "rotateY", "rotateZ",
                        "scaleX", "scaleY", "scaleZ"}
        
        for obj in selection:
            # キーがあるアトリビュートを取得
            keyed_attrs = cmds.listAnimatable(obj) or []
            
            for attr in keyed_attrs:
                attr_name = attr.split(".")[-1]
                if attr_name not in transform_attrs:
                    cmds.cutKey(obj, attribute=attr_name)
    else:
        selected_keys = cmds.keyframe(query=True, selected=True)
        if selected_keys:
            cmds.cutKey(selection, time=(min(selected_keys), max(selected_keys)))
        else:
            cf = cmds.currentTime(query=True)
            cmds.cutKey(selection, time=(cf, cf))

def sel_all_hik():
    modifiers = QtWidgets.QApplication.keyboardModifiers()
    if modifiers & QtCore.Qt.AltModifier:
        hik_effectors = cmds.ls(type="hikEffector")
        if hik_effectors:
            matching_effectors = []
            for effector in hik_effectors:
                attr = f"{effector}.IKBlendT"
                if cmds.objExists(attr):  # 属性が存在するかチェック
                    value = cmds.getAttr(attr)
                    if value == 1:
                        matching_effectors.append(effector)
            if matching_effectors:
                cmds.select(matching_effectors)
    else:
        hik_controllers = cmds.ls(type="hikIKEffector")
        hik_controllers += cmds.ls(type="hikFKJoint")
        cmds.select(hik_controllers)


def select_keys_in_range(start_frame, end_frame, mode="all"):
    # 各モードに対応する属性フィルタ
    attr_filters = {
        "t": ["translateX", "translateY", "translateZ"],
        "r": ["rotateX", "rotateY", "rotateZ"],
        "tr": ["translateX", "translateY", "translateZ", "rotateX", "rotateY", "rotateZ"],
        "all": None  # すべてのキーを対象
    }

    # 選択対象のオブジェクトを取得
    selected_objects = cmds.ls(selection=True)
    
    if not selected_objects:
        print("オブジェクトが選択されていません。")
        return

    # アニメーションカーブを取得
    anim_curves = cmds.listConnections(selected_objects, type="animCurve")

    if not anim_curves:
        print("選択したオブジェクトにキーがありません。")
        return

    # モードが指定されている場合、対応する属性のキーだけを選択
    if mode in attr_filters and attr_filters[mode]:
        filtered_curves = []
        for curve in anim_curves:
            attr = cmds.listConnections(curve, plugs=True)
            if attr and any(a in attr[0] for a in attr_filters[mode]):
                filtered_curves.append(curve)
    else:
        filtered_curves = anim_curves  # "all" モードならすべてのキーを選択

    # 指定したタイムレンジのキーを選択
    cmds.selectKey(filtered_curves, time=(start_frame, end_frame))

r, g, b = 255, 0, 0  # 赤スタート
step = 5  
direction = 0
def change_gradient():
    global r, g, b, direction

    if direction == 0:  # 赤→緑へ
        g += step
        if g >= 255: direction +=1
    elif direction == 1:
        r -= step
        if r <= 0: direction +=1
    elif direction == 2:
        b += step
        if b >= 255: direction +=1
    elif direction == 3:
        g -= step
        if g <= 0: direction +=1
    elif direction == 4:
        r += step
        if r >= 255: direction +=1
    elif direction == 5:
        b -= step
        if b <= 0: direction = 0

    return convert_2_hex([r, g, b])

def is_near_white(hex_color, threshold=200, brightness_threshold=0.8):
    hex_color = hex_color.lstrip('#')
    r, g, b = tuple(int(hex_color[i:i+2], 16) / 255 for i in (0, 2, 4))
    if r >= threshold and g >= threshold and b >= threshold:
        return True
    brightness = (r / 255) * 0.299 + (g / 255) * 0.587 + (b / 255) * 0.114
    return brightness >= brightness_threshold

@undo_chunk
def set_zero_keys():
    selected_objects = cmds.ls(selection=True)
    if not selected_objects:
        cmds.warning("オブジェクトが選択されていません。")
        return
    for sel in selected_objects:
        cmds.setKeyframe(sel, breakdown=False, itt="flat", preserveCurveShape=False, hierarchy="none", controlPoints=False, shape=False, id=True)

def grow_key_selection(forw=False, back=False):
    """ 現在のキー選択を前後のキーまで拡張 """
    sel = cmds.keyframe(query=True, selected=True)
    if not sel:
        return

    min_time, max_time = min(sel), max(sel)
    grow_start = cmds.keyframe(time=(-99999, min_time-1), query=True)
    grow_end = cmds.keyframe(time=(max_time+1, None), query=True)

    if grow_start and (back or forw == back):
        sel.extend(max(grow_start))
    if grow_end  and (forw or forw == back):
        sel.extend(min(grow_end))

    cmds.selectKey(clear=True)
    cmds.selectKey(time=sel)

def shrink_key_selection(forw=False, back=False):
    """ 現在のキー選択を狭める（内側のキーに縮小）"""
    sel = cmds.keyframe(query=True, selected=True)
    if not sel or len(sel) < 3:
        return  # 2つ以下のキーなら縮小不可

    sel.sort()
    if forw == back:
        shrink_range = sel[1:-1]  # 最初と最後のキーを削除
    elif forw:
        shrink_range = sel[0:-1]
    elif back:
        shrink_range = sel[1:0]

    cmds.selectKey(clear=True)
    cmds.selectKey(time=shrink_range)

def scale_key_selection(factor=2.0):
    """選択したキーのフレームの長さを拡大/縮小（デフォルト 2 倍）"""
    sel = cmds.keyframe(query=True, selected=True)
    if not sel or len(sel) < 2:
        cmds.warning("キーが2つ以上選択されている必要があります。")
        return

    min_time = min(sel)
    max_time = max(sel)
    
    # 基準点（最初のキーを固定）
    pivot = min_time  

    cmds.scaleKey(time=(min_time, max_time), timePivot=pivot, valuePivot=0, timeScale=factor)

def select_keys_at_current_frame():
    """現在のタイムスライダーのフレームにあるキーを選択"""
    current_time = cmds.currentTime(query=True)
    cmds.selectKey(clear=True)
    cmds.selectKey(time=(current_time, current_time))

def get_ui(weight_type):
    all_ui = {w.objectName(): w for w in QtWidgets.QApplication.allWidgets()}
    for k, v in all_ui.items():
        if v.__class__.__name__ == weight_type:
            v.close()

def make_ui():
    # 同名のウインドウが存在したら削除
    get_ui(window_name)

    app = QtWidgets.QApplication.instance()
    ui = AniPolisher()
    return ui

# 実行部分
def show_aniPolisher():
    global window
    window = make_ui()
    width = None
    height = None

    ui_script = "import anipolisher;anipolisher.restoration_workspacecontrol()"

    opts = {
        "dockable": True,
        "floating": True,
        "area": None,
        "allowedArea": None,
        "x": None,
        "y": None,
        "widthSizingProperty": width,
        "heightSizingProperty": height,
        "initWidthAsMinimum": None,
        "retain": False,
        "plugins": None,
        "controls": None,
        "uiScript": ui_script,
        "closeCallback": None,
    }
    window.setDockableParameters(**opts)
    desktop = QtWidgets.QApplication.desktop()
    screen = desktop.screen()
    screen_center = screen.rect().center()
    windw_center = window.rect().center()
    window.move(screen_center - windw_center)

    window.show(dockable=True)

def restoration_workspacecontrol():
    print("AniPolisher : restoration_workspacecontrol")
    # workspacecontrolの再現用
    global window
    window = make_ui()

    restoredControl = omui.MQtUtil.getCurrentParent()
    mixinPtr = omui.MQtUtil.findControl(window.objectName())
    omui.MQtUtil.addWidgetToMayaLayout(int(mixinPtr), int(restoredControl))
