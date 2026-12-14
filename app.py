# -*- coding: utf-8 -*-
"""
干净下载器 - 大字界面（2026-12-13 美化版，CustomTkinter）。

设计（用户已定）：现代、干净、温暖；中老年大字但不土；
参考国内大字模式与 App Store 的克制感。不要分类墙、排行榜、广告位。
入口只有两个：大字搜索、文件医生（选文件/拖文件）。

选型：CustomTkinter（MIT，约 1.7MB，基于 tkinter，圆角现代控件）；
PySide6 功能更强但打包体积上百 MB，对老人机和分发都不划算，故不用。
"""
import os
import threading
import traceback
from pathlib import Path

import core

try:
    import customtkinter as ctk
except ImportError:  # 没装界面库时给白话提示，不甩堆栈
    import tkinter as tk
    from tkinter import messagebox
    _r = tk.Tk(); _r.withdraw()
    messagebox.showerror("还差一步", "界面组件还没装好，请告诉家人运行：pip install customtkinter")
    raise SystemExit(1)

import sys
# 资源目录：打包后在 _MEIPASS；可写目录：exe 所在目录（存窗口大小和错误日志）
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
WRITE_BASE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else BASE
DOWNLOAD_DIR = Path.home() / "Downloads" / "干净下载器"
ICON_DIR = BASE / "assets" / "icons"

# 温暖克制的配色
BG = "#F7F3EC"
CARD = "#FFFFFF"
INK = "#22302A"
SUB = "#6B7A70"
GREEN = "#1E7A4C"
GREEN_DARK = "#16603B"
GREEN_SOFT = "#E4F0E7"
ORANGE = "#E8833A"
LINE = "#E7DFD2"
FONT = "Microsoft YaHei UI"


def font(size, bold=False):
    return ctk.CTkFont(family=FONT, size=size, weight="bold" if bold else "normal")


class CleanDownloaderApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("light")
        # CustomTkinter 会按系统 DPI 自动放大（250% 时放大 2.5 倍），
        # 布局按逻辑尺寸设计，必须抵消自动放大，否则右半边裁出窗口、
        # 强力卸载入口点不到（2026-12-13 exe 真机实测发现）。
        _dpi_scale = 1.0
        try:
            import ctypes
            _dpi_scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
        except Exception:
            pass
        # 不抵消：让 CustomTkinter 按 DPI 放大控件和窗口，布局用逻辑尺寸。
        # 抵消后 exe（DPI 感知）内容只占窗口左上角一小块，真机实测不行。
        pass
        self.apps = core.load_catalog()
        self.busy = False
        self.installed = {}
        self.buttons = {}
        self._images = {}

        self.title("干净下载器 - 只装官方原版")
        self.update_idletasks()
        # 高分屏：系统缩放 250% 时物理像素是逻辑尺寸的 2.5 倍，
        # 必须按逻辑尺寸算窗口，否则窗口会撑出屏幕（真机实测 4K/250%）
        scale = 1.0
        try:
            import ctypes
            scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
        except Exception:
            pass
        sw = int(self.winfo_screenwidth() / scale)
        sh = int(self.winfo_screenheight() / scale)
        # 默认占屏幕约 78% 宽、88% 高，不再开小窗口让老人双击放大
        w = min(1180, max(860, int(sw * 0.78)))
        h = min(800, max(600, int(sh * 0.88)))
        state = self._load_window_state()
        if state:
            w = min(sw - 40, max(780, state.get("w", w)))
            h = min(sh - 60, max(560, state.get("h", h)))
        self.geometry("%dx%d" % (w, h))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.geometry("+%d+%d" % (x, y))
        self.minsize(780, 560)
        self.bind("<Configure>", self._on_resize)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.configure(fg_color=BG)

        self._build_header()
        self._build_search()
        self._build_file_doctor()
        self._build_cards()
        self._build_status()
        self.refresh_cards()
        self.after(300, self._check_installed_async)
        self._try_enable_drop()

    # ---------- 窗口大小记忆 ----------
    def _load_window_state(self):
        try:
            import json
            p = WRITE_BASE / "window_state.json"
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
        return None

    def _save_window_state(self):
        try:
            import json
            # winfo 是物理像素，存逻辑尺寸，下次按逻辑尺寸恢复
            scale = 1.0
            try:
                import ctypes
                scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
            except Exception:
                pass
            (WRITE_BASE / "window_state.json").write_text(json.dumps(
                {"w": int(self.winfo_width() / scale),
                 "h": int(self.winfo_height() / scale)}),
                encoding="utf-8")
        except Exception:
            pass

    def _on_resize(self, event):
        if event.widget is self:
            if getattr(self, "_resize_job", None):
                self.after_cancel(self._resize_job)
            self._resize_job = self.after(600, self._save_window_state)

    def _on_close(self):
        self._save_window_state()
        self.destroy()

    # ---------- 界面 ----------
    def _icon(self, name, size):
        key = (name, size)
        if key not in self._images:
            path = ICON_DIR / (name + ".png")
            if path.exists():
                from PIL import Image
                self._images[key] = ctk.CTkImage(
                    Image.open(path), size=(size, size))
            else:
                self._images[key] = None
        return self._images[key]

    def _build_header(self):
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=36, pady=(26, 6))
        logo = self._icon("logo", 52)
        ctk.CTkLabel(head, image=logo, text="").pack(side="left")
        box = ctk.CTkFrame(head, fg_color="transparent")
        box.pack(side="left", padx=14)
        ctk.CTkLabel(box, text="干净下载器", font=font(30, True),
                     text_color=INK).pack(anchor="w")
        ctk.CTkLabel(box, text="给爸妈的电脑，只装官方原版",
                     font=font(14), text_color=SUB).pack(anchor="w")
        badge = ctk.CTkLabel(
            head, text="  无广告 · 无捆绑 · 验真后才装  ",
            font=font(13, True), text_color=GREEN_DARK,
            fg_color=GREEN_SOFT, corner_radius=14, height=30)
        badge.pack(side="right", pady=10)
        ctk.CTkButton(
            head, text="强力卸载", width=118, height=38, corner_radius=19,
            font=font(14, True), fg_color="white", text_color="#B3541E",
            border_color="#E8C39A", border_width=1, hover_color="#FBF0E4",
            command=self.open_uninstaller).pack(side="right", padx=(0, 10), pady=10)

    def _build_search(self):
        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh_cards())
        entry = ctk.CTkEntry(
            self, textvariable=self.search_var, height=56, corner_radius=28,
            font=font(19), fg_color=CARD, border_color=LINE, border_width=1,
            text_color=INK, placeholder_text="想装什么？输入名字，比如：微信、解压、pdf",
            placeholder_text_color="#A3AEA5")
        entry.pack(fill="x", padx=36, pady=(14, 14))

    def _build_file_doctor(self):
        card = ctk.CTkFrame(self, fg_color=GREEN, corner_radius=20)
        card.pack(fill="x", padx=36, pady=(0, 16))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=24, pady=18)
        left = ctk.CTkFrame(inner, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="文件打不开？交给我", font=font(21, True),
                     text_color="white").pack(anchor="w")
        ctk.CTkLabel(left, text="选那个文件，我只推荐一个干净软件，装好自动打开",
                     font=font(13), text_color="#CFE6D6").pack(anchor="w", pady=(3, 0))
        self.doctor_btn = ctk.CTkButton(
            inner, text="选一个文件", width=150, height=50, corner_radius=25,
            font=font(17, True), fg_color="white", text_color=GREEN_DARK,
            hover_color="#EAF4ED", command=self.pick_file)
        self.doctor_btn.pack(side="right")

    def _build_cards(self):
        self.scroll = ctk.CTkScrollableFrame(
            self, fg_color="transparent", corner_radius=0)
        self.scroll.pack(fill="both", expand=True, padx=28)
        self.scroll.grid_columnconfigure((0, 1), weight=1, uniform="cards")

    def _build_status(self):
        bar = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16,
                           border_color=LINE, border_width=1)
        bar.pack(fill="x", padx=36, pady=(8, 24))
        self.status = ctk.CTkLabel(
            bar, text="准备好了。点任意软件右边的按钮，就能装官方原版。",
            font=font(14), text_color=INK, anchor="w", wraplength=760,
            justify="left")
        self.status.pack(fill="x", padx=18, pady=(12, 4))
        self.progress = ctk.CTkProgressBar(
            bar, height=8, corner_radius=4, fg_color=GREEN_SOFT,
            progress_color=GREEN)
        self.progress.set(0)
        self.progress.pack(fill="x", padx=18, pady=(2, 14))

    def refresh_cards(self):
        for w in self.scroll.winfo_children():
            w.destroy()
        self.buttons = {}
        query = self.search_var.get().strip()
        results = core.search_apps(self.apps, query)
        if not results:
            reason, alternative = core.explain_missing(self.apps, query)
            box = ctk.CTkFrame(self.scroll, fg_color=CARD, corner_radius=18,
                               border_color=LINE, border_width=1)
            box.grid(row=0, column=0, columnspan=2, sticky="ew",
                     padx=8, pady=8)
            ctk.CTkLabel(
                box, text="「%s」暂时还不能在这里装" % query,
                font=font(18, True), text_color=INK, anchor="w").pack(
                    fill="x", padx=20, pady=(16, 4))
            ctk.CTkLabel(
                box, text=reason, font=font(14), text_color=SUB,
                anchor="w", wraplength=820, justify="left").pack(
                    fill="x", padx=20, pady=(0, 6))
            if alternative:
                ctk.CTkLabel(
                    box,
                    text="先用清单里的「%s」代替，已经验真干净："
                         % alternative["name"],
                    font=font(14, True), text_color=GREEN_DARK,
                    anchor="w").pack(fill="x", padx=20, pady=(4, 12))
            ctk.CTkButton(
                box, text="我想装这个，记下来优先核查", height=46,
                corner_radius=23, font=font(15, True), fg_color=GREEN,
                text_color="white", hover_color=GREEN_DARK,
                command=lambda q=query: self._request_app(q)).pack(
                    fill="x", padx=20, pady=(4, 18))
            if alternative:
                self._card(alternative, 1, 0)
            return
        for i, app in enumerate(results):
            self._card(app, i // 2, i % 2)

    def _request_app(self, query):
        try:
            count = core.record_request(query, WRITE_BASE)
            self.set_status(
                "记下了：「%s」已经是第 %d 次被请求。请求的人多了，"
                "我们会优先验真，核查通过就上架。" % (query, count))
        except Exception:
            self.set_status("记录没存上，请再点一次。")

    def _card(self, app, row, col):
        card = ctk.CTkFrame(self.scroll, fg_color=CARD, corner_radius=18,
                            border_color=LINE, border_width=1)
        card.grid(row=row, column=col, sticky="nsew", padx=8, pady=8)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(16, 0))
        icon = self._icon(app["id"], 46)
        if icon:
            ctk.CTkLabel(top, image=icon, text="").pack(side="left")
        name_box = ctk.CTkFrame(top, fg_color="transparent")
        name_box.pack(side="left", padx=12, fill="x", expand=True)
        ctk.CTkLabel(name_box, text=app["name"], font=font(19, True),
                     text_color=INK, anchor="w").pack(anchor="w")
        ctk.CTkLabel(name_box, text="官方原版 · 已验真", font=font(11),
                     text_color=GREEN).pack(anchor="w")
        ctk.CTkLabel(card, text=app["description"], font=font(13),
                     text_color=SUB, anchor="w", wraplength=340,
                     justify="left").pack(fill="x", padx=18, pady=(10, 12))
        installed = self.installed.get(app["id"])
        if installed:
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=(0, 16))
            btn = ctk.CTkButton(
                row, text="打开", height=44, corner_radius=22,
                font=font(15, True), fg_color=GREEN, text_color="white",
                hover_color=GREEN_DARK,
                command=lambda a=app: self.on_open_click(a))
            btn.pack(side="left", fill="x", expand=True)
            ctk.CTkButton(
                row, text="重新安装", width=96, height=44, corner_radius=22,
                font=font(13), fg_color=GREEN_SOFT, text_color=GREEN_DARK,
                hover_color="#D2E7D9",
                command=lambda a=app: self.install(a)).pack(
                    side="right", padx=(8, 0))
        else:
            btn = ctk.CTkButton(
                card, text="一键安装", height=44, corner_radius=22,
                font=font(15, True), fg_color=GREEN, text_color="white",
                hover_color=GREEN_DARK,
                command=lambda a=app: self.on_install_click(a))
            btn.pack(fill="x", padx=18, pady=(0, 16))
        self.buttons[app["id"]] = btn

    # ---------- 已装检测 ----------
    def _check_installed_async(self):
        def work():
            found = {a["id"]: core.is_installed(a) for a in self.apps}
            self.after(0, lambda: self._apply_installed(found))
        threading.Thread(target=work, daemon=True).start()

    def _apply_installed(self, found):
        if found != self.installed:
            self.installed = found
            self.refresh_cards()

    # ---------- 拖放（可选） ----------
    def _try_enable_drop(self):
        try:
            from tkinterdnd2 import DND_FILES  # type: ignore
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>",
                          lambda e: self.handle_file(core.parse_drop_data(e.data)))
        except Exception:
            pass

    # ---------- 白话弹窗 ----------
    def show_dialog(self, title, body, buttons=(("知道了", None),)):
        win = ctk.CTkToplevel(self)
        win.title(title)
        lines = max(2, len(body) // 26 + body.count("\n") + 1)
        height = min(460, max(240, 150 + lines * 24))
        win.geometry("520x%d" % height)
        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - 520) // 2
        y = self.winfo_rooty() + (self.winfo_height() - height) // 2
        win.geometry("+%d+%d" % (max(0, x), max(0, y)))
        win.configure(fg_color=CARD)
        win.transient(self)
        win.grab_set()
        ctk.CTkLabel(win, text=title, font=font(20, True),
                     text_color=INK).pack(padx=28, pady=(26, 8), anchor="w")
        ctk.CTkLabel(win, text=body, font=font(14), text_color=SUB,
                     wraplength=460, justify="left").pack(
                         padx=28, anchor="w")
        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=28, pady=22)
        for text, cb in buttons:
            def make(cb=cb):
                def handler():
                    win.destroy()
                    if cb:
                        cb()
                return handler
            primary = text in ("现在安装", "重新安装", "知道了", "现在打开", "确定卸载")
            ctk.CTkButton(
                row, text=text, height=46, corner_radius=23,
                font=font(15, True),
                fg_color=GREEN if primary else GREEN_SOFT,
                text_color="white" if primary else GREEN_DARK,
                hover_color=GREEN_DARK if primary else "#D2E7D9",
                command=make()).pack(side="right", padx=(10, 0))

    # ---------- 文件医生 ----------
    def pick_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="选一个打不开的文件")
        if path:
            self.handle_file(path)

    def handle_file(self, path):
        if not path:
            return
        app = core.recommend_for_file(self.apps, path)
        if app is None:
            self.show_dialog(
                "还不认识这个文件",
                "这个文件类型我们暂时没有把握推荐软件，先不乱装。\n"
                "可以把文件名告诉家人，或等清单更新。")
            return
        if self.installed.get(app["id"]):
            self.show_dialog(
                "已经装好了",
                "「%s」已经在这台电脑上了，现在就帮你打开这个文件。" % app["name"],
                buttons=(("先不用", None),
                         ("现在安装", lambda: self._open_only(path))))
            return
        self.show_dialog(
            "找到能打开它的软件",
            "这个文件用「%s」就能打开。\n%s\n\n现在帮你装好并打开这个文件吗？"
            % (app["name"], app["description"]),
            buttons=(("先不用", None),
                     ("现在安装", lambda: self.install(app, open_after=path))))

    def _open_only(self, path):
        try:
            if not core.open_file(path):
                self.set_status("软件已装好，请双击文件打开。")
            else:
                self.set_status("文件已经打开。")
        except Exception as e:
            self._report_error(e)

    # ---------- 安装流程 ----------
    def on_open_click(self, app):
        path = core.find_launch_path(app)
        if path and core.launch_app(path):
            self.set_status("已经打开「%s」。" % app["name"])
            return
        self.show_dialog(
            "没找到入口",
            "「%s」装是装了，但没找到打开它的文件。\n"
            "先点电脑左下角开始菜单，搜「%s」试试；还不行就点重新安装，"
            "装完我会把图标放到桌面上。" % (app["name"], app["name"]),
            buttons=(("知道了", None),
                     ("重新安装", lambda: self.install(app))))

    def on_install_click(self, app):
        if self.busy:
            self.show_dialog("稍等一下", "正在处理上一个，装完再点这个。")
            return
        if self.installed.get(app["id"]):
            self.show_dialog(
                "已经装好了",
                "「%s」已经在这台电脑上了，不用重复装。\n"
                "点「现在打开」就能用；打不开再重新安装。" % app["name"],
                buttons=(("重新安装", lambda: self.install(app)),
                         ("现在打开", lambda: self.on_open_click(app))))
            return
        self.install(app)

    def set_status(self, text):
        self.after(0, lambda: self.status.configure(text=text))

    def set_progress(self, done, total):
        if total:
            pct = min(1.0, done / total)
            self.after(0, lambda: self.progress.set(pct))
            self.set_status("正在从官方地址下载… %d%%" % int(pct * 100))

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.after(0, lambda: [b.configure(state=state)
                               for b in self.buttons.values()])
        self.after(0, lambda: self.doctor_btn.configure(state=state))

    def install(self, app, open_after=None):
        if self.busy:
            self.show_dialog("稍等一下", "正在处理上一个，装完再点这个。")
            return
        self._set_busy(True)
        threading.Thread(target=self._install_worker,
                         args=(app, open_after), daemon=True).start()

    def _install_worker(self, app, open_after):
        try:
            filename = app["download_url"].split("/")[-1].split("?")[0] or (app["id"] + ".exe")
            if not filename.lower().endswith(".exe"):
                filename = app["id"] + "_setup.exe"
            dest = DOWNLOAD_DIR / filename
            self.set_status("正在从官方地址下载「%s」…" % app["name"])
            final_url = core.download_file(app["download_url"], dest,
                                           progress_cb=self.set_progress,
                                           app=app)
            self.set_status("下载完成，正在验真：官方域名、数字签名、杀毒扫描…")
            result = core.verify_download(app, dest, final_url)
            lines = ["%s：%s" % (c["gate"], c["message"]) for c in result["checks"]]
            if not result["ok"]:
                self.set_status("验真没通过，已拦下，没有安装。")
                self.after(0, lambda: self.show_dialog(
                    "验真没通过，已拦下",
                    "\n".join(lines) + "\n\n为安全起见，这个文件不会运行。"))
                return
            self.set_status("验真通过，正在安装（不会带捆绑软件）…")
            code = core.silent_install(app, dest)
            ok, msg = core.install_result_message(code)
            if not ok:
                self.set_status(msg)
                if code is None:  # 非 Windows 演示环境
                    self.after(0, lambda: self.show_dialog(
                        "验真通过", "\n".join(lines) + "\n\n" + msg))
                return
            self.installed[app["id"]] = True
            self.after(0, self.refresh_cards)
            if open_after:
                try:
                    core.open_file(open_after)
                    msg = "装好了，文件已经打开。"
                except Exception:
                    msg = "装好了。文件没自动打开，双击它就能看。"
            launch_path = core.find_launch_path(app)
            shortcut = core.create_desktop_shortcut(app, launch_path) \
                if launch_path else None
            where = ""
            if launch_path:
                where = "\n它装在：%s" % launch_path
            if shortcut:
                where += "\n桌面上已经放了「%s」图标，以后双击它就能打开。" % (
                    app.get("shortcut_name") or app["name"])
            if app["id"] == "wetype":
                where += "\n输入法没有窗口：打字时按 Ctrl+空格，就能切换到微信输入法。"
            self.set_status(msg)
            self.after(0, lambda: self.show_dialog(
                "装好了",
                "「%s」%s%s\n\n" % (app["name"], msg, where) + "\n".join(lines),
                buttons=(("知道了", None),
                         ("现在打开", lambda: self.on_open_click(app)))))
        except Exception as e:
            self._report_error(e)
        finally:
            self._set_busy(False)
            self.after(0, lambda: self.progress.set(0))

    def _report_error(self, e):
        try:  # 堆栈落盘供售后排查，用户只看白话
            with open(WRITE_BASE / "error.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except Exception:
            pass
        title, msg = core.plain_error(e)
        self.set_status(title + "。" + msg)
        self.after(0, lambda: self.show_dialog(title, msg))

    # ---------- 强力卸载 ----------
    def open_uninstaller(self):
        """列出已装软件，标疑似捆绑，逐个确认卸载。绝不批量一键全删。"""
        win = ctk.CTkToplevel(self)
        win.title("强力卸载 - 删掉没用的软件")
        win.geometry("860x640")
        win.configure(fg_color=BG)
        win.transient(self)
        win.update_idletasks()
        x = max(0, (win.winfo_screenwidth() - 860) // 2)
        y = max(0, (win.winfo_screenheight() - 640) // 2)
        win.geometry("+%d+%d" % (x, y))
        ctk.CTkLabel(win, text="强力卸载", font=font(24, True),
                     text_color=INK).pack(anchor="w", padx=28, pady=(20, 2))
        self.uninst_hint = ctk.CTkLabel(
            win, text="正在清点这台电脑装了什么…", font=font(13),
            text_color=SUB)
        self.uninst_hint.pack(anchor="w", padx=28)
        scroll = ctk.CTkScrollableFrame(win, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=20, pady=12)
        self._uninst_scroll = scroll
        self._uninst_win = win
        if os.environ.get("CD_SCREENSHOT_UNINSTALL"):
            self.after(4000, lambda: self._screenshot_window(
                win, os.environ["CD_SCREENSHOT_UNINSTALL"]))

        def work():
            entries = core.list_installed_apps()
            shortcuts = core.desktop_shortcut_names()
            running = core.running_process_paths()
            self.after(0, lambda: self._fill_uninstaller(
                entries, shortcuts, running))
        threading.Thread(target=work, daemon=True).start()

    def _screenshot_window(self, win, path):
        try:
            from PIL import ImageGrab
            win.update_idletasks(); win.lift(); win.focus_force()
            x, y = win.winfo_rootx(), win.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + win.winfo_width(),
                                 y + win.winfo_height())).save(path)
        except Exception:
            pass

    def _fill_uninstaller(self, entries, shortcuts, running):
        scroll = self._uninst_scroll
        for w in scroll.winfo_children():
            w.destroy()
        classified = [(e, core.classify_installed(e, shortcuts, running))
                      for e in entries]
        suspects = [c for c in classified if c[1]["suspect_reasons"]
                    and not c[1]["protected"]]
        self.uninst_hint.configure(text=(
            "一共 %d 个软件，其中 %d 个疑似捆绑或来路不明（标了橙色）。"
            "一个一个删，删前会再问你，系统组件不许删。"
            % (len(entries), len(suspects))))
        # 疑似的排前面，其余按名字
        classified.sort(key=lambda c: (0 if c[1]["suspect_reasons"] else 1,
                                       c[0]["name"].lower()))
        for entry, info in classified:
            self._uninst_row(scroll, entry, info)

    def _uninst_row(self, parent, entry, info):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14,
                            border_color=LINE, border_width=1)
        card.pack(fill="x", padx=8, pady=5)
        left = ctk.CTkFrame(card, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        title = entry["name"]
        if info["protected"]:
            title += "  [系统组件，不能删]"
        elif info["suspect_reasons"]:
            title += "  [疑似捆绑]"
        ctk.CTkLabel(left, text=title, font=font(15, True), text_color=INK,
                     anchor="w").pack(anchor="w")
        meta = []
        if entry.get("publisher"):
            meta.append(entry["publisher"])
        if entry.get("size_mb"):
            meta.append("约 %d MB" % entry["size_mb"])
        d = entry.get("install_date") or ""
        if len(d) == 8 and d.isdigit():
            meta.append("%s年%s月%s日装的" % (d[:4], d[4:6].lstrip("0") or "0",
                                               d[6:].lstrip("0") or "0"))
        ctk.CTkLabel(left, text=" · ".join(meta) or "信息不全",
                     font=font(12), text_color=SUB, anchor="w").pack(anchor="w")
        for reason in info["suspect_reasons"]:
            ctk.CTkLabel(left, text="为什么可疑：" + reason, font=font(12),
                         text_color="#B3541E", anchor="w").pack(anchor="w")
        for warn in info["warnings"]:
            ctk.CTkLabel(left, text="注意：" + warn, font=font(12),
                         text_color="#B3541E", anchor="w").pack(anchor="w")
        btn = ctk.CTkButton(
            card, text="不能删" if info["protected"] else "卸载",
            width=92, height=40, corner_radius=20, font=font(14, True),
            fg_color=GREEN_SOFT if info["protected"] else "#C0392B",
            text_color=GREEN_DARK if info["protected"] else "white",
            hover_color="#D2E7D9" if info["protected"] else "#96281B",
            state="disabled" if info["protected"] else "normal",
            command=lambda e=entry, i=info: self._confirm_uninstall(e, i))
        btn.pack(side="right", padx=16)

    def _confirm_uninstall(self, entry, info):
        body = "确定要卸载「%s」吗？\n" % entry["name"]
        if info["warnings"]:
            body += "\n" + "\n".join("注意：" + w for w in info["warnings"]) + "\n"
        body += ("\n卸载前会先建一个系统还原点，万一删错能恢复。"
                 "\n只删这一个，不会顺带删别的。")
        self.show_dialog(
            "卸载前确认", body,
            buttons=(("先不删", None),
                     ("确定卸载", lambda: self._do_uninstall(entry))))

    def _do_uninstall(self, entry):
        def work():
            try:
                self.set_status("正在建还原点，然后卸载「%s」…" % entry["name"])
                restored = core.create_restore_point()
                code = core.standard_uninstall(entry)
                leftovers = core.leftover_preview(entry)
                msg = "「%s」卸载完成（代码 %s）。%s" % (
                    entry["name"], code,
                    "还原点已建好。" if restored else "还原点没建上，请留意。")
                self.set_status(msg)
                if leftovers:
                    self.after(0, lambda: self._show_leftovers(entry, leftovers))
                else:
                    self.after(0, lambda: self.show_dialog("卸载完成", msg))
                self.after(0, self.open_uninstaller)
            except Exception as e:
                self._report_error(e)
        threading.Thread(target=work, daemon=True).start()

    def _show_leftovers(self, entry, leftovers):
        win = ctk.CTkToplevel(self)
        win.title("残留清理 - 逐项确认")
        win.geometry("620x420")
        win.configure(fg_color=CARD)
        win.transient(self); win.grab_set()
        ctk.CTkLabel(win, text="「%s」还剩这些" % entry["name"],
                     font=font(18, True), text_color=INK).pack(
                         anchor="w", padx=24, pady=(20, 4))
        ctk.CTkLabel(win, text="删不删你说了算，一个一个确认，不自动删。",
                     font=font(13), text_color=SUB).pack(anchor="w", padx=24)
        for item in leftovers:
            row = ctk.CTkFrame(win, fg_color=BG, corner_radius=12)
            row.pack(fill="x", padx=24, pady=6)
            ctk.CTkLabel(row, text="%s（可信度%s）\n%s" % (
                item["kind"], item["confidence"], item["path"]),
                font=font(12), text_color=INK, anchor="w",
                justify="left", wraplength=420).pack(
                    side="left", padx=14, pady=10)
            def make(item=item, row=row):
                def handler():
                    self.show_dialog(
                        "删除这一项？",
                        "确定删除这个文件夹吗？\n%s\n删了就找不回来了。"
                        % item["path"],
                        buttons=(("先留着", None),
                                 ("确定卸载", lambda: self._delete_leftover(
                                     item, row))))
                return handler
            ctk.CTkButton(row, text="删除", width=80, height=38,
                          corner_radius=19, font=font(13, True),
                          fg_color="#C0392B", text_color="white",
                          hover_color="#96281B",
                          command=make()).pack(side="right", padx=14)
        ctk.CTkButton(win, text="都留着，关闭", height=44, corner_radius=22,
                      font=font(14, True), fg_color=GREEN, text_color="white",
                      hover_color=GREEN_DARK,
                      command=win.destroy).pack(pady=16)

    def _delete_leftover(self, item, row):
        try:
            core.delete_leftover_item(item["path"], confirmed=True)
            row.destroy()
            self.set_status("残留已删除：%s" % item["path"])
        except Exception as e:
            self._report_error(e)



def main():
    try:  # Windows 高分屏缩放适配
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = CleanDownloaderApp()
    if os.environ.get("CD_SCREENSHOT_UNINSTALL"):
        app.after(800, app.open_uninstaller)
    shot = os.environ.get("CD_SCREENSHOT")
    if shot:  # 截图模式：渲染后自动截屏退出（供交付核对）
        def grab():
            app.update_idletasks()
            try:
                from PIL import ImageGrab
                x, y = app.winfo_rootx(), app.winfo_rooty()
                w, h = app.winfo_width(), app.winfo_height()
                ImageGrab.grab(bbox=(x, y, x + w, y + h)).save(shot)
            finally:
                app.destroy()
        app.after(1500, grab)
    app.mainloop()


if __name__ == "__main__":
    main()
