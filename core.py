import base64
import concurrent.futures as cf
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import yaml

if getattr(sys, "frozen", False):
    # PyInstaller 打包后以 exe 所在目录为程序根目录
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_EXE = os.path.join(APP_DIR, "core", "verge-mihomo.exe")
NODES_FILE = os.path.join(APP_DIR, "nodes.yaml")
STATE_FILE = os.path.join(APP_DIR, "state.json")
RUNTIME_DIR = os.path.join(APP_DIR, "runtime")
LOG_FILE = os.path.join(RUNTIME_DIR, "app.log")

GEN_URL = "http://www.gstatic.com/generate_204"
FED_URL = "https://federation-eur.gameloft.com/"
GAME_HOST = "eur-anubis-gsg033.gameloft.com"
GAME_PORT = 41827
LATENCY_LIMIT = 500
TARGET_NODES = 30

TEST_MIXED_PORT = 17891
TEST_CTRL_PORT = 19098
TEST_SECRET = "moe-test-secret"

SOURCES = [
    ("NoMoreWalls", "https://raw.githubusercontent.com/peasoft/NoMoreWalls/master/list.yml"),
    ("ShadowsocksAggregator", "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/Eternity.yml"),
    ("ripaojiedian", "https://raw.githubusercontent.com/ripaojiedian/freenode/main/clash"),
    ("anaer/Sub", "https://raw.githubusercontent.com/anaer/Sub/main/clash.yaml"),
    ("passcro", "https://raw.githubusercontent.com/zhangkaiitugithub/passcro/main/speednodes.yaml"),
    ("ermaozi", "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/clash.yml"),
    ("Pawdroid", "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub"),
]
MIRRORS = ["https://ghproxy.net/", "https://gh-proxy.com/", ""]
# 可真正转发 UDP 的协议类型；http 为 HTTP CONNECT，仅支持 TCP，按需求不保留
UDP_TYPES = {"ss", "vmess", "vless", "trojan", "hysteria2", "anytls", "tuic", "socks5"}
SUPPORTED_TYPES = UDP_TYPES | {"http"}


def log(msg):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        os.makedirs(RUNTIME_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    return line


def load_state():
    default = {
        "last_update": "",
        "last_update_date": "",
        "selected_node": "",
        "auto_switch": True,
        "stats": {},
        "mixed_port": 7890,
        "controller_port": 9097,
    }
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        default.update(data)
    except Exception:
        pass
    return default


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def load_nodes(path=None):
    path = path or NODES_FILE
    try:
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return [p for p in (cfg.get("proxies") or [])
                if isinstance(p, dict) and p.get("name") and str(p.get("type", "")).lower() in UDP_TYPES]
    except Exception:
        return []


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def physical_interface():
    try:
        import psutil
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        bad = ("mihomo", "meta", "tun", "tap", "loopback", "vethernet", "wsl", "bluetooth",
               "zerotier", "tailscale", "radmin", "vmware", "virtualbox", "hyper-v", "docker", "clash")
        candidates = []
        for name, st in stats.items():
            if not st.isup:
                continue
            low = name.lower()
            if any(b in low for b in bad):
                continue
            ips = []
            for a in addrs.get(name, []):
                if a.family == socket.AF_INET:
                    ips.append(a.address)
            if not ips:
                continue
            if all(ip.startswith("169.254.") or ip.startswith("198.18.") or ip.startswith("198.19.") for ip in ips):
                continue
            candidates.append(name)
        return candidates[0] if candidates else ""
    except Exception:
        return ""


def http_json(method, url, body=None, timeout=10, secret=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if secret:
        req.add_header("Authorization", f"Bearer {secret}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw.decode(errors="replace")
    except Exception as e:
        return 0, str(e)


def delay(ctrl_port, secret, name, url, timeout_ms=4000):
    q = urllib.parse.urlencode({"url": url, "timeout": timeout_ms})
    code, body = http_json("GET", f"http://127.0.0.1:{ctrl_port}/proxies/{urllib.parse.quote(name, safe='')}/delay?{q}",
                           timeout=timeout_ms / 1000 + 4, secret=secret)
    if code == 200 and isinstance(body, dict) and "delay" in body:
        return int(body["delay"])
    return None


def start_mihomo(config_path, work_dir, log_path):
    os.makedirs(work_dir, exist_ok=True)
    logf = open(log_path, "wb")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen([CORE_EXE, "-d", work_dir, "-f", config_path],
                            stdout=logf, stderr=logf, creationflags=flags)
    return proc, logf


def wait_controller(ctrl_port, secret, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        code, _ = http_json("GET", f"http://127.0.0.1:{ctrl_port}/version", timeout=1, secret=secret)
        if code == 200:
            return True
        time.sleep(0.25)
    return False


def parse_v2ray_links(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("vmess://"):
                raw = line[len("vmess://"):]
                pad = "=" * (-len(raw) % 4)
                j = json.loads(base64.b64decode(raw + pad).decode("utf-8", errors="ignore"))
                p = {"name": j.get("ps") or f"vmess-{j.get('add')}", "type": "vmess", "server": j.get("add"),
                     "port": int(j.get("port", 0)), "uuid": j.get("id"), "alterId": int(j.get("aid", 0) or 0),
                     "cipher": j.get("scy") or "auto", "udp": True}
                if str(j.get("tls", "")).lower() in ("tls", "true", "1"):
                    p["tls"] = True
                    if j.get("sni"):
                        p["servername"] = j["sni"]
                    elif j.get("host"):
                        p["servername"] = j["host"]
                if j.get("net") == "ws":
                    p["network"] = "ws"
                    p["ws-opts"] = {"path": j.get("path") or "/", "headers": {"Host": j.get("host") or j.get("add")}}
                elif j.get("net") == "grpc":
                    p["network"] = "grpc"
                    p["grpc-opts"] = {"grpc-service-name": j.get("path") or ""}
                out.append(p)
            elif line.startswith("vless://"):
                u = urllib.parse.urlparse(line)
                q = urllib.parse.parse_qs(u.query)
                p = {"name": urllib.parse.unquote(u.fragment) or f"vless-{u.hostname}", "type": "vless",
                     "server": u.hostname, "port": u.port or 443, "uuid": u.username, "udp": True}
                if q.get("security", [""])[0] == "tls":
                    p["tls"] = True
                if q.get("sni"):
                    p["servername"] = q["sni"][0]
                if q.get("flow"):
                    p["flow"] = q["flow"][0]
                if q.get("type", ["tcp"])[0] == "ws":
                    p["network"] = "ws"
                    p["ws-opts"] = {"path": q.get("path", ["/"])[0], "headers": {"Host": q.get("host", [""])[0]}}
                if q.get("pbk"):
                    p["reality-opts"] = {"public-key": q["pbk"][0], "short-id": q.get("sid", [""])[0]}
                out.append(p)
            elif line.startswith("trojan://"):
                u = urllib.parse.urlparse(line)
                q = urllib.parse.parse_qs(u.query)
                out.append({"name": urllib.parse.unquote(u.fragment) or f"trojan-{u.hostname}", "type": "trojan",
                            "server": u.hostname, "port": u.port or 443,
                            "password": urllib.parse.unquote(u.username or ""),
                            "sni": q.get("sni", [u.hostname])[0], "skip-cert-verify": True, "udp": True})
            elif line.startswith("ss://"):
                raw = line[len("ss://"):].split("#")[0]
                name = urllib.parse.unquote(line.split("#", 1)[1]) if "#" in line else ""
                if "@" in raw:
                    userinfo, hostpart = raw.split("@", 1)
                    if ":" not in userinfo:
                        pad = "=" * (-len(userinfo) % 4)
                        userinfo = base64.b64decode(userinfo + pad).decode("utf-8", errors="ignore")
                    method, _, password = userinfo.partition(":")
                    host, _, port = hostpart.split("?")[0].rpartition(":")
                    out.append({"name": name or f"ss-{host}", "type": "ss", "server": host.strip("[]"),
                                "port": int(port), "cipher": method, "password": password, "udp": True})
            elif line.startswith("hysteria2://") or line.startswith("hy2://"):
                u = urllib.parse.urlparse(line)
                q = urllib.parse.parse_qs(u.query)
                out.append({"name": urllib.parse.unquote(u.fragment) or f"hy2-{u.hostname}", "type": "hysteria2",
                            "server": u.hostname, "port": u.port or 443,
                            "password": urllib.parse.unquote(u.username or ""),
                            "sni": q.get("sni", [u.hostname])[0], "skip-cert-verify": True, "udp": True})
            elif line.startswith("anytls://"):
                u = urllib.parse.urlparse(line)
                out.append({"name": urllib.parse.unquote(u.fragment) or f"anytls-{u.hostname}", "type": "anytls",
                            "server": u.hostname, "port": u.port or 443,
                            "password": urllib.parse.unquote(u.username or ""),
                            "sni": u.hostname, "skip-cert-verify": True, "udp": True})
        except Exception:
            continue
    return out


def parse_subscription(text):
    try:
        j = yaml.safe_load(text)
        if isinstance(j, dict) and isinstance(j.get("proxies"), list):
            return [p for p in j["proxies"] if isinstance(p, dict) and p.get("name") and p.get("server")]
    except Exception:
        pass
    try:
        dec = base64.b64decode(re.sub(r"\s+", "", text)).decode("utf-8", errors="ignore")
        if "://" in dec:
            return parse_v2ray_links(dec)
    except Exception:
        pass
    return parse_v2ray_links(text)


def sanitize_proxy(p):
    t = str(p.get("type", "")).lower()
    if t not in UDP_TYPES:
        return None
    if not isinstance(p.get("server"), str) or not p["server"].strip() or " " in p["server"]:
        return None
    try:
        p["port"] = int(p.get("port", 0))
    except Exception:
        return None
    if not (0 < p["port"] < 65536):
        return None
    if not isinstance(p.get("name"), str) or not p["name"].strip():
        return None
    if t in ("vmess", "vless"):
        if not p.get("uuid"):
            return None
        if p.get("reality-opts"):
            if not isinstance(p["reality-opts"], dict) or not p["reality-opts"].get("public-key"):
                return None
            p["tls"] = True
        if p.get("flow") and p["flow"] != "xtls-rprx-vision":
            p.pop("flow", None)
        if t == "vmess":
            p.setdefault("alterId", 0)
            p.setdefault("cipher", "auto")
            if p.get("cipher") not in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
                p["cipher"] = "auto"
    elif t == "trojan":
        if not p.get("password"):
            return None
    elif t == "ss":
        if not p.get("cipher") or not p.get("password"):
            return None
    elif t == "hysteria2":
        if not p.get("password"):
            return None
    elif t == "anytls":
        if not p.get("password"):
            return None
    elif t == "tuic":
        if not p.get("uuid") or not p.get("password"):
            return None
    return p


def proxy_key(p):
    auth = p.get("uuid") or p.get("password") or p.get("auth") or p.get("username") or ""
    return (str(p.get("type", "")).lower(), str(p.get("server", "")).lower(), int(p.get("port", 0) or 0), str(auth))


def subnet_of(p):
    srv = str(p.get("server", ""))
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", srv):
        return ".".join(srv.split(".")[:3])
    return srv


def fetch_text(url, timeout=35):
    last = ""
    for prefix in MIRRORS:
        target = prefix + url
        try:
            req = urllib.request.Request(target, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            if raw and len(raw) > 200:
                return raw.decode("utf-8", errors="ignore")
            last = f"empty ({len(raw)} bytes)"
        except Exception as e:
            last = str(e)
    raise RuntimeError(last or "fetch failed")


def scrape_candidates(progress=None):
    seen = {}
    stats = []
    for label, url in SOURCES:
        try:
            text = fetch_text(url)
            proxies = parse_subscription(text)
            added = 0
            for p in proxies:
                p = sanitize_proxy(p)
                if not p:
                    continue
                if ":" in str(p.get("server", "")):
                    continue
                k = proxy_key(p)
                if k in seen:
                    continue
                seen[k] = p
                added += 1
            stats.append((label, len(proxies), added))
            if progress:
                progress(f"抓取 {label}: 解析 {len(proxies)} 个，新增 {added} 个")
        except Exception as e:
            stats.append((label, 0, 0))
            if progress:
                progress(f"抓取 {label} 失败: {e}")
    return list(seen.values()), stats


def _run_with_test_mihomo(proxies, progress, fn):
    if not proxies:
        return []
    seen_names = set()
    uniq = []
    for p in proxies:
        n = p["name"]
        base = n
        i = 2
        while n in seen_names:
            n = f"{base} #{i}"
            i += 1
        p["name"] = n
        seen_names.add(n)
        uniq.append(p)

    test_dir = os.path.join(RUNTIME_DIR, "testrun")
    os.makedirs(test_dir, exist_ok=True)
    iface = physical_interface()
    cfg = {
        "mixed-port": TEST_MIXED_PORT, "allow-lan": False, "mode": "rule", "log-level": "warning",
        "unified-delay": True, "external-controller": f"127.0.0.1:{TEST_CTRL_PORT}", "secret": TEST_SECRET,
        "dns": {"enable": True, "ipv6": False, "enhanced-mode": "fake-ip", "fake-ip-range": "198.19.0.1/16",
                "nameserver": ["223.5.5.5", "119.29.29.29"]},
        "proxies": uniq,
        "proxy-groups": [{"name": "PROXY", "type": "select", "proxies": [p["name"] for p in uniq]}],
        "rules": ["MATCH,PROXY"],
    }
    if iface:
        cfg["interface-name"] = iface
    cfg_path = os.path.join(test_dir, "config.yaml")
    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)

    proc = None
    logf = None
    for _ in range(300):
        proc, logf = start_mihomo(cfg_path, test_dir, os.path.join(test_dir, "mihomo.log"))
        ok = False
        for _ in range(80):
            if proc.poll() is not None:
                break
            code, _ = http_json("GET", f"http://127.0.0.1:{TEST_CTRL_PORT}/version", timeout=1, secret=TEST_SECRET)
            if code == 200:
                ok = True
                break
            time.sleep(0.25)
        if ok:
            break
        try:
            proc.kill()
            logf.close()
        except Exception:
            pass
        err = open(os.path.join(test_dir, "mihomo.log"), encoding="utf-8", errors="replace").read()
        m = re.search(r"proxy (\d+):", err)
        if m and 0 <= int(m.group(1)) < len(uniq):
            idx = int(m.group(1))
            if progress:
                progress(f"剔除无效配置节点: {uniq[idx].get('name', '')[:40]}")
            uniq.pop(idx)
            cfg["proxies"] = uniq
            cfg["proxy-groups"][0]["proxies"] = [p["name"] for p in uniq]
            with open(cfg_path, "w", encoding="utf-8") as f:
                yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
            continue
        if progress:
            progress("测试内核启动失败: " + err[-200:].replace("\n", " "))
        return []
    if not proc:
        return []
    try:
        return fn(uniq)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            logf.close()
        except Exception:
            pass


def _test_round(uniq, limit, workers_gen=40, workers_fed=20, progress=None, tag=""):
    t0 = time.time()
    r1 = {}
    with cf.ThreadPoolExecutor(max_workers=workers_gen) as ex:
        futs = {ex.submit(delay, TEST_CTRL_PORT, TEST_SECRET, p["name"], GEN_URL, 4000): p["name"] for p in uniq}
        for f in cf.as_completed(futs):
            n = futs[f]
            try:
                r1[n] = f.result()
            except Exception:
                r1[n] = None
    surv1 = [p for p in uniq if r1.get(p["name"]) and r1[p["name"]] <= limit]
    if progress:
        progress(f"{tag} gstatic ≤{limit}ms: {len(surv1)}/{len(uniq)}（{round(time.time()-t0)}s）")
    r2 = {}
    with cf.ThreadPoolExecutor(max_workers=workers_fed) as ex:
        futs = {ex.submit(delay, TEST_CTRL_PORT, TEST_SECRET, p["name"], FED_URL, 4000): p["name"] for p in surv1}
        for f in cf.as_completed(futs):
            n = futs[f]
            try:
                r2[n] = f.result()
            except Exception:
                r2[n] = None
    surv2 = [p for p in surv1 if r2.get(p["name"]) and r2[p["name"]] <= limit]
    if progress:
        progress(f"{tag} Gameloft 网关 ≤{limit}ms: {len(surv2)}/{len(surv1)}")
    rows = [{"proxy": p, "gen": r1[p["name"]], "fed": r2[p["name"]], "best": max(r1[p["name"]], r2[p["name"]])}
            for p in surv2]
    rows.sort(key=lambda x: x["best"])
    passed = {x["proxy"]["name"] for x in rows}
    failed = [p for p in uniq if p["name"] not in passed]
    return rows, failed


def test_proxies(proxies, progress=None, limit=LATENCY_LIMIT, label="候选"):
    def run(uniq):
        if progress:
            progress(f"开始测速: {len(uniq)} 个{label}节点（游戏链路 ≤{limit}ms）")
        rows, _ = _test_round(uniq, limit, 40, 20, progress, label)
        return rows
    return _run_with_test_mihomo(proxies, progress, run)


def test_existing(proxies, progress=None, limit=LATENCY_LIMIT):
    def run(uniq):
        if progress:
            progress(f"检测现有 {len(uniq)} 个节点是否可用（≤{limit}ms）...")
        rows, failed = _test_round(uniq, limit, 10, 10, progress, "现有节点")
        if failed:
            if progress:
                progress(f"对 {len(failed)} 个未通过节点复测一次...")
            rows2, failed2 = _test_round(failed, limit, 10, 10, progress, "复测")
            rows = sorted(rows + rows2, key=lambda x: x["best"])
            failed = failed2
        return rows, failed
    return _run_with_test_mihomo(proxies, progress, run)


def select_new(rows, need, used_subnets=None):
    used_subnets = set(used_subnets or ())
    rows = sorted(rows, key=lambda x: x["best"])
    picked = []
    picked_names = set()
    for x in rows:
        if len(picked) >= need:
            break
        s = subnet_of(x["proxy"])
        if s in used_subnets:
            continue
        picked.append(x)
        picked_names.add(x["proxy"]["name"])
        used_subnets.add(s)
    for x in rows:
        if len(picked) >= need:
            break
        if x["proxy"]["name"] in picked_names:
            continue
        picked.append(x)
        picked_names.add(x["proxy"]["name"])
    return picked


COUNTRY_INFO = {
    "US": "美国", "CA": "加拿大", "MX": "墨西哥", "BR": "巴西", "AR": "阿根廷", "CL": "智利",
    "GB": "英国", "IE": "爱尔兰", "FR": "法国", "DE": "德国", "NL": "荷兰", "BE": "比利时",
    "CH": "瑞士", "AT": "奥地利", "IT": "意大利", "ES": "西班牙", "PT": "葡萄牙", "PL": "波兰",
    "CZ": "捷克", "SK": "斯洛伐克", "HU": "匈牙利", "RO": "罗马尼亚", "BG": "保加利亚",
    "GR": "希腊", "SE": "瑞典", "NO": "挪威", "FI": "芬兰", "DK": "丹麦", "EE": "爱沙尼亚",
    "LV": "拉脱维亚", "LT": "立陶宛", "UA": "乌克兰", "RU": "俄罗斯", "TR": "土耳其",
    "IL": "以色列", "AE": "阿联酋", "SA": "沙特", "IN": "印度", "PK": "巴基斯坦",
    "JP": "日本", "KR": "韩国", "CN": "中国", "HK": "香港", "TW": "台湾", "MO": "澳门",
    "SG": "新加坡", "MY": "马来西亚", "TH": "泰国", "VN": "越南", "ID": "印度尼西亚",
    "PH": "菲律宾", "AU": "澳大利亚", "NZ": "新西兰", "ZA": "南非", "EG": "埃及",
    "KZ": "哈萨克斯坦", "MD": "摩尔多瓦", "RS": "塞尔维亚", "HR": "克罗地亚", "SI": "斯洛文尼亚",
    "LU": "卢森堡", "IS": "冰岛", "CY": "塞浦路斯", "MT": "马耳他", "BY": "白俄罗斯",
}

_GEO_DB = None
_IP_CACHE = {}


def flag_of(code):
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return chr(0x1F1E6 + ord(code[0].upper()) - 65) + chr(0x1F1E6 + ord(code[1].upper()) - 65)


def _geo_reader():
    global _GEO_DB
    if _GEO_DB is None:
        try:
            import maxminddb
            p = os.path.join(APP_DIR, "core", "Country.mmdb")
            if os.path.exists(p):
                _GEO_DB = maxminddb.open_database(p)
        except Exception:
            _GEO_DB = False
    return _GEO_DB or None


def resolve_ip(host):
    host = str(host or "").strip()
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
        return host
    if host in _IP_CACHE:
        return _IP_CACHE[host]
    try:
        url = "https://dns.alidns.com/resolve?" + urllib.parse.urlencode({"name": host, "type": "A"})
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            j = json.loads(r.read())
        for a in j.get("Answer") or []:
            if a.get("type") == 1 and a.get("data"):
                _IP_CACHE[host] = a["data"]
                return a["data"]
    except Exception:
        pass
    return ""


def code_from_name(name):
    name = str(name or "")
    name = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}[^-]{1,8}-", "", name)
    for code in COUNTRY_INFO:
        if flag_of(code) in name:
            return code
    for code, cn in COUNTRY_INFO.items():
        if cn in name:
            return code
    m = re.search(r"(?:^|[^A-Za-z])([A-Z]{2})(?:[_-]|$|[^A-Za-z])", name)
    if m and m.group(1) in COUNTRY_INFO:
        return m.group(1)
    return ""


def detect_country_code(proxy):
    srv = str(proxy.get("server", ""))
    is_ip = bool(re.match(r"^\d+\.\d+\.\d+\.\d+$", srv))
    if not is_ip:
        code = code_from_name(proxy.get("name", ""))
        if code:
            return code
    ip = resolve_ip(srv)
    if ip:
        try:
            reader = _geo_reader()
            if reader:
                rec = reader.get(ip) or {}
                code = (rec.get("country") or {}).get("iso_code") or ""
                if code in COUNTRY_INFO:
                    return code
        except Exception:
            pass
    return code_from_name(proxy.get("name", "")) or "UN"


def label_node(proxy):
    code = detect_country_code(proxy)
    cn = COUNTRY_INFO.get(code, "未知")
    prefix = f"{flag_of(code)}{cn}-"
    name = str(proxy.get("name", "")).strip()
    if name.startswith(prefix):
        return name
    n = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}[^-]{1,8}-", "", name)
    n = re.sub(r"^🌐", "", n)
    n = re.sub(r"^UDP-", "", n)
    n = re.sub(r"^[A-Z]{2}-(?=[\U0001F1E6-\U0001F1FF])", "", n)
    n = re.sub(r"^[\U0001F1E6-\U0001F1FF]{2}", "", n).strip()
    m = re.match(r"^([A-Za-z]{2})[_-](.+)$", n)
    if m and m.group(1).upper() != code and m.group(1).upper() in COUNTRY_INFO:
        n = m.group(2)
    if n.startswith(cn):
        n = n[len(cn):].lstrip(" |_-")
    if not n:
        n = name
    return prefix + n


def relabel_nodes_file(path=None):
    path = path or NODES_FILE
    with open(path, encoding="utf-8") as f:
        text = f.read()
    header = "\n".join(l for l in text.splitlines() if l.startswith("#"))
    cfg = yaml.safe_load(text) or {}
    proxies = cfg.get("proxies") or []
    used = set()
    for p in proxies:
        n = label_node(p)
        base = n
        i = 2
        while n in used:
            n = f"{base} ({i})"
            i += 1
        used.add(n)
        p["name"] = n
    names = [p["name"] for p in proxies]
    cfg["proxies"] = proxies
    for g in cfg.get("proxy-groups") or []:
        if g.get("name") in ("PROXY", "AUTO"):
            g["proxies"] = list(names)
    body = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=1000)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write((header + "\n" if header else "") + body)
    return proxies


def write_nodes_yaml(picked, path=None, stats=None):
    path = path or NODES_FILE
    stats = stats or {}
    proxies = [x["proxy"] for x in picked if str(x["proxy"].get("type", "")).lower() in UDP_TYPES]
    used = set()
    for p in proxies:
        n = label_node(p)
        base = n
        i = 2
        while n in used:
            n = f"{base} ({i})"
            i += 1
        used.add(n)
        p["name"] = n
    names = [p["name"] for p in proxies]
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    header = (
        f"# 生成时间 {ts}  游戏链路复测版（March of Empires 直连口径）\n"
        f"# 复测口径: Gameloft 联邦网关 {FED_URL} (fed) + gstatic 基准 (gen)，unified-delay，mihomo 内核实测\n"
        f"# 筛选判据: gen≤{LATENCY_LIMIT}ms 且 fed≤{LATENCY_LIMIT}ms；全部节点已声明 udp: true；节点存储上限 {TARGET_NODES} 个\n"
        f"# 本次更新: 保留可用 {stats.get('kept', len(proxies))} 个，删除不可用 {stats.get('removed', 0)} 个，新增 {stats.get('added', 0)} 个\n"
        f"# 本文件共 {len(proxies)} 个节点（自动抓取筛选写入，节点名含国家标识）\n"
    )
    cfg = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "external-controller": "127.0.0.1:9097",
        "dns": {"enable": True, "ipv6": False, "enhanced-mode": "fake-ip", "fake-ip-range": "198.18.0.1/16",
                "nameserver": ["223.5.5.5", "119.29.29.29"]},
        "proxies": proxies,
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": list(names)},
            {"name": "AUTO", "type": "url-test", "proxies": list(names), "url": GEN_URL, "interval": 300, "tolerance": 50},
        ],
        "rules": ["MATCH,PROXY"],
    }
    body = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False, width=1000)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(header + body)
    return proxies


def update_nodes(progress=None):
    def emit(msg):
        log(msg)
        if progress:
            progress(msg)

    existing = load_nodes()
    kept_rows = []
    removed = 0
    if existing:
        emit(f"检查现有 {len(existing)} 个节点是否可用...")
        kept_rows, failed = test_existing(existing, emit)
        removed = len(existing) - len(kept_rows)
        emit(f"现有节点检测完成：可用 {len(kept_rows)} 个，删除不可用 {removed} 个")
    else:
        emit("当前没有节点，开始抓取新节点...")

    if len(kept_rows) >= TARGET_NODES:
        kept_rows = kept_rows[:TARGET_NODES]
        proxies = write_nodes_yaml(kept_rows, stats={"kept": len(kept_rows), "removed": removed, "added": 0})
        state = load_state()
        state["last_update"] = time.strftime("%Y-%m-%d %H:%M:%S")
        state["last_update_date"] = time.strftime("%Y-%m-%d")
        names = [p["name"] for p in proxies]
        if state.get("selected_node") not in names:
            state["selected_node"] = names[0]
        state["stats"] = {"kept": len(kept_rows), "removed": removed, "added": 0, "written": len(proxies),
                          "best": kept_rows[0]["best"], "worst": kept_rows[-1]["best"]}
        save_state(state)
        emit(f"节点已满 {TARGET_NODES} 个且全部可用，无需抓取新节点")
        return {"proxies": proxies, "picked": kept_rows, "state": state}

    need = TARGET_NODES - len(kept_rows)
    emit(f"需要补充 {need} 个新节点，开始抓取订阅源...")
    candidates, _ = scrape_candidates(emit)
    existing_keys = {proxy_key(p) for p in existing}
    new_candidates = [p for p in candidates if proxy_key(p) not in existing_keys]
    emit(f"共获取 {len(new_candidates)} 个新候选节点")
    rows = test_proxies(new_candidates, emit, label="候选")
    used_subnets = {subnet_of(x["proxy"]) for x in kept_rows}
    new_rows = select_new(rows, need, used_subnets)
    emit(f"新节点筛选完成：达标 {len(rows)} 个，选取 {len(new_rows)} 个")
    final_rows = kept_rows + new_rows
    if not final_rows:
        emit("更新失败：没有符合条件的节点，保留原节点文件")
        return None
    proxies = write_nodes_yaml(final_rows, stats={"kept": len(kept_rows), "removed": removed, "added": len(new_rows)})
    state = load_state()
    state["last_update"] = time.strftime("%Y-%m-%d %H:%M:%S")
    state["last_update_date"] = time.strftime("%Y-%m-%d")
    names = [p["name"] for p in proxies]
    if state.get("selected_node") not in names:
        state["selected_node"] = names[0]
    state["stats"] = {"kept": len(kept_rows), "removed": removed, "added": len(new_rows), "written": len(proxies),
                      "best": min(x["best"] for x in final_rows), "worst": max(x["best"] for x in final_rows)}
    save_state(state)
    emit(f"节点更新完成：保留 {len(kept_rows)} 个，删除 {removed} 个，新增 {len(new_rows)} 个，共 {len(proxies)} 个")
    return {"proxies": proxies, "picked": final_rows, "state": state}
