"use strict";
const $ = id => document.getElementById(id);
const root = document.documentElement;
const tabs = [...document.querySelectorAll(".tab")];
const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
const count = rows => rows.filter(s => s.state === "ok").length;
const status = rows => rows.some(s => s.state === "down") ? "down" :
  rows.some(s => s.state === "warn") ? "warn" : "ok";
const labels = {ok:"正常", warn:"临期", down:"异常"};
const dot = state => `<i class="dot ${state}" aria-hidden="true"></i>`;
const time = ts => {
  const d = new Date(ts * 1000);
  const [m, day, h, min] = [d.getMonth()+1,d.getDate(),d.getHours(),d.getMinutes()]
    .map(n => String(n).padStart(2, "0"));
  return `${m}-${day} ${h}:${min}`;
};
const bytes = size => {
  const n = Math.max(0, Math.min(4, Math.floor(Math.log2(size || 1) / 10)));
  return `${(size / (1024 ** n)).toFixed(n > 1 ? 1 : 0)} ${["B","KB","MB","GB","TB"][n]}`;
};
function groups(rows, key, render) {
  const map = new Map();
  for (const row of rows) {
    if (!map.has(row[key])) map.set(row[key], []);
    map.get(row[key]).push(row);
  }
  return [...map].map(([name, items]) => render(esc(name), items)).join("");
}
const empty = msg => `<p class="empty">${msg}</p>`;
let data, page, busy = false, offline = false;
function meter(title, value) {
  const pair = Array.isArray(value);
  const pct = pair ? value[0] * 100 / value[1] : value;
  const valid = Number.isFinite(pct);
  const n = valid ? Math.max(0, Math.min(100, Math.round(pct))) : 0;
  return `<div><small>${title}</small><div class="meter">
    <div class="track"><i class="${n >= 90 ? "down" : n >= 80 ? "warn" : ""}" style="width:${n}%"></i></div>
    ${valid ? n+"%" : "—"}</div>${pair ? `<span class="sub">${value.map(bytes).join(" / ")}</span>` : ""}</div>`;
}
function backupInfo(r) {
  if (!r.latest) return esc(r.detail);
  return `最新 1 份 · ${time(r.latest)}　历史 ${r.count-1} 份　共 ${r.count} 份`;
}
function overview() {
  const {resources:r, rows, alerts} = data;
  const hosts = new Set(rows.map(s => s.device)).size;
  const current = alerts.filter(a => !a.recovered);
  const local = rows.find(s => s.local);
  const backups = rows.filter(s => s.kind === "备份");
  const stats = [["设备",hosts],["正常检测",count(rows)+"/"+rows.length],
    ["证书临期",rows.filter(s => s.state === "warn").length],["当前告警", current.length]];
  const numbers = stats.map(([k,v]) => `<div><small>${k}</small><b>${v}</b></div>`).join("");
  return `<section><div class="summary">${numbers}</div>
    ${local ? `<div class="line"><h2>${esc(local.device)} · 系统资源</h2><small>${time(data.ts)} 采集</small></div>
    <div class="grid res">${meter("CPU",r.cpu)}${meter("内存", r.ram)}${meter("根分区", r.disk)}
    <div><small>实时网速</small>${r.net ? `↓ ${bytes(r.net[0])}/s　↑ ${bytes(r.net[1])}/s` : "—"}</div></div>` : ""}</section>
    ${current.length ? `<section><div class="line"><h2>当前告警</h2></div>${events(current)}</section>` : ""}
    <section><div class="line"><h2>主机与服务</h2><button class="action" data-go="services">全部检测 →</button></div>
    ${groups(rows,"group",(group,list) => `<h3 class="group">${group}</h3>` +
      groups(list,"device",(name,items) => `<div class="grid host">
        <strong>${dot(status(items))}${name}</strong><span class="names">${items.map(s =>
          s.state === "ok" ? esc(s.name) : `<span class="${s.state}">${esc(s.name)}（${esc(s.detail)}）</span>`
        ).join(" · ")}</span><span class="${status(items)}">${count(items)}/${items.length} 正常</span></div>`))}
    </section>
    ${backups.length ? `<section><div class="line"><h2>最新备份与归档</h2></div>
    ${backups.map(s=>`<div class="line info"><strong>${dot(s.state)}${esc(s.name)}</strong>
      <span>${backupInfo(s)}</span></div>`).join("")}</section>` : ""}`;
}
function service(r) {
  const backup = r.kind === "备份";
  const date = r.expiry ? `<small>证书至 ${new Date(r.expiry*1000).toLocaleDateString()}</small>` : "";
  const name = r.link ? `<a href="${esc(r.link)}" target="_blank" rel="noopener noreferrer">${esc(r.name)} ↗</a>` : esc(r.name);
  return `<div class="grid service">
    <strong>${dot(r.state)}${name}</strong>
    <span class="target mono">${r.kind} · ${esc(r.target)}</span>
    <span class="state ${r.state}">${labels[r.state]}</span>
    <span>${backup ? "—" : r.ms+" ms"}</span>
    <span class="availability" title="${r.samples} 次采样">24h ${r.uptime}%</span>
    <div class="details stack">${esc(r.detail)}${date}${backup && r.latest ? `<small>${backupInfo(r)}</small>` : ""}</div>
  </div>`;
}
function services() {
  const query = $("query").value.trim().toLowerCase();
  const kind = $("kind").value;
  const rows = data.rows.filter(r => (!kind || r.kind === kind) &&
    (!$("abnormal").checked || r.state !== "ok") &&
    [r.device,r.name,r.target,r.group].some(s => s.toLowerCase().includes(query)));
  return groups(rows, "group", (group, list) => `<h2 class="group">${group} · ${list.length} 项</h2>` +
    groups(list,"device",(name, items) => `<div class="box">
      <h3 class="line">${name}<small>${count(items)}/${items.length} 正常</small></h3>
      <div class="grid service head"><span>名称</span><span>类型与目标</span><span>状态</span>
        <span>延迟</span><span>检测通过率</span><span>详情</span></div>
      ${items.map(service).join("")}</div>`)) || empty("没有符合条件的检测项");
}
function events(items) {
  return items.map(a => `<div class="line event">
    <div class="stack"><strong>${dot(a.recovered?"ok":"down")}${esc(a.device)} · ${esc(a.name)}</strong>
      <span>${esc(a.detail)}</span><small>${time(a.started)} 触发 · ${a.recovered ? time(a.recovered)+" 已结束" : "仍在持续"}</small>
    </div>${a.seen ? "<small>已读</small>" : `<button class="action" data-read="${a.n}">标为已读</button>`}</div>`).join("");
}
function alerts() {
  return `<section><div class="line"><h2>告警记录</h2><small>恢复后自动已读 · 最近 30 天内最多 300 条</small></div>
    ${events(data.alerts) || empty("暂无告警记录")}</section>`;
}
function links() {
  return groups(data.rows.filter(s => s.link),"group",(name,list) => `<section>
    <div class="line"><h2>${name}</h2></div><div class="bookmarks">
    ${list.map(s=>`<a class="bookmark stack" target="_blank" rel="noopener noreferrer" href="${esc(s.link)}">
      <strong>${dot(s.state)}${esc(s.name)} ↗</strong><small>${esc(s.device)} · ${esc(s.link)}</small></a>`).join("")}
    </div></section>`) || empty("在配置中添加 HTTP(S) 服务，或为检测项设置 link 即可生成快捷入口。");
}
function settings() {
  const c = data.settings;
  return `<section><div class="line"><h2>Ops Monitor</h2><small>当前版本 ${data.version}</small></div>
    <label class="line info">外观<select id="mode"><option value="auto">跟随系统</option>
      <option value="light">浅色</option><option value="dark">深色</option></select></label>
    <label class="line info">正常指示色<select id="hue"><option value="olive">深橄榄</option>
      <option value="forest">森林绿</option><option value="stone">暖灰</option><option value="original">薄荷绿</option></select></label>
    </section><section><div class="line"><h2>检测设置</h2></div>
    <div class="line info">检测间隔<span>${c.interval} 秒</span></div>
    <div class="line info">连接超时<span>${c.timeout} 秒</span></div>
    <div class="line info">触发告警<span>连续 ${c.failures} 次异常</span></div>
    <div class="line info">证书临期<span>提前 ${c.cert_days} 天</span></div>
    <p>在服务器上编辑配置文件（默认 data/config.json），校验通过后重启生效。设备和服务的写入仅限服务器端。</p></section>`;
}
function render() {
  if (!data) return;
  const stale = offline || data.stale;
  const state = stale ? "down" : data.ts ? status(data.rows) : "warn";
  $("notice").textContent = offline ? "无法刷新，请检查连接或重新登录。" :
    stale ? "采集已超时，以下为最后一次数据。" : "";
  $("global-dot").className = "logo-dot " + (state === "down" ? "crit" : state);
  $("status").className = state;
  $("status").textContent = stale ? "数据过期" : !data.ts ? "采集中" :
    ({ok:"运行正常",warn:"证书临期",down:"存在异常"})[state];
  $("update").textContent = data.ts ? time(data.ts)+" 更新" : "";
  const kinds = [...new Set(data.rows.map(s=>s.kind))].sort();
  if ($("kind").dataset.keys !== kinds.join()) {
    const prev = $("kind").value;
    $("kind").dataset.keys = kinds.join();
    $("kind").replaceChildren(new Option("全部类型",""), ...kinds.map(k=>new Option(k,k)));
    $("kind").value = kinds.includes(prev) ? prev : "";
  }
  tabs[1].querySelector("small").textContent = data.ts ? `${count(data.rows)}/${data.rows.length}` : "";
  tabs[2].querySelector("small").textContent = data.alerts.filter(a=>!a.recovered).length || "";
  if (page === "settings" && $("mode")) return;
  $("content").innerHTML = !data.ts && page !== "settings" ? empty("等待首轮检测…") :
    ({overview, services, alerts, links, settings})[page]();
  if (page === "settings") {
    $("mode").value = root.dataset.theme;
    $("hue").value = root.dataset.hue;
    $("mode").onchange = e => prefer("theme", e.target.value);
    $("hue").onchange = e => prefer("hue", e.target.value);
  }
}
function navigate() {
  const active = tabs.find(t=>t.dataset.page === location.hash.slice(1)) || tabs[0];
  page = active.dataset.page;
  for (const t of tabs) {
    t.classList.toggle("active",t===active);
    if (t===active) t.setAttribute("aria-current","page");
    else t.removeAttribute("aria-current");
  }
  document.querySelector("h1").textContent = active.dataset.title;
  $("filters").hidden = page !== "services";
  window.scrollTo(0,0);
  render();
}
function prefer(name,value) {
  root.dataset[name] = value;
  try { localStorage.setItem("ops-"+name,value); } catch {}
  if (name === "theme" && $("mode")) $("mode").value = value;
}
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    const response = await fetch("/api/status", {signal:AbortSignal.timeout(8000)});
    if (!response.ok) throw Error();
    data = await response.json();
    offline = false;
  } catch {
    offline = true;
    $("notice").textContent = "无法刷新，请检查连接或重新登录。";
  } finally {
    busy = false;
  }
  render();
}
for (const [key,initial] of Object.entries({theme:"auto",hue:"olive",fold:"0"})) {
  let value;
  try { value=localStorage.getItem("ops-"+key); } catch {}
  prefer(key,value || initial);
}
$("theme").onclick = () => prefer("theme",getComputedStyle(root).colorScheme==="dark"?"light":"dark");
$("fold").onclick = () => prefer("fold",root.dataset.fold==="1"?"0":"1");
$("refresh").onclick = refresh;
$("filters").oninput = render;
document.addEventListener("click", async e => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.go || btn.dataset.page) location.hash = btn.dataset.go || btn.dataset.page;
  if (btn.dataset.read) {
    try {
      const res = await fetch(`/api/alerts/${btn.dataset.read}/read`, {method:"POST",headers:{"X-Ops-Action":"ack"}});
      if (!res.ok) throw Error();
      await refresh();
    } catch { $("notice").textContent = "标为已读失败，请重试。"; }
  }
});
window.addEventListener("hashchange", navigate);
navigate();
refresh();
setInterval(refresh, 5000);
