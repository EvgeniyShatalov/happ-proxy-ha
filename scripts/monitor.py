#!/usr/bin/env python3
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

HAPP_HOME = Path("/home/babay/.config/happ-cli")
HAPP_HOME_STR = str(HAPP_HOME)
HAPP_DEFAULT_SERVER = "3"
DEFAULT_FILE = Path("/etc/default/happ-proxy")
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 18080

SERVICES = ["happ-proxy", "happ-lan-socks", "happ-lan-http", "mtproxyl-telemt"]
MONITOR_SERVICE = "proxy-monitor"
TRACK_PORTS = [443, 9090, 9091, 10808, 10809, 10818, 10819, 18080]
PROXY_PORTS = {10808, 10809}
INTERNAL_PORTS = {10818, 10819}

EXCLUDED_TAG_MARKERS = (
    "осталось",
    "(осталось",
    "осталось:",
    "белые списки",
    "белый список",
    "белых списков",
    "whitelist",
    "white list",
)

_state_lock = threading.Lock()
_vpn_lock = threading.Lock()
_servers_lock = threading.Lock()
_ping_lock = threading.Lock()
_cpu_prev = None
_net_prev = None
_ip_cache = {"ts": 0, "data": None}
_servers_cache = {"ts": 0, "data": None}
_ping_cache = {"ts": 0, "results": {}, "in_progress": False}
PING_CACHE_TTL = 300
_vpn_last_ok = {"ts": 0, "exit_ip": None, "direct_ip": None, "socks_ip": None, "http_ip": None}
VPN_STALE_SEC = 120


def is_excluded_tag(tag: str) -> bool:
    t = (tag or "").strip().lower()
    if not t:
        return False
    return any(m in t for m in EXCLUDED_TAG_MARKERS)


def run_cmd(cmd, timeout=8):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return 1, "", f"error: {e}"


def tcp_ping(address, timeout=1.0):
    host, _, port = address.rpartition(":")
    host = host.strip("[]")
    if not host or not port.isdigit():
        return None
    try:
        t0 = time.perf_counter()
        with socket.create_connection((host, int(port)), timeout=timeout):
            pass
        return round((time.perf_counter() - t0) * 1000)
    except Exception:
        return None


def ping_many(servers, timeout=1.0, max_workers=40):
    results = {}
    if not servers:
        return results

    def one(s):
        return s["index"], tcp_ping(s["address"], timeout)

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for idx, ms in ex.map(one, servers):
            results[str(idx)] = ms
    return results


def ping_all_valid(force=False, max_age=PING_CACHE_TTL):
    with _ping_lock:
        now = time.time()
        if not force and _ping_cache["results"] and (now - _ping_cache["ts"]) < max_age:
            return dict(_ping_cache["results"])
        if _ping_cache["in_progress"]:
            for _ in range(300):
                if not _ping_cache["in_progress"]:
                    break
                time.sleep(0.1)
            return dict(_ping_cache["results"])
        _ping_cache["in_progress"] = True

    try:
        servers = get_servers(force=False).get("servers", [])
        results = ping_many(servers, timeout=1.0, max_workers=40)
        with _ping_lock:
            _ping_cache["results"] = results
            _ping_cache["ts"] = time.time()
        return results
    finally:
        with _ping_lock:
            _ping_cache["in_progress"] = False


def get_best_server(force_ping=False):
    servers_data = get_servers(force=True)
    valid = servers_data.get("servers", [])
    if not valid:
        return {"ok": False, "error": "no valid servers"}
    results = ping_all_valid(force=force_ping)
    candidates = []
    for s in valid:
        ms = results.get(str(s["index"]))
        if ms is not None:
            candidates.append((ms, s))
    if not candidates:
        return {
            "ok": False,
            "error": "no reachable servers",
            "pinged": len(valid),
            "cached_age_sec": int(time.time() - _ping_cache["ts"]) if _ping_cache["ts"] else None,
        }
    candidates.sort(key=lambda x: x[0])
    best_ms, best = candidates[0]
    return {
        "ok": True,
        "best": best,
        "best_ping_ms": best_ms,
        "candidates_count": len(candidates),
        "total_valid": len(valid),
        "top": [
            {"index": s["index"], "ping_ms": ms, "address": s["address"],
             "protocol": s["protocol"], "tag": s["tag"]}
            for ms, s in candidates[:5]
        ],
        "cached_age_sec": int(time.time() - _ping_cache["ts"]) if _ping_cache["ts"] else None,
    }


def service_status(name):
    code, out, _ = run_cmd(["systemctl", "is-active", name], timeout=2)
    state = out.strip() or ("active" if code == 0 else "unknown")
    _, out2, _ = run_cmd(["systemctl", "is-enabled", name], timeout=2)
    enabled = out2.strip() or "unknown"
    return {"state": state, "enabled": enabled}


def ports_status():
    _, out, _ = run_cmd(["ss", "-tlnpH"], timeout=3)
    res = {str(p): {"listening": False, "addresses": [], "process": None} for p in TRACK_PORTS}
    for line in out.splitlines():
        for p in TRACK_PORTS:
            if f":{p} " in line or re.search(rf":{p}\b", line):
                token = None
                for part in line.split():
                    if f":{p}" in part:
                        token = part
                        break
                proc = re.search(r'users:\(\("([^"]+)"', line)
                item = res[str(p)]
                item["listening"] = True
                if token and token not in item["addresses"]:
                    item["addresses"].append(token)
                if proc and not item["process"]:
                    item["process"] = proc.group(1)
    return res


def connections_status():
    _, out, _ = run_cmd(["ss", "-tnpH", "state", "established"], timeout=3)
    by_port = {}
    clients = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        local, peer = parts[3], parts[4]
        try:
            lport = int(local.rsplit(":", 1)[-1])
        except Exception:
            continue
        if lport in TRACK_PORTS:
            by_port[str(lport)] = by_port.get(str(lport), 0) + 1
        if lport in PROXY_PORTS:
            pip = peer.rsplit(":", 1)[0].strip("[]")
            if not pip.startswith("127.") and pip not in ("::1", ""):
                clients.add(pip)
    proxy_total = sum(by_port.get(str(p), 0) for p in PROXY_PORTS)
    internal_total = sum(by_port.get(str(p), 0) for p in INTERNAL_PORTS)
    return {
        "by_local_port": by_port,
        "proxy_total": proxy_total,
        "internal_total": internal_total,
        "unique_clients": sorted(clients)[:20],
    }


def system_metrics():
    global _cpu_prev, _net_prev
    load1, load5, load15 = os.getloadavg()
    cpu_count = os.cpu_count() or 1
    try:
        with open("/proc/stat") as f:
            vals = list(map(int, f.readline().split()[1:]))
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
    except Exception:
        idle = total = 0
    usage = 0.0
    now = time.time()
    with _state_lock:
        prev = _cpu_prev
        _cpu_prev = (idle, total, now)
    if prev and total - prev[1] > 0:
        usage = round(100.0 * (1.0 - (idle - prev[0]) / (total - prev[1])), 1)
    elif total > 0:
        usage = round(100.0 * (1.0 - idle / total), 1)
    mem = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.strip().split()[0])
        total_mb = mem.get("MemTotal", 0) / 1024
        avail_mb = mem.get("MemAvailable", 0) / 1024
        used_mb = max(total_mb - avail_mb, 0)
        swap_total = mem.get("SwapTotal", 0) / 1024
        swap_free = mem.get("SwapFree", 0) / 1024
        swap_used = max(swap_total - swap_free, 0)
    except Exception:
        total_mb = used_mb = swap_used = 0
    mem_pct = round(used_mb / total_mb * 100, 1) if total_mb else 0
    du = shutil.disk_usage("/")
    disk_total_gb = round(du.total / 1024**3, 1)
    disk_used_gb = round(du.used / 1024**3, 1)
    disk_pct = round(du.used / du.total * 100, 1) if du.total else 0
    try:
        uptime = int(float(open("/proc/uptime").read().split()[0]))
    except Exception:
        uptime = 0
    rx = tx = 0
    try:
        with open("/proc/net/dev") as f:
            lines = f.readlines()[2:]
        for line in lines:
            iface, rest = line.split(":", 1)
            if iface.strip() == "lo":
                continue
            data = rest.split()
            rx += int(data[0])
            tx += int(data[8])
    except Exception:
        pass
    with _state_lock:
        prev = _net_prev
        _net_prev = (rx, tx, time.time())
    rx_rate = tx_rate = 0
    if prev:
        dt = time.time() - prev[2]
        if dt > 0:
            rx_rate = int(max(rx - prev[0], 0) / dt)
            tx_rate = int(max(tx - prev[1], 0) / dt)
    return {
        "load1": round(load1, 2), "load5": round(load5, 2), "load15": round(load15, 2),
        "cpu_count": cpu_count, "cpu_usage_pct": usage,
        "mem_total_mb": round(total_mb), "mem_used_mb": round(used_mb), "mem_used_pct": mem_pct,
        "swap_used_mb": round(swap_used),
        "disk_total_gb": disk_total_gb, "disk_used_gb": disk_used_gb, "disk_used_pct": disk_pct,
        "uptime_sec": uptime,
        "net_rx_bytes": rx, "net_tx_bytes": tx,
        "net_rx_rate_bps": rx_rate, "net_tx_rate_bps": tx_rate,
    }


def read_proc(pid):
    try:
        cmdline = open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace").strip()
        rss_kb = None
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss_kb = int(line.split()[1])
                    break
        stat = open(f"/proc/{pid}/stat").read()
        rp = stat.rfind(")")
        rest = stat[rp + 2:].split()
        starttime = int(rest[19])
        btime = 0
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("btime "):
                    btime = int(line.split()[1])
                    break
        clk = os.sysconf("SC_CLK_TCK")
        elapsed = int(time.time() - (btime + starttime / clk))
        return {
            "pid": pid, "cmdline": cmdline[:200], "rss_mb": round((rss_kb or 0) / 1024, 1),
            "uptime_sec": elapsed,
        }
    except Exception:
        return None


def find_processes(pattern):
    _, out, _ = run_cmd(["pgrep", "-f", pattern], timeout=2)
    pids = [int(x) for x in out.splitlines() if x.strip().isdigit()]
    res = []
    for pid in pids:
        info = read_proc(pid)
        if info:
            res.append(info)
    return res


def read_selector():
    selector = HAPP_DEFAULT_SERVER
    if DEFAULT_FILE.exists():
        for line in DEFAULT_FILE.read_text(errors="replace").splitlines():
            if line.startswith("HAPP_SERVER="):
                selector = line.split("=", 1)[1].strip().strip('"') or HAPP_DEFAULT_SERVER
    return selector


def set_selector(index):
    tmp = "/etc/default/happ-proxy.tmp"
    with open(tmp, "w") as f:
        f.write(f"HAPP_SERVER={index}\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, str(DEFAULT_FILE))


def get_servers(force=False):
    with _servers_lock:
        now = time.time()
        if not force and _servers_cache["data"] is not None and now - _servers_cache["ts"] < 60:
            return _servers_cache["data"]

    code, out, err = run_cmd(["/usr/local/bin/happ", "--home", HAPP_HOME_STR, "list"], timeout=8)
    servers = []
    excluded = []

    for line in out.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^(\d+)\s+(\S+)\s+(\S+)\s*(.*)$", s)
        if m:
            tag = m.group(4).strip()
            if is_excluded_tag(tag):
                excluded.append({"index": int(m.group(1)), "address": m.group(3), "tag": tag})
                continue
            servers.append({
                "index": int(m.group(1)),
                "protocol": m.group(2),
                "address": m.group(3),
                "tag": tag,
            })

    selector = read_selector()
    active = None
    for s in servers:
        if str(s["index"]) == str(selector):
            active = s
            break

    data = {
        "count": len(servers),
        "current": selector,
        "active_server": active,
        "servers": servers,
        "excluded": excluded,
        "excluded_count": len(excluded),
        "returncode": code,
        "error": err[:300] if code != 0 else None,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    with _servers_lock:
        _servers_cache["data"] = data
        _servers_cache["ts"] = time.time()
    return data


def curl_ip(extra=None, url="ifconfig.me"):
    cmd = ["curl", "-4", "-s", "--max-time", "4"] + (extra or []) + [url]
    t0 = time.perf_counter()
    code, out, err = run_cmd(cmd, timeout=6)
    latency = round((time.perf_counter() - t0) * 1000)
    m = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", out)
    return {
        "ok": code == 0 and bool(m),
        "ip": m.group(0) if m else None,
        "latency_ms": latency,
        "returncode": code,
        "error": err[:200] if code != 0 else None,
        "raw": out[:100],
    }


def get_vpn_ips(force=False):
    with _vpn_lock:
        now = time.time()
        if not force and _ip_cache["data"] is not None and now - _ip_cache["ts"] < 60:
            return _ip_cache["data"]

        with ThreadPoolExecutor(max_workers=3) as ex:
            f_direct = ex.submit(curl_ip, [])
            f_socks = ex.submit(curl_ip, ["--socks5-hostname", "127.0.0.1:10818"])
            f_http = ex.submit(curl_ip, ["-x", "http://127.0.0.1:10819"])
            direct = f_direct.result()
            socks = f_socks.result()
            http = f_http.result()

        exit_ip = http["ip"] or socks["ip"]
        direct_ip = direct["ip"]
        vpn_active = bool(exit_ip) and (direct_ip is None or exit_ip != direct_ip)

        now_ts = time.time()
        if vpn_active:
            _vpn_last_ok["ts"] = now_ts
            _vpn_last_ok["exit_ip"] = exit_ip
            _vpn_last_ok["direct_ip"] = direct_ip
            _vpn_last_ok["socks_ip"] = socks["ip"]
            _vpn_last_ok["http_ip"] = http["ip"]
        else:
            age = now_ts - _vpn_last_ok["ts"]
            if _vpn_last_ok["exit_ip"] and age < VPN_STALE_SEC:
                exit_ip = _vpn_last_ok["exit_ip"]
                direct_ip = _vpn_last_ok["direct_ip"]
                vpn_active = True

        stale_age = int(now_ts - _vpn_last_ok["ts"]) if _vpn_last_ok["ts"] else None

        data = {
            "direct_ip": direct_ip,
            "exit_ip_socks": socks["ip"],
            "exit_ip_http": http["ip"],
            "exit_ip": exit_ip,
            "vpn_active": vpn_active,
            "vpn_active_stale": stale_age,
            "last_ok_ts": _vpn_last_ok["ts"],
            "direct": direct,
            "socks": socks,
            "http": http,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        _ip_cache["data"] = data
        _ip_cache["ts"] = time.time()
        return data


def http_get_bytes(url, timeout=1.5, limit=200000):
    req = urllib.request.Request(url, headers={"User-Agent": "proxy-monitor/1.0"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return r.status, r.read(limit)


def get_telemt(active=False):
    if not active:
        return {"available": False, "reason": "service inactive", "api": {}, "metrics": {}}

    api = {}
    for path in ("/v1/stats", "/v1/info"):
        try:
            status, raw = http_get_bytes(f"http://127.0.0.1:9091{path}", timeout=1.2, limit=100000)
            if status == 200:
                try:
                    api[path] = json.loads(raw.decode("utf-8", "replace"))
                except Exception:
                    api[path] = raw.decode("utf-8", "replace")[:300]
        except Exception:
            pass

    metrics = {}
    metrics_total = 0
    try:
        status, raw = http_get_bytes("http://127.0.0.1:9090/metrics", timeout=1.2, limit=200000)
        if status == 200:
            text = raw.decode("utf-8", "replace")
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.rsplit(" ", 1)
                if len(parts) != 2:
                    continue
                name, val = parts
                try:
                    f = float(val)
                except Exception:
                    continue
                metrics_total += 1
                if len(metrics) < 200:
                    metrics[name] = f
    except Exception:
        pass

    return {"available": bool(api or metrics), "api": api, "metrics": metrics, "metrics_total": metrics_total}


def get_logs(service, lines=50):
    if service not in SERVICES + [MONITOR_SERVICE]:
        return {"error": "unknown service", "lines": []}
    code, out, err = run_cmd(
        ["journalctl", "-u", service, "-n", str(max(1, min(lines, 300))), "--no-pager", "-o", "short-iso"],
        timeout=5,
    )
    return {"service": service, "returncode": code, "lines": out.splitlines(), "error": err[:200] if err else None}


def last_errors():
    res = {}
    for svc in ("happ-proxy", "mtproxyl-telemt"):
        code, out, _ = run_cmd(
            ["journalctl", "-u", svc, "--since", "10 min ago", "-n", "200", "--no-pager", "-o", "short-iso"],
            timeout=3,
        )
        lines = []
        if code == 0:
            for line in out.splitlines():
                if re.search(r"(?i)\b(error|warn|fail|fatal)\b", line):
                    lines.append(line[:300])
        res[svc] = lines[-5:]
    return res


def collect_status():
    services = {svc: service_status(svc) for svc in SERVICES}
    services[MONITOR_SERVICE] = service_status(MONITOR_SERVICE)
    servers = get_servers()

    active = servers.get("active_server")
    active_ping = None
    if active and active.get("address"):
        active_ping = tcp_ping(active["address"], timeout=0.8)

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "hostname": os.uname().nodename,
        "services": services,
        "ports": ports_status(),
        "connections": connections_status(),
        "system": system_metrics(),
        "happ": {
            "selected_selector": read_selector(),
            "active_server": active,
            "servers_count": servers.get("count"),
            "excluded_count": servers.get("excluded_count"),
            "active_server_ping_ms": active_ping,
        },
        "vpn": get_vpn_ips(),
        "telemt": get_telemt(services.get("mtproxyl-telemt", {}).get("state") == "active"),
        "errors": last_errors(),
        "processes": {
            "happ": find_processes("/usr/local/bin/happ"),
            "telemt": find_processes("mtproxyl-telemt"),
        },
    }


def allowed_clients():
    raw = os.environ.get("ALLOWED_CLIENTS", "127.0.0.1,::1")
    return [x.strip() for x in raw.split(",") if x.strip()]


def ip_allowed(ip_str):
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for item in allowed_clients():
        if "/" in item:
            try:
                if addr in ipaddress.ip_network(item, strict=False):
                    return True
            except ValueError:
                pass
        else:
            if ip_str == item:
                return True
    return False


def token_value():
    return os.environ.get("PROXY_API_TOKEN", "")


def reset_caches():
    with _vpn_lock:
        _ip_cache["ts"] = 0
    with _servers_lock:
        _servers_cache["ts"] = 0


def ensure_valid_selector(servers_data=None, restart=True):
    servers_data = servers_data or get_servers(force=True)
    valid = servers_data.get("servers", [])
    if not valid:
        return {"ok": False, "error": "no valid servers"}

    cur = str(read_selector())
    if any(str(s["index"]) == cur for s in valid):
        return {"ok": True, "changed": False, "selector": cur}

    first = str(valid[0]["index"])
    set_selector(first)
    if restart:
        run_cmd(["systemctl", "restart", "happ-proxy"], timeout=30)
        reset_caches()

    return {
        "ok": True,
        "changed": True,
        "from": cur,
        "selector": first,
        "active_server": valid[0],
    }


def do_next_valid():
    servers_data = get_servers(force=True)
    valid = servers_data.get("servers", [])
    if not valid:
        return False, {"ok": False, "error": "no valid servers"}

    cur = str(read_selector())
    pos = next((i for i, s in enumerate(valid) if str(s["index"]) == cur), -1)
    nxt = valid[(pos + 1) % len(valid)] if pos >= 0 else valid[0]

    set_selector(nxt["index"])
    code, out, err = run_cmd(["systemctl", "restart", "happ-proxy"], timeout=30)
    reset_caches()

    return code == 0, {
        "ok": code == 0,
        "from": cur,
        "selector": str(nxt["index"]),
        "active_server": nxt,
        "returncode": code,
        "stderr": err[:300],
    }


def selector_watchdog(interval=30):
    while True:
        try:
            res = ensure_valid_selector(restart=True)
            if res.get("changed"):
                print(
                    f"[watchdog] selector {res.get('from')} -> {res.get('selector')} (excluded/invalid)",
                    flush=True,
                )
        except Exception as e:
            print(f"[watchdog] error: {e}", flush=True)
        time.sleep(interval)


def do_set_server(idx):
    servers = get_servers(force=True)
    valid = servers.get("servers", [])

    if not any(s["index"] == idx for s in valid):
        excl = [e for e in servers.get("excluded", []) if e.get("index") == idx]
        if excl:
            return False, {
                "ok": False,
                "error": "server is excluded and cannot be selected",
                "index": idx,
                "tag": excl[0].get("tag"),
            }
        return False, {
            "ok": False,
            "error": "server index not found",
            "count": servers.get("count"),
        }

    set_selector(idx)
    code, out, err = run_cmd(["systemctl", "restart", "happ-proxy"], timeout=30)
    reset_caches()
    servers2 = get_servers(force=True)

    res = {
        "ok": code == 0,
        "index": idx,
        "active_server": servers2.get("active_server"),
        "returncode": code,
        "stderr": err[:300],
    }
    return code == 0, res


def do_switch_best(force_ping=False):
    info = get_best_server(force_ping=force_ping)
    if not info.get("ok"):
        return False, info
    idx = info["best"]["index"]
    ok, res = do_set_server(idx)
    merged = dict(info)
    merged.update(res)
    merged["switched_to"] = idx
    return ok, merged


UI_HTML = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Happ Servers</title>
<style>
  :root{color-scheme:dark}
  body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:12px;background:#0f141b;color:#e6edf3}
  .top{position:sticky;top:0;background:#0f141b;padding-bottom:8px;z-index:5}
  .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  input,select,button{font-size:15px;padding:8px 10px;border-radius:10px;border:1px solid #2b3645;background:#161d26;color:#e6edf3}
  input{flex:1 1 220px;min-width:180px}
  button{cursor:pointer}
  button.primary{background:#1f6feb;border-color:#1f6feb}
  button.danger{background:#8b1e2d;border-color:#8b1e2d}
  button:disabled{opacity:.5;cursor:not-allowed}
  .badge{display:inline-block;padding:2px 7px;border-radius:999px;font-size:12px;background:#223042;margin-left:6px}
  .proto-vless{background:#1e3a5f}
  .proto-hysteria2{background:#4a235a}
  .country{display:inline-block;padding:2px 6px;border-radius:6px;background:#1b2430;font-size:12px;margin-right:6px;min-width:26px;text-align:center}
  .meta{color:#9fb0c3;font-size:13px;margin:6px 0}
  table{width:100%;border-collapse:collapse;margin-top:8px}
  th,td{padding:7px 6px;border-bottom:1px solid #223042;text-align:left;vertical-align:middle;font-size:14px}
  th{color:#9fb0c3;font-weight:600;position:sticky;top:128px;background:#0f141b;z-index:2}
  tr:hover{background:#141e2a}
  tr.active{background:#12301c;box-shadow:inset 3px 0 0 #3fb950}
  tr.active td{font-weight:600}
  .addr{word-break:break-all}
  .tag{color:#9fb0c3;font-size:12px}
  .status{font-size:13px;color:#9fb0c3;margin:8px 0;min-height:20px}
  .status.ok{color:#3fb950}
  .status.err{color:#f85149}
  .ping-good{color:#3fb950}
  .ping-mid{color:#d29922}
  .ping-bad{color:#f85149}
  .actions{display:flex;gap:6px;justify-content:flex-end}
  @media (max-width:640px){
    th:nth-child(4),td:nth-child(4),
    th:nth-child(5),td:nth-child(5){display:none}
    .actions button{padding:6px 8px;font-size:13px}
    th{top:160px}
  }
</style>
</head>
<body>
<div class="top">
  <div class="row">
    <strong>Серверы Happ</strong>
    <span id="summary" class="meta"></span>
  </div>
  <div class="row" style="margin-top:8px">
    <input id="q" type="search" placeholder="Поиск: номер, адрес, протокол...">
    <select id="proto">
      <option value="">Все протоколы</option>
      <option value="vless">VLESS</option>
      <option value="hysteria2">Hysteria2</option>
    </select>
    <select id="country">
      <option value="">Все локации</option>
    </select>
    <button class="primary" onclick="refresh(true)">Обновить</button>
  </div>
  <div class="row" style="margin-top:8px">
    <button onclick="pingVisible()">Проверить пинг</button>
    <button onclick="fixSelector()">Выбрать первый допустимый</button>
    <button onclick="restartHapp()">Перезапустить Happ</button>
    <button onclick="updateSub()">Обновить подписку</button>
    <span id="status" class="status"></span>
  </div>
</div>

<table>
  <thead>
    <tr>
      <th style="width:64px">#</th>
      <th style="width:110px">Протокол</th>
      <th>Адрес</th>
      <th>Тег</th>
      <th style="width:90px">Ping</th>
      <th style="width:110px"></th>
    </tr>
  </thead>
  <tbody id="tb"></tbody>
</table>

<script>
let servers = [];
let activeIndex = null;
let busy = false;
let pings = {};

const $ = (id) => document.getElementById(id);
const qEl = $('q'), protoEl = $('proto'), countryEl = $('country'), tb = $('tb');
const summary = $('summary'), statusEl = $('status');

function setStatus(text, kind='') {
  statusEl.textContent = text || '';
  statusEl.className = 'status ' + kind;
}

function guessCountry(address) {
  if (!address) return '';
  const first = address.split('.')[0].toLowerCase();
  const map = {
    'nl':'NL','de':'DE','se':'SE','ru':'RU','lt':'LT','nor':'NO','good':'EU','view':'EU',
    'portal':'EU','go':'EU','wordy':'EU','game':'EU'
  };
  if (map[first]) return map[first];
  if (/^[a-z]{2}$/.test(first)) return first.toUpperCase();
  if (address.includes('ru-media') || address.includes('ru.')) return 'RU';
  return '??';
}

function filteredServers() {
  const q = qEl.value.trim().toLowerCase();
  const proto = protoEl.value;
  const country = countryEl.value;
  return servers.filter(s => {
    if (proto && s.protocol !== proto) return false;
    if (country && guessCountry(s.address) !== country) return false;
    if (!q) return true;
    return String(s.index).includes(q) ||
      s.address.toLowerCase().includes(q) ||
      s.protocol.toLowerCase().includes(q) ||
      (s.tag || '').toLowerCase().includes(q);
  });
}

function render() {
  const filtered = filteredServers();
  summary.textContent = `Показано: ${filtered.length} из ${servers.length}. Активный: #${activeIndex ?? '?'}`;
  tb.innerHTML = '';

  const frag = document.createDocumentFragment();
  for (const s of filtered) {
    const tr = document.createElement('tr');
    const isActive = String(s.index) === String(activeIndex);
    if (isActive) tr.className = 'active';

    const countryCode = guessCountry(s.address);
    const tagText = (s.tag && !s.tag.includes('Выберите страну') && !s.tag.includes('автоматически')) ? s.tag : '';

    const tdIdx = document.createElement('td');
    tdIdx.textContent = s.index;

    const tdProto = document.createElement('td');
    const badge = document.createElement('span');
    badge.className = 'badge proto-' + s.protocol;
    badge.textContent = s.protocol;
    tdProto.appendChild(badge);

    const tdAddr = document.createElement('td');
    tdAddr.className = 'addr';
    const cSpan = document.createElement('span');
    cSpan.className = 'country';
    cSpan.textContent = countryCode;
    tdAddr.appendChild(cSpan);
    tdAddr.appendChild(document.createTextNode(s.address));

    const tdTag = document.createElement('td');
    tdTag.className = 'tag';
    tdTag.textContent = tagText;

    const tdPing = document.createElement('td');
    const ms = pings[s.index];
    tdPing.textContent = (ms === null || ms === undefined) ? '—' : (ms + ' мс');
    if (ms !== null && ms !== undefined) {
      tdPing.className = ms < 80 ? 'ping-good' : (ms < 200 ? 'ping-mid' : 'ping-bad');
    }

    const tdAct = document.createElement('td');
    const btn = document.createElement('button');
    btn.className = isActive ? '' : 'primary';
    btn.textContent = isActive ? 'Активен' : 'Выбрать';
    btn.disabled = isActive || busy;
    btn.onclick = () => switchServer(s.index);
    tdAct.appendChild(btn);

    tr.append(tdIdx, tdProto, tdAddr, tdTag, tdPing, tdAct);
    frag.appendChild(tr);
  }
  tb.appendChild(frag);
}

function fillCountries() {
  const set = new Set();
  servers.forEach(s => set.add(guessCountry(s.address)));
  const cur = countryEl.value;
  countryEl.innerHTML = '<option value="">Все локации</option>';
  [...set].sort().forEach(c => {
    const o = document.createElement('option');
    o.value = c; o.textContent = c;
    countryEl.appendChild(o);
  });
  if ([...set].includes(cur)) countryEl.value = cur;
}

async function refresh(force=false) {
  try {
    const url = '/servers' + (force ? '?force=1' : '');
    const r = await fetch(url, {cache:'no-store'});
    const j = await r.json();
    servers = j.servers || [];
    activeIndex = j.current;
    fillCountries();
    render();

    if (activeIndex !== null && !servers.some(s => String(s.index) === String(activeIndex))) {
      setStatus('Внимание: активный сервер #' + activeIndex + ' исключён/недопустим. Выберите допустимый или нажмите «Выбрать первый допустимый».', 'err');
    } else if (force) {
      setStatus('Список обновлён', 'ok');
    }
  } catch (e) {
    setStatus('Ошибка загрузки: ' + e.message, 'err');
  }
}

async function switchServer(index) {
  if (busy) return;
  if (!servers.some(s => String(s.index) === String(index))) {
    setStatus('Этот сервер исключён и не может быть выбран', 'err');
    return;
  }
  busy = true;
  render();
  setStatus(`Переключаю на #${index}...`);
  try {
    const r = await fetch('/ui/api/switch?index=' + encodeURIComponent(index), {method:'POST'});
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || 'switch failed');
    setStatus(`Готово: активен #${j.index} (${j.active_server?.address || 'ok'})`, 'ok');
    await refresh(false);
  } catch (e) {
    setStatus('Ошибка переключения: ' + e.message, 'err');
  } finally {
    busy = false;
    render();
  }
}

async function fixSelector() {
  if (!servers.length) {
    setStatus('Нет допустимых серверов', 'err');
    return;
  }
  await switchServer(servers[0].index);
}

async function pingVisible() {
  if (busy) return;
  const filtered = filteredServers();
  if (!filtered.length) {
    setStatus('Нет серверов для пинга', 'err');
    return;
  }
  const indices = filtered.map(s => s.index).join(',');
  busy = true;
  render();
  setStatus(`Пингую ${filtered.length} серверов...`);
  try {
    const r = await fetch('/ping?indices=' + encodeURIComponent(indices));
    const j = await r.json();
    pings = Object.assign({}, pings, j.results || {});
    setStatus(`Пинг завершён (${j.count} серверов)`, 'ok');
  } catch (e) {
    setStatus('Ошибка пинга: ' + e.message, 'err');
  } finally {
    busy = false;
    render();
  }
}

async function restartHapp() {
  if (busy) return;
  busy = true; render();
  setStatus('Перезапуск Happ...');
  try {
    const r = await fetch('/ui/api/restart', {method:'POST'});
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || 'restart failed');
    setStatus('Happ перезапущен', 'ok');
    await refresh(false);
  } catch (e) {
    setStatus('Ошибка перезапуска: ' + e.message, 'err');
  } finally { busy = false; render(); }
}

async function updateSub() {
  if (busy) return;
  busy = true; render();
  setStatus('Обновление подписки...');
  try {
    const r = await fetch('/ui/api/update-sub', {method:'POST'});
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || 'update failed');
    setStatus('Подписка обновлена', 'ok');
    await refresh(true);
  } catch (e) {
    setStatus('Ошибка обновления: ' + e.message, 'err');
  } finally { busy = false; render(); }
}

qEl.addEventListener('input', render);
protoEl.addEventListener('change', render);
countryEl.addEventListener('change', render);
refresh(true);
setInterval(() => refresh(false), 20000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, html):
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _client_ip(self):
        ip = self.client_address[0]
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        return ip

    def _client_allowed(self):
        return ip_allowed(self._client_ip())

    def _auth_ok(self, qs):
        tok = token_value()
        if not tok:
            return False
        supplied = self.headers.get("Authorization", "")
        if supplied.startswith("Bearer "):
            supplied = supplied[7:]
        if not supplied:
            supplied = self.headers.get("X-Auth-Token", "")
        if not supplied:
            supplied = (qs.get("token") or [""])[0]
        return supplied == tok

    def do_GET(self):
        if not self._client_allowed():
            self._send_json(403, {"error": "client not allowed", "ip": self._client_ip()})
            return
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path in ("/ui", "/ui/"):
            self._send_html(UI_HTML)
        elif parsed.path in ("/status", "/"):
            self._send_json(200, collect_status())
        elif parsed.path == "/servers":
            force = (qs.get("force") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(200, get_servers(force=force))
        elif parsed.path == "/servers/best":
            force = (qs.get("force") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(200, get_best_server(force_ping=force))
        elif parsed.path == "/ping":
            idx_raw = (qs.get("indices") or [""])[0]
            servers = get_servers(force=False).get("servers", [])
            if idx_raw:
                wanted = {int(x) for x in idx_raw.split(",") if x.strip().isdigit()}
                targets = [s for s in servers if s["index"] in wanted]
            else:
                targets = servers
            results = ping_many(targets)
            self._send_json(200, {
                "results": results,
                "count": len(targets),
                "ts": datetime.now(timezone.utc).isoformat(),
            })
        elif parsed.path == "/logs":
            service = (qs.get("service") or ["happ-proxy"])[0]
            lines_raw = (qs.get("lines") or ["50"])[0]
            lines = int(lines_raw) if lines_raw.isdigit() else 50
            self._send_json(200, get_logs(service, lines))
        elif parsed.path == "/health":
            self._send_json(200, {"ok": True, "time": datetime.now(timezone.utc).isoformat()})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self._client_allowed():
            self._send_json(403, {"error": "client not allowed"})
            return

        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        body = {}
        if raw:
            try:
                body = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                body = {}

        if parsed.path == "/ui/api/switch":
            idx_raw = str(body.get("index", (qs.get("index") or [""])[0])).strip()
            if not re.fullmatch(r"\d{1,4}", idx_raw):
                self._send_json(400, {"ok": False, "error": "index must be integer"})
                return
            ok, res = do_set_server(int(idx_raw))
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path == "/ui/api/restart":
            code, out, err = run_cmd(["systemctl", "restart", "happ-proxy"], timeout=30)
            reset_caches()
            self._send_json(200 if code == 0 else 500, {
                "ok": code == 0, "returncode": code, "stderr": err[:300]
            })
            return

        if parsed.path == "/ui/api/next-valid":
            ok, res = do_next_valid()
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path == "/ui/api/restart-service":
            service = str(body.get("service", (qs.get("service") or ["happ-proxy"])[0]))
            if service == "all":
                targets = SERVICES
            elif service in SERVICES:
                targets = [service]
            else:
                self._send_json(400, {"ok": False, "error": "unknown service", "allowed": SERVICES + ["all"]})
                return
            code, out, err = run_cmd(["systemctl", "restart"] + targets, timeout=40)
            reset_caches()
            self._send_json(200 if code == 0 else 500, {
                "ok": code == 0,
                "targets": targets,
                "returncode": code,
                "stderr": err[:300],
            })
            return

        if parsed.path == "/ui/api/switch-best":
            force = str(body.get("force", (qs.get("force") or ["0"])[0])).lower() in ("1", "true", "yes")
            ok, res = do_switch_best(force_ping=force)
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path == "/ui/api/update-sub":
            name = str(body.get("name", "imp"))
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name):
                self._send_json(400, {"ok": False, "error": "invalid name"})
                return
            code, out, err = run_cmd(
                ["/usr/local/bin/happ", "--home", HAPP_HOME_STR, "sub", "update", name],
                timeout=30,
            )
            reset_caches()
            servers = get_servers(force=True)
            if code == 0:
                ensure_valid_selector(servers, restart=True)
                servers = get_servers(force=True)
            self._send_json(200 if code == 0 else 500, {
                "ok": code == 0,
                "name": name,
                "returncode": code,
                "stdout": out[:800],
                "stderr": err[:300],
                "servers_count": servers.get("count"),
                "excluded_count": servers.get("excluded_count"),
            })
            return

        if not self._auth_ok(qs):
            self._send_json(403, {"error": "invalid or missing token"})
            return

        def param(name, default=None):
            if name in body:
                return body[name]
            return (qs.get(name) or [default])[0]

        if parsed.path == "/action/switch-best":
            force = str(param("force", "0")).lower() in ("1", "true", "yes")
            ok, res = do_switch_best(force_ping=force)
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path == "/action/next-valid":
            ok, res = do_next_valid()
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path in ("/action/restart", "/action/start", "/action/stop"):
            action = parsed.path.rsplit("/", 1)[-1]
            service = str(param("service", ""))
            if service == "all":
                targets = SERVICES
            elif service in SERVICES:
                targets = [service]
            else:
                self._send_json(400, {"error": "unknown service", "allowed": SERVICES + ["all"]})
                return
            code, out, err = run_cmd(["systemctl", action] + targets, timeout=40)
            reset_caches()
            self._send_json(200 if code == 0 else 500, {
                "ok": code == 0, "action": action, "targets": targets,
                "returncode": code, "stdout": out[:500], "stderr": err[:500],
            })
            return

        if parsed.path == "/action/set-server":
            idx_raw = str(param("index", "")).strip()
            if not re.fullmatch(r"\d{1,4}", idx_raw):
                self._send_json(400, {"error": "index must be integer"})
                return
            ok, res = do_set_server(int(idx_raw))
            self._send_json(200 if ok else 500, res)
            return

        if parsed.path == "/action/update-sub":
            name = str(param("name", "imp"))
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", name):
                self._send_json(400, {"error": "invalid subscription name"})
                return
            code, out, err = run_cmd(
                ["/usr/local/bin/happ", "--home", HAPP_HOME_STR, "sub", "update", name],
                timeout=30,
            )
            reset_caches()
            servers = get_servers(force=True)
            if code == 0:
                ensure_valid_selector(servers, restart=True)
                servers = get_servers(force=True)
            self._send_json(200 if code == 0 else 500, {
                "ok": code == 0, "name": name, "returncode": code,
                "stdout": out[:1000], "stderr": err[:500],
                "servers_count": servers.get("count"),
                "excluded_count": servers.get("excluded_count"),
            })
            return

        self._send_json(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        return


if __name__ == "__main__":
    try:
        ensure_valid_selector(restart=True)
    except Exception as e:
        print(f"startup ensure_valid_selector error: {e}", flush=True)
    threading.Thread(target=selector_watchdog, kwargs={"interval": 30}, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    print(f"proxy-monitor listening on {LISTEN_HOST}:{LISTEN_PORT}", flush=True)
    srv.serve_forever()