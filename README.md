# Ops Monitor

给个人服务器和家庭实验室用的中文监看面板。打开总览就能看到哪台设备上的哪项服务异常，切到「服务与证书」查看延迟、最近 24 小时通过率和证书到期日。桌面端用侧栏，手机端用底部导航，支持深浅色和四种状态指示色。

只依赖 Python 标准库和 SQLite，无需 Node.js、外部字体或云账号。初次启动只检测本机。其他设备按你填写的服务地址主动探测，无需在远端安装软件。

## 快速开始

在 Linux 上使用 Python 3.11 或以上版本，进入解压后的项目目录运行

```sh
python3 server.py
```

访问 [本机面板](http://127.0.0.1:8890/)。默认仅在本机监听，首次运行自动创建 `data/config.json` 和 `data/monitor.sqlite3`。端口已被占用时可用 `python3 server.py --port 8891`。按 Ctrl+C 停止。

### 添加服务

复制 [配置示例](examples/config.json) 中的结构，编辑 `data/config.json`。下面是同一面板管理本机和另一台设备的例子，将 `example.org` 下的示例域名替换成你有权检测的地址后再启动。

```json
{
  "interval": 30,
  "timeout": 5,
  "failures": 2,
  "cert_days": 14,
  "devices": [
    {
      "name": "本机",
      "group": "机房",
      "local": true,
      "services": [
        {"name": "面板心跳", "url": "self"}
      ]
    },
    {
      "name": "文件服务器",
      "group": "机房",
      "services": [
        {"name": "管理页", "url": "https://files.example.org/", "statuses": [200, 302]},
        {"name": "文件共享", "host": "files.example.org", "port": 445},
        {"name": "邮件证书", "host": "mail.example.org", "port": 993, "tls": true}
      ]
    }
  ]
}
```

保存后执行 `python3 server.py --check`，校验通过后重启进程。指定其他位置可使用 `--config /path/to/config.json` 或 `--data /path/to/data`。配置文件只在启动时读取。

| 字段 | 用法 |
| --- | --- |
| `interval` / `timeout` | 采集轮次间隔和套接字超时，单位秒。默认 30 和 5。慢速 DNS 和排队会延长整轮时间。 |
| `failures` | 默认连续 2 次异常或临期生成一条告警。总览直接展示最近一次结果。 |
| `cert_days` | 默认提前 14 天提醒。HTTPS 和直接 TLS 探测都校验证书链及主机名。 |
| `name` / `group` | 设备名全局唯一，同一设备的检测名唯一。按配置顺序分组，最多 100 台设备、200 项检测。 |
| `local` | 至多一台设备设为 true，显示面板所在环境的资源。`self` 自动使用本机面板端口。 |
| `url` | HTTP(S) GET，默认 200–399 通过，不跟随跳转。`statuses` 可指定允许的状态码列表。 |
| `host` / `port` | TCP 建连，设置 `tls: true` 时额外完成 TLS 握手。只检查连通性，不进行应用登录。 |
| `link` | 覆盖快捷入口地址。网页检测默认使用探测地址，填空字符串可隐藏入口。 |
| `directory` / `pattern` / `max_hours` | 备份目录的绝对路径、文件名模式、最长允许间隔。默认匹配全部文件，超过 36 小时提醒。 |

要跟踪本地或挂载目录中的备份，可在 `services` 列表里加入

```json
{"name":"应用备份","directory":"/srv/backups","pattern":"*.tar.gz","max_hours":36}
```

按文件修改时间识别最新一份，历史份数等于总数减一。每个文件算一份，跳过软链接及子目录。请只匹配已完成的备份文件。此检查不验证归档内容或恢复能力。

## 状态和历史

- 总览显示 Linux 的 CPU、内存、根分区和非回环接口合计速率。前两次采样间隔很短时，速率和 CPU 可能波动。虚拟接口可能重复统计流量，不用于公网计费。远程设备只显示所配置的服务检查结果。
- 24 小时通过率按实际采样次数计算，停机空档不补样，证书临期但握手成功依然计为通过。点击刷新只重新读取快照。采集长时间没有更新时显示过期提示。
- 告警写入 SQLite，持续异常和进程重启不会重复创建同一条告警。标为已读不清除故障。恢复后自动结束并已读，已结束记录保存 30 天。修改设备名、服务名或检测目标会开始新的记录。
- 网页每 5 秒读取一次状态。`/api/health` 返回进程版本和存活状态，具体检测结果见 `/api/status`。时间按浏览器所在时区显示。
- 通用版包含站内告警。个人账号用量、SSH 采集、连接审计、特定虚拟化平台脚本、软件升级检测和外部推送未包含在此版本中。

## 访问和数据

建议用普通用户运行。远程访问可通过 SSH 本地端口转发，或在同机配置 HTTPS 反向代理并设置 `OPS_PASSWORD`。启用密码后用户名为 `admin`。使用 Bash 可以临时读入密码

```bash
read -rsp 'Ops Monitor password: ' OPS_PASSWORD
export OPS_PASSWORD
python3 server.py
```

`--bind 0.0.0.0` 要求至少 12 位密码。应用自身采用 HTTP Basic 认证，不提供 HTTPS，请限制来源并在可信环境中转发，避免直接开放公网端口。健康检查接口无需登录。不要把密码、签名链接、令牌等放进检测地址，目标地址会展示给面板访问者。请勿提交 `data/`、环境变量文件、数据库或实际设备清单。

## 可选 Docker Compose

需要 Docker 和 Compose。初次使用时，在项目目录下执行

```bash
mkdir -p data
test -f data/config.json || cp examples/config.json data/config.json
read -rsp 'Ops Monitor password (12+ characters): ' OPS_PASSWORD
export OPS_PASSWORD
docker compose up -d --build
```

浏览器在本机打开相同地址，用 `admin` 和刚才的密码登录。配置文件需允许容器 UID 10001 读取。修改配置后用 `docker compose up -d --force-recreate`。数据保存在命名卷 `ops_data`，停止用 `docker compose down`。容器里的回环地址指向容器自身，资源统计反映容器可见的系统，监看宿主机资源建议直接运行 Python。备份目录需另行只读挂载。

## 更新和验证

停止服务，先备份配置和数据库，再替换代码并沿用原数据目录。回退时恢复原代码和匹配的数据副本。请勿让两个实例同时使用同一数据库。

```sh
python3 -m unittest discover -s tests -v
python3 server.py --config examples/config.json --check
```
