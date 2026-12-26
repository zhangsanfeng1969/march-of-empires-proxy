import os
import subprocess
import time
import urllib.parse

import yaml

import core

RUNTIME_CONFIG = os.path.join(core.RUNTIME_DIR, "config.yaml")
RUNTIME_LOG = os.path.join(core.RUNTIME_DIR, "mihomo.log")
SECRET = "moe-proxy-secret"
TUN_DEVICE = "MOE-Proxy"
GAME_SERVER_CIDRS = ("198.136.44.0/24", "208.71.185.0/24")


class ProxyManager:
    def __init__(self, on_log=None):
        self.proc = None
        self.logf = None
        self.on_log = on_log or (lambda msg: None)
        self.state = core.load_state()

    def _emit(self, msg):
        self.on_log(core.log(msg))

    def is_running(self):
        if not self.proc or self.proc.poll() is not None:
            return False
        code, _ = core.http_json("GET", f"http://127.0.0.1:{self.state['controller_port']}/version",
                                 timeout=1, secret=SECRET)
        return code == 200

    def conflict_warning(self):
        try:
            import psutil
            names = [n.lower() for n in psutil.net_if_stats().keys()]
            if any("mihomo" in n for n in names):
                return "检测到 Clash Verge 的 TUN 网卡（Mihomo）正在运行，建议先退出 Clash Verge 或关闭其 TUN 模式，避免路由冲突。"
        except Exception:
            pass
        return ""

    def build_config(self, selected_node=None):
        proxies = core.load_nodes()
        if not proxies:
            raise RuntimeError("节点文件为空，请先更新节点")
        names = [p["name"] for p in proxies]
        if selected_node not in names:
            selected_node = names[0]
        ordered = [selected_node] + [n for n in names if n != selected_node]
        iface = core.physical_interface()
        cfg = {
            "mixed-port": self.state["mixed_port"],
            "allow-lan": False,
            "mode": "rule",
            "log-level": "info",
            "ipv6": False,
            "unified-delay": True,
            "find-process-mode": "always",
            "external-controller": f"127.0.0.1:{self.state['controller_port']}",
            "secret": SECRET,
            "dns": {
                "enable": True,
                "ipv6": False,
                "enhanced-mode": "fake-ip",
                "fake-ip-range": "198.19.0.1/16",
                "nameserver": ["223.5.5.5", "119.29.29.29"],
            },
            "tun": {
                "enable": os.environ.get("MOE_DISABLE_TUN") != "1",
                "stack": "gvisor",
                "auto-route": True,
                "auto-detect-interface": True,
                "strict-route": True,
                "dns-mode": "hijack",
                "dns-hijack": ["any:53", "tcp://any:53"],
                "device": TUN_DEVICE,
                "route-exclude-address": ["192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12"],
            },
            "proxies": proxies,
            "proxy-groups": [
                {"name": "PROXY", "type": "select", "proxies": ordered},
                {"name": "AUTO", "type": "url-test", "proxies": list(names),
                 "url": core.GEN_URL, "interval": 300, "tolerance": 50},
            ],
            "rules": [
                "PROCESS-NAME,MOE-Win64-Shipping.exe,PROXY",
                "PROCESS-NAME,MOE.exe,PROXY",
                "DOMAIN-SUFFIX,gameloft.com,PROXY",
                "DOMAIN-SUFFIX,gameloft.net,PROXY",
                "DST-PORT,41827,PROXY",
            ] + [f"IP-CIDR,{cidr},PROXY,no-resolve" for cidr in GAME_SERVER_CIDRS] + [
                "MATCH,DIRECT",
            ],
        }
        if iface:
            cfg["interface-name"] = iface
        os.makedirs(core.RUNTIME_DIR, exist_ok=True)
        with open(RUNTIME_CONFIG, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False, width=1000)
        return selected_node

    def start(self, selected_node=None):
        if self.is_running():
            return True
        if not core.is_admin():
            raise RuntimeError("TUN 模式需要管理员权限，请通过“启动.bat”运行（会弹出 UAC 授权）")
        warn = self.conflict_warning()
        if warn:
            self._emit(warn)
            raise RuntimeError(warn)
        selected = self.build_config(selected_node)
        self.proc, self.logf = core.start_mihomo(RUNTIME_CONFIG, core.RUNTIME_DIR, RUNTIME_LOG)
        if not core.wait_controller(self.state["controller_port"], SECRET, timeout=30):
            err = ""
            try:
                err = open(RUNTIME_LOG, encoding="utf-8", errors="replace").read()[-400:]
            except Exception:
                pass
            self.stop()
            raise RuntimeError("代理内核启动失败: " + err.replace("\n", " "))
        self.switch_node(selected, quiet=True)
        self._emit(f"代理已启动（游戏全部流量强制走代理），当前节点: {selected}")
        return True

    def stop(self):
        if self.proc:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        if self.logf:
            try:
                self.logf.close()
            except Exception:
                pass
            self.logf = None
        self._emit("代理已停止")

    def switch_node(self, name, quiet=False):
        code, body = core.http_json("PUT", f"http://127.0.0.1:{self.state['controller_port']}/proxies/PROXY",
                                    {"name": name}, timeout=5, secret=SECRET)
        if code in (200, 204):
            self.state["selected_node"] = name
            core.save_state(self.state)
            if not quiet:
                self._emit(f"已切换节点: {name}")
            return True
        self._emit(f"切换节点失败: {body}")
        return False

    def current_node(self):
        code, body = core.http_json("GET", f"http://127.0.0.1:{self.state['controller_port']}/proxies/PROXY",
                                    timeout=3, secret=SECRET)
        if code == 200 and isinstance(body, dict):
            return body.get("now", "")
        return ""

    def test_current(self, timeout_ms=3000):
        q = urllib.parse.urlencode({"url": core.FED_URL, "timeout": timeout_ms})
        code, body = core.http_json("GET", f"http://127.0.0.1:{self.state['controller_port']}/proxies/PROXY/delay?{q}",
                                    timeout=timeout_ms / 1000 + 4, secret=SECRET)
        if code == 200 and isinstance(body, dict) and "delay" in body:
            return int(body["delay"])
        return None

    def test_node(self, name, timeout_ms=3000):
        return core.delay(self.state["controller_port"], SECRET, name, core.FED_URL, timeout_ms)
