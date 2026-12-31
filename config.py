"""Public package configuration. Private targets live outside the source tree."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

APP_VERSION = "2026.12.31.11"
DEFAULT = {
    "interval": 30, "timeout": 5, "failures": 2, "cert_days": 14,
    "devices": [
        {"name": "本机", "group": "本地设备", "local": True,
         "services": [{"name": "Ops Monitor", "url": "self"}]}
    ]
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(obj, allowed):
    require(isinstance(obj, dict), "配置项必须是对象")
    require(set(obj) <= set(allowed.split()), "有不支持的字段，请核对配置示例")


def string(val):
    require(isinstance(val, str) and 0 < len(val.strip()) <= 512, "缺少名称或地址")
    return val.strip()


def number(n, low, high):
    require(type(n) is int and low <= n <= high, f"需要 {low} 到 {high} 之间的整数")
    return n


def web_url(value):
    url = string(value)
    p = urlsplit(url)
    require(p.scheme in ("http", "https") and p.hostname and p.username is None
            and not p.fragment and not p.query and p.port != 0
            and url.isascii() and not re.search(r'[\s\\?#\x00-\x1f]', url),
            "请使用不含账号、查询参数和片段的 HTTP(S) 地址")
    return url


def validate(doc):
    fields(doc, "devices interval timeout failures cert_days")
    cfg = {k: number(doc.get(k, DEFAULT[k]), *limits)
           for k, limits in {"interval": (5, 3600), "timeout": (1, 30),
                             "failures": (1, 10), "cert_days": (0, 365)}.items()}
    devices = doc.get("devices")
    require(isinstance(devices, list) and 1 <= len(devices) <= 100, "需要 1–100 台设备")
    checks, names, local = [], set(), False
    for d in devices:
        fields(d, "name group local services")
        name = string(d.get("name"))
        group = string(d.get("group", "我的设备"))
        require(name not in names, "设备名不能重复")
        names.add(name)
        here = d.get("local", False)
        require(type(here) is bool and not (here and local), "最多指定一台本机")
        local |= here
        items = d.get("services")
        require(isinstance(items, list) and items, "每台设备至少需要一项检测")
        labels = set()
        for s in items:
            fields(s, "name url host port tls statuses link directory pattern max_hours")
            label = string(s.get("name"))
            require(label not in labels, "同一设备下的服务名不能重复")
            labels.add(label)
            c = dict(device=name, group=group, local=here, name=label, link="")
            if "url" in s:
                fields(s, "name url statuses link")
                url = s["url"]
                require(url != "self" or here, "self 仅用于本机")
                if url != "self":
                    c["link"] = web_url(url)
                statuses = s.get("statuses", [])
                require(isinstance(statuses, list), "statuses 需要是数组")
                c.update(kind="HTTP" if url == "self" else urlsplit(url).scheme.upper(),
                         target=url, statuses=[number(v, 100, 599) for v in statuses])
            elif "directory" in s:
                fields(s, "name directory pattern max_hours link")
                path = string(s["directory"])
                pattern = string(s.get("pattern", "*"))
                require(Path(path).is_absolute() and "/" not in pattern and "\\" not in pattern,
                        "备份目录使用绝对路径，pattern 只匹配文件名")
                c.update(kind="备份", directory=path, pattern=pattern, target=pattern,
                         max_hours=number(s.get("max_hours", 36), 1, 87600))
            else:
                fields(s, "name host port tls link")
                host = string(s.get("host"))
                require(re.fullmatch(r"[a-zA-Z0-9_.:-]+", host), "请检查主机名或 IP")
                port = number(s.get("port"), 1, 65535)
                tls = s.get("tls", False)
                require(type(tls) is bool, "tls 需要是布尔值")
                addr = f"[{host}]" if ":" in host else host
                c.update(kind="TLS" if tls else "TCP", host=host, port=port, target=f"{addr}:{port}")
            if "link" in s:
                c["link"] = web_url(s["link"]) if s["link"] else ""
            identity = json.dumps([name, label, c["kind"], c.get("directory"), c["target"]],
                                 ensure_ascii=False)
            c["id"] = hashlib.sha256(identity.encode()).hexdigest()[:32]
            checks.append(c)
    require(len(checks) <= 200, "最多配置 200 项检测")
    return dict(cfg, checks=checks)
