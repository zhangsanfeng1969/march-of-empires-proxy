import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import core
import proxy_manager

APP_TITLE = "March of Empires 专用代理"
UPDATE_CHECK_INTERVAL = 1800


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("860x620")
        self.root.minsize(760, 520)
        self.q = queue.Queue()
        self.state = core.load_state()
        self.manager = proxy_manager.ProxyManager(on_log=lambda m: self.q.put(("log", m)))
        self.updating = False
        self.auto_switch = tk.BooleanVar(value=bool(self.state.get("auto_switch", True)))
        self.tray = None
        self._build_ui()
        self._load_nodes_into_ui()
        self._refresh_status()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queue)
        self.root.after(1500, self._startup_tasks)
        self._setup_tray()

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=10)
        top.pack(fill="x")
        self.lbl_status = ttk.Label(top, text="状态: 已停止", font=("Microsoft YaHei UI", 11, "bold"))
        self.lbl_status.grid(row=0, column=0, sticky="w")
        self.lbl_node = ttk.Label(top, text="当前节点: -", font=("Microsoft YaHei UI", 10))
        self.lbl_node.grid(row=0, column=1, sticky="w", padx=(20, 0))
        self.lbl_latency = ttk.Label(top, text="游戏链路: - ms", font=("Microsoft YaHei UI", 10))
        self.lbl_latency.grid(row=0, column=2, sticky="w", padx=(20, 0))
        self.lbl_updated = ttk.Label(top, text="上次更新: -", foreground="#555")
        self.lbl_updated.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))

        bar = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        bar.pack(fill="x")
        self.btn_start = ttk.Button(bar, text="启动代理", command=self.start_proxy)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(bar, text="停止代理", command=self.stop_proxy, state="disabled")
        self.btn_stop.pack(side="left", padx=(8, 0))
        self.btn_update = ttk.Button(bar, text="测速更新节点", command=self.update_nodes)
        self.btn_update.pack(side="left", padx=(8, 0))
        self.btn_test = ttk.Button(bar, text="测试选中节点", command=self.test_selected)
        self.btn_test.pack(side="left", padx=(8, 0))
        self.btn_open = ttk.Button(bar, text="打开节点文件", command=self.open_nodes_file)
        self.btn_open.pack(side="left", padx=(8, 0))
        ttk.Checkbutton(bar, text="自动切换最优节点", variable=self.auto_switch,
                        command=self._save_auto_switch).pack(side="right")

        mid = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        mid.pack(fill="both", expand=True)
        cols = ("name", "type", "server", "latency", "status")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", height=12)
        for c, title, w in (("name", "节点名称", 300), ("type", "类型", 70), ("server", "服务器", 190),
                            ("latency", "延时(ms)", 80), ("status", "状态", 90)):
            self.tree.heading(c, text=title)
            self.tree.column(c, width=w, anchor="w" if c in ("name", "server") else "center")
        vsb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self._on_double_click)

        logf = ttk.LabelFrame(self.root, text="日志", padding=6)
        logf.pack(fill="both", expand=False, padx=10, pady=(0, 10))
        self.txt_log = tk.Text(logf, height=9, state="disabled", wrap="word", font=("Consolas", 9))
        self.txt_log.pack(fill="both", expand=True)

    def _setup_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(46, 125, 210, 255))
            d.text((20, 16), "M", fill=(255, 255, 255, 255))
            menu = pystray.Menu(
                pystray.MenuItem("显示主窗口", lambda icon, item: self.root.after(0, self._show_window), default=True),
                pystray.MenuItem("启动代理", lambda icon, item: self.root.after(0, self.start_proxy)),
                pystray.MenuItem("停止代理", lambda icon, item: self.root.after(0, self.stop_proxy)),
                pystray.MenuItem("退出", lambda icon, item: self.root.after(0, self._quit)),
            )
            self.tray = pystray.Icon("moe-proxy", img, APP_TITLE, menu)
            threading.Thread(target=self.tray.run, daemon=True).start()
        except Exception:
            self.tray = None

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _on_close(self):
        if self.tray:
            self.root.withdraw()
        else:
            self._quit()

    def _quit(self):
        try:
            if self.manager.is_running():
                self.manager.stop()
        except Exception:
            pass
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.root.destroy()

    def _save_auto_switch(self):
        self.state["auto_switch"] = bool(self.auto_switch.get())
        core.save_state(self.state)

    def _log(self, msg):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", msg + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "refresh":
                    self._load_nodes_into_ui()
                    self._refresh_status()
                elif kind == "latency":
                    self._set_latency(payload)
        except queue.Empty:
            pass
        self.root.after(150, self._poll_queue)

    def _load_nodes_into_ui(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        self.nodes = core.load_nodes()
        self.state = core.load_state()
        selected = self.state.get("selected_node", "")
        for p in self.nodes:
            status = "当前" if p["name"] == selected else ""
            self.tree.insert("", "end", iid=p["name"], values=(p["name"], p.get("type", ""),
                                                               f"{p.get('server', '')}:{p.get('port', '')}",
                                                               "", status))

    def _refresh_status(self):
        running = self.manager.is_running()
        self.lbl_status.configure(text="状态: ● 运行中" if running else "状态: 已停止",
                                  foreground="#1a7f37" if running else "#b42318")
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_stop.configure(state="normal" if running else "disabled")
        self.lbl_node.configure(text=f"当前节点: {self.state.get('selected_node') or '-'}")
        last = self.state.get("last_update") or "从未"
        stats = self.state.get("stats") or {}
        if self.nodes:
            extra = f"（共 {len(self.nodes)}/{core.TARGET_NODES} 个节点"
            if stats:
                extra += f"，保留 {stats.get('kept', '-')} / 删除 {stats.get('removed', '-')} / 新增 {stats.get('added', '-')}"
            extra += "）"
        else:
            extra = ""
        self.lbl_updated.configure(text=f"上次更新: {last} {extra}")

    def _set_latency(self, ms):
        self.lbl_latency.configure(text=f"游戏链路: {ms} ms" if ms else "游戏链路: 超时/不可用")
        try:
            cur = self.manager.current_node() or self.state.get("selected_node")
            if cur and self.tree.exists(cur):
                vals = list(self.tree.item(cur, "values"))
                vals[3] = str(ms) if ms else "超时"
                self.tree.item(cur, values=vals)
        except Exception:
            pass

    def _startup_tasks(self):
        today = time.strftime("%Y-%m-%d")
        if self.state.get("last_update_date") != today and not self.updating:
            self._log("检测到今天尚未更新节点，自动开始抓取测速...")
            self.update_nodes()
        self.root.after(UPDATE_CHECK_INTERVAL, self._scheduled_check)

    def _scheduled_check(self):
        today = time.strftime("%Y-%m-%d")
        if self.state.get("last_update_date") != today and not self.updating:
            self._log("每日自动更新：开始抓取测速...")
            self.update_nodes()
        self.root.after(UPDATE_CHECK_INTERVAL, self._scheduled_check)

    def start_proxy(self):
        if self.manager.is_running():
            return
        try:
            self.manager.start(self.state.get("selected_node"))
            self._refresh_status()
            self.root.after(1500, self._health_check)
        except Exception as e:
            self._log(f"启动失败: {e}")
            messagebox.showerror(APP_TITLE, str(e))

    def stop_proxy(self):
        self.manager.stop()
        self._refresh_status()

    def update_nodes(self):
        if self.updating:
            return
        self.updating = True
        self.btn_update.configure(state="disabled", text="更新中...")

        def worker():
            try:
                result = core.update_nodes(lambda m: self.q.put(("log", m)))
                if result:
                    self.q.put(("log", "节点文件已更新，重新加载节点列表"))
            except Exception as e:
                self.q.put(("log", f"更新出错: {e}"))
            finally:
                self.updating = False
                self.q.put(("refresh", None))
                self.root.after(0, lambda: self.btn_update.configure(state="normal", text="测速更新节点"))

        threading.Thread(target=worker, daemon=True).start()

    def test_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_TITLE, "请先在列表中选择一个节点")
            return
        name = sel[0]
        if not self.manager.is_running():
            messagebox.showinfo(APP_TITLE, "请先启动代理再测试节点")
            return

        def worker():
            ms = self.manager.test_node(name)
            self.q.put(("log", f"节点 {name} 游戏链路延时: {ms if ms else '超时/不可用'}"))
            self.root.after(0, lambda: self._update_row_latency(name, ms))

        threading.Thread(target=worker, daemon=True).start()

    def _update_row_latency(self, name, ms):
        if self.tree.exists(name):
            vals = list(self.tree.item(name, "values"))
            vals[3] = str(ms) if ms else "超时"
            self.tree.item(name, values=vals)

    def _on_double_click(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        name = sel[0]
        if self.manager.is_running():
            if self.manager.switch_node(name):
                self.state = core.load_state()
                self._refresh_status()
                for i in self.tree.get_children():
                    vals = list(self.tree.item(i, "values"))
                    vals[4] = "当前" if i == name else ""
                    self.tree.item(i, values=vals)
                self.root.after(800, self._health_check)
        else:
            self.state["selected_node"] = name
            core.save_state(self.state)
            self._refresh_status()
            for i in self.tree.get_children():
                vals = list(self.tree.item(i, "values"))
                vals[4] = "当前" if i == name else ""
                self.tree.item(i, values=vals)
            self._log(f"已选择节点: {name}（启动代理后生效）")

    def _health_check(self):
        if not self.manager.is_running():
            return
        ms = self.manager.test_current()
        self._set_latency(ms)
        if self.auto_switch.get() and (ms is None or ms > core.LATENCY_LIMIT):
            self._log(f"当前节点延时异常（{ms if ms else '超时'}），尝试自动切换...")
            self._auto_switch()

    def _auto_switch(self):
        nodes = core.load_nodes()
        cur = self.manager.current_node() or self.state.get("selected_node")
        names = [p["name"] for p in nodes]
        if cur in names:
            idx = names.index(cur)
            order = names[idx + 1:] + names[:idx]
        else:
            order = names
        for name in order[:5]:
            if self.manager.switch_node(name, quiet=True):
                ms = self.manager.test_current()
                if ms and ms <= core.LATENCY_LIMIT:
                    self.state = core.load_state()
                    self._log(f"已自动切换到节点: {name}（{ms}ms）")
                    self.q.put(("refresh", None))
                    self._set_latency(ms)
                    return
        self._log("自动切换失败：候选节点均不可用，请手动更新节点")

    def open_nodes_file(self):
        try:
            os.startfile(core.NODES_FILE)
        except Exception as e:
            self._log(f"打开文件失败: {e}")


def selftest():
    nodes = core.load_nodes()
    print("nodes:", len(nodes))
    mgr = proxy_manager.ProxyManager()
    selected = mgr.build_config(core.load_state().get("selected_node"))
    print("runtime config built, selected:", selected)
    print("physical interface:", core.physical_interface())
    print("admin:", core.is_admin())
    print("conflict:", mgr.conflict_warning() or "none")
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
