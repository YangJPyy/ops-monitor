"""Bounded, read-only probes and local resource samples."""
import fnmatch
import http.client
import os
import shutil
import socket
import ssl
import time
from pathlib import Path
from urllib.parse import urlsplit

TLS = ssl.create_default_context()


def backup(c):
    dates = []
    with os.scandir(c["directory"]) as files:
        for f in files:
            if fnmatch.fnmatchcase(f.name, c["pattern"]) and f.is_file(follow_symlinks=False):
                dates.append(int(f.stat(follow_symlinks=False).st_mtime))
    if not dates:
        return dict(state="down", detail="未找到备份", count=0)
    latest = max(dates)
    age = time.time() - latest
    detail = "备份时间异常" if age < -60 else "备份超期" if age > c["max_hours"] * 3600 else "备份正常"
    return dict(state="ok" if detail == "备份正常" else "down", detail=detail,
                count=len(dates), latest=latest)


def network(c, cfg):
    timeout, expiry = cfg["timeout"], None
    state, detail = "ok", "连接成功"
    if "statuses" in c:
        url = urlsplit(c["target"])
        if url.scheme == "https":
            conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=timeout, context=TLS)
        else:
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=timeout)
        try:
            conn.connect()
            if url.scheme == "https":
                expiry = conn.sock.getpeercert()["notAfter"]
            conn.request("GET", url.path or "/", headers={"Connection": "close"})
            with conn.getresponse() as res:
                detail = f"HTTP {res.status}"
                if res.status not in (c["statuses"] or range(200, 400)):
                    state = "down"
        finally:
            conn.close()
    else:
        with socket.create_connection((c["host"], c["port"]), timeout) as sock:
            if c["kind"] == "TLS":
                with TLS.wrap_socket(sock, server_hostname=c["host"]) as secure:
                    expiry = secure.getpeercert()["notAfter"]
                    detail = secure.version()
    out = dict(state=state, detail=detail)
    if expiry:
        out["expiry"] = int(ssl.cert_time_to_seconds(expiry))
        if state == "ok" and out["expiry"] - time.time() <= cfg["cert_days"] * 86400:
            out.update(state="warn", detail=detail + " · 证书临期")
    return out


def probe(c, cfg):
    start = time.monotonic()
    try:
        out = backup(c) if c["kind"] == "备份" else network(c, cfg)
    except ssl.SSLCertVerificationError:
        out = dict(state="down", detail="证书校验失败")
    except ssl.SSLError:
        out = dict(state="down", detail="TLS 握手失败")
    except socket.gaierror:
        out = dict(state="down", detail="域名解析失败")
    except TimeoutError:
        out = dict(state="down", detail="连接超时")
    except ConnectionRefusedError:
        out = dict(state="down", detail="连接被拒绝")
    except (OSError, ValueError, http.client.HTTPException):
        out = dict(state="down", detail="备份目录读取失败" if c["kind"] == "备份" else "连接失败")
    return dict(out, ts=int(time.time()), ms=round((time.monotonic() - start) * 1000, 1))


class Resources:
    def __init__(self):
        self.prev = {}

    def sample(self):
        out = {}
        try:
            total, used, _ = shutil.disk_usage("/")
            out["disk"] = [used, total]
            mem = {line.split(":")[0]: int(line.split()[1]) * 1024
                   for line in Path("/proc/meminfo").read_text().splitlines()}
            out["ram"] = [mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"]]
            ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
            cpu = sum(ticks), ticks[3] + ticks[4]
            if "cpu" in self.prev:
                total, idle = self.prev["cpu"]
                if cpu[0] > total:
                    out["cpu"] = round(100 * (1 - (cpu[1] - idle) / (cpu[0] - total)), 1)
            self.prev["cpu"] = cpu
            devs = [line.split(":", 1) for line in Path("/proc/net/dev").read_text().splitlines()[2:]]
            stats = {dev.strip(): (int(v.split()[0]), int(v.split()[8]))
                     for dev, v in devs if dev.strip() != "lo"}
            now = time.monotonic()
            if "net" in self.prev:
                then, old = self.prev["net"]
                out["net"] = [round(sum(max(0, stats[d][i] - old[d][i])
                                        for d in stats.keys() & old.keys()) / (now - then))
                              for i in (0, 1)]
            self.prev["net"] = now, stats
        except (OSError, ValueError, KeyError, IndexError):
            pass
        return out
