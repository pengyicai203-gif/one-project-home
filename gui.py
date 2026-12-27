#!/usr/bin/env python3
"""AI Workspace Manager 图形界面(本地 Web)。

标准库 http.server,零第三方依赖,只绑 127.0.0.1。
功能限免费基础版:总览/项目/搜索/待归类点选归属/最近变化/
重复与安装包报告/代填请求待确认(用户点击批准或拒绝)/健康检查。
敏感工作区只显示计数,不显示名称/路径;不显示任何密码或字段值。
不含云同步/团队/高级可视化等高级功能,界面不预埋付费入口。

安全:随机令牌(启动 URL 带 ?token=,接口须带 X-AWM-Token 头),
防本机其他网页跨站调用批准/归属接口;Host 只接受本机地址。
"""
from __future__ import annotations
import argparse
import json
import secrets
import signal
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import awm  # noqa: E402
import awm_ext  # noqa: E402  # 扩展功能:导入确认/审计一屏/纠正学习

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>One Project Home · 本地文件管家</title>
<style>
/* 设计语言:档案馆夜班 × 精密仪器。暖石墨黑多级表面 + 发丝边框承载层次,
   单一档案琥珀作信号色;等宽字体只给路径/数字/状态。无渐变、无玻璃拟态、
   无发光描边——科幻感来自定位角标、坐标刻度与克制的动效。 */
:root{
 --bg:#080908;--panel:#0e0f0e;--panel2:#131413;--inset:#0a0b0a;
 --line:rgba(237,237,235,.08);--line2:rgba(237,237,235,.16);
 --text:#ededeb;--muted:#a6a8a3;--dim:#868982;
 --signal:#d9a441;--signal-dim:rgba(217,164,65,.14);
 --ok:#93c572;--warn:#d9a441;--err:#e0655a;
 --sans:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;
 --mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;
 --ease:cubic-bezier(.2,.8,.2,1);
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{font-family:var(--sans);margin:0;background:var(--bg);color:var(--text);
 font-size:14px;line-height:1.55;-webkit-font-smoothing:antialiased;
 font-variant-numeric:tabular-nums}
::selection{background:var(--signal-dim);color:var(--text)}
a{color:inherit;text-decoration:none}
:focus-visible{outline:2px solid var(--signal);outline-offset:2px;border-radius:4px}

/* 左栏:仪器面板的索引列 */
aside{position:fixed;inset:0 auto 0 0;width:228px;padding:22px 14px 16px;
 border-right:1px solid var(--line);display:flex;flex-direction:column;gap:26px;
 background:linear-gradient(180deg,#0b0c0b,#080908 40%)}
.brand{display:flex;gap:11px;align-items:center;padding:0 8px}
.brand svg{flex:none}
.brand b{font-size:14px;white-space:nowrap;font-weight:600;letter-spacing:-.01em;display:block;line-height:1.25}
.brand span{font-size:11.5px;color:var(--dim)}
nav{display:flex;flex-direction:column;gap:1px}
nav a{display:flex;align-items:center;gap:10px;padding:7px 9px;border-radius:6px;
 color:var(--muted);font-size:13.5px;position:relative;
 transition:background .15s var(--ease),color .15s var(--ease),transform .15s var(--ease)}
nav a svg{flex:none;opacity:.75}
nav a:hover{background:rgba(237,237,235,.05);color:var(--text);transform:translateX(2px)}
nav a.on{background:rgba(237,237,235,.07);color:var(--text)}
nav a.on::before{content:"";position:absolute;left:-14px;top:8px;bottom:8px;width:2px;background:var(--signal)}
.side-foot{margin-top:auto;padding:12px 8px 0;border-top:1px solid var(--line);
 font-family:var(--mono);font-size:11px;color:var(--dim);line-height:1.9}
.dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ok);
 margin-right:7px;vertical-align:1px;animation:pulse 2.6s var(--ease) infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}

/* 主区 */
main{margin-left:228px;padding:0 34px 64px;max-width:1180px}
.topbar{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:16px;
 padding:15px 0 13px;background:rgba(8,9,8,.88);backdrop-filter:blur(10px);
 border-bottom:1px solid var(--line);margin-bottom:26px;overflow:hidden}
.topbar h1{font-size:15px;font-weight:600;letter-spacing:-.01em;margin:0;white-space:nowrap}
.topbar .sub{color:var(--dim);font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.topbar .clock{margin-left:auto;font-family:var(--mono);font-size:12px;color:var(--muted);white-space:nowrap}
.scan{position:absolute;left:0;bottom:-1px;height:1px;width:120px;
 background:linear-gradient(90deg,transparent,var(--signal),transparent);
 opacity:.55;animation:scan 7s linear infinite}
@keyframes scan{from{transform:translateX(-140px)}to{transform:translateX(1100px)}}

section{background:var(--panel);border:1px solid var(--line);border-radius:10px;
 padding:20px 22px;margin-bottom:14px;scroll-margin-top:76px;position:relative;
 box-shadow:inset 0 1px 0 rgba(237,237,235,.03);
 animation:rise .55s var(--ease) both}
section:nth-of-type(2){animation-delay:.05s}section:nth-of-type(3){animation-delay:.1s}
section:nth-of-type(4){animation-delay:.15s}section:nth-of-type(5){animation-delay:.2s}
section:nth-of-type(n+6){animation-delay:.25s}
@keyframes rise{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}
/* 定位角标:只给总览,全页一个强瞬间 */
section.hero::before,section.hero::after{content:"";position:absolute;width:14px;height:14px;
 border-color:var(--signal);border-style:solid;opacity:.8}
section.hero::before{top:-1px;left:-1px;border-width:1px 0 0 1px;border-top-left-radius:10px}
section.hero::after{bottom:-1px;right:-1px;border-width:0 1px 1px 0;border-bottom-right-radius:10px}
h2{font-size:13.5px;font-weight:600;letter-spacing:.01em;margin:0 0 14px;
 display:flex;align-items:center;gap:9px}
h2::before{content:"";width:5px;height:5px;background:var(--signal);flex:none}
h2 .en{font-family:var(--mono);font-size:10.5px;font-weight:400;color:var(--dim);letter-spacing:.08em}

/* 指标条:发丝线分隔,不用等大卡片 */
.cards{display:grid;grid-template-columns:repeat(3,1fr);
 border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--inset)}
.card{padding:16px 18px 14px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);transition:background .15s var(--ease)}
.card:nth-child(3n){border-right:0}.card:nth-last-child(-n+3){border-bottom:0}
.card:hover{background:var(--panel2)}
.card b{font-size:27px;font-weight:500;letter-spacing:-.03em;display:block;line-height:1.15}
.card span{color:var(--dim);font-size:12px}
#ws{font-family:var(--mono);font-size:11.5px;color:var(--dim);margin:12px 0 0;word-break:break-all}

table{width:100%;border-collapse:collapse;font-size:13.5px}
th{text-align:left;font-size:11px;font-weight:500;color:var(--dim);letter-spacing:.06em;
 padding:6px 10px 8px 0;border-bottom:1px solid var(--line2);white-space:nowrap}
td{padding:8px 10px 8px 0;border-bottom:1px solid var(--line);vertical-align:top;color:var(--muted)}
td:first-child{color:var(--text)}
tbody tr,table tr{transition:background .12s var(--ease)}
table tr:hover td{background:rgba(237,237,235,.025)}
td .muted{font-family:var(--mono);font-size:11.5px}

input,select,button{font-family:var(--sans);font-size:13.5px;border-radius:6px}
input,select{background:var(--inset);color:var(--text);border:1px solid var(--line2);
 padding:7px 11px;transition:border-color .15s var(--ease),box-shadow .15s var(--ease)}
input::placeholder{color:var(--dim)}
input:focus,select:focus{outline:none;border-color:var(--signal);box-shadow:0 0 0 3px var(--signal-dim)}
input[type=checkbox]{accent-color:var(--signal);width:15px;height:15px;padding:0}
button{background:var(--text);color:#0a0b0a;border:1px solid var(--text);font-weight:550;
 padding:7px 14px;cursor:pointer;transition:opacity .15s var(--ease),transform .1s var(--ease),background .15s var(--ease)}
button:hover{opacity:.86}button:active{transform:scale(.98)}
button.plain{background:transparent;color:var(--text);border-color:var(--line2)}
button.plain:hover{background:rgba(237,237,235,.06);opacity:1}
button.danger{background:transparent;color:var(--err);border-color:rgba(224,101,90,.45)}
button.danger:hover{background:rgba(224,101,90,.1);opacity:1}
td button{padding:4px 11px;font-size:12.5px;margin-right:6px}
.muted{color:var(--dim);font-size:12.5px}
.ok{color:var(--ok)}.warn{color:var(--warn)}.err{color:var(--err)}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
p{margin:0 0 10px;color:var(--muted)}p:last-child{margin-bottom:0}
::-webkit-scrollbar{width:10px;height:10px}
::-webkit-scrollbar-thumb{background:#262725;border-radius:5px;border:2px solid var(--bg)}

@media(max-width:880px){
 .cards{grid-template-columns:repeat(2,1fr)}
 .card:nth-child(3n){border-right:1px solid var(--line)}
 .card:nth-child(2n){border-right:0}
 aside{position:static;width:auto;border-right:0;border-bottom:1px solid var(--line);padding:16px}
 nav{flex-direction:row;overflow-x:auto;padding-bottom:2px}
 nav a{white-space:nowrap}nav a.on::before{display:none}
 .side-foot{display:none}
 main{margin-left:0;padding:0 16px 48px}
 .topbar .sub{display:none}
}
@media(prefers-reduced-motion:reduce){
 *,*::before,*::after{animation:none!important;transition:none!important}
 html{scroll-behavior:auto}
}
</style></head><body>
<aside>
<div class="brand">
<svg width="30" height="30" viewBox="0 0 30 30" fill="none" aria-hidden="true">
<rect x="1" y="1" width="28" height="28" rx="6" stroke="#d9a441" stroke-width="1.2"/>
<path d="M7 15.5 15 8l8 7.5" stroke="#ededeb" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M10.5 14v7h9v-7" stroke="#ededeb" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
<circle cx="15" cy="17.5" r="1.4" fill="#d9a441"/></svg>
<div><b>One Project Home</b><span>本地文件管家</span></div></div>
<nav id="nav">
<a href="#s-overview"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>总览</a>
<a href="#s-projects"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>项目</a>
<a href="#s-search"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/></svg>文件搜索</a>
<a href="#s-pending"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 13h4l2 3h4l2-3h4"/><path d="M5 5h14l1.5 8v5a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18v-5z"/></svg>待归类</a>
<a href="#s-recent"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>最近变化</a>
<a href="#s-reports"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M8 3h8l4 4v14H8z"/><path d="M16 3v4h4M4 7v14h4"/></svg>重复与安装包</a>
<a href="#s-requests"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18M7 15h4"/></svg>代填确认</a>
<a href="#s-import"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 3v11m0 0 4-4m-4 4-4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg>首次导入</a>
<a href="#s-audit"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M5 4h14v16H5z"/><path d="M9 9h6M9 13h6M9 17h4"/></svg>审计</a>
<a href="#s-grants"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="8" cy="15" r="4.5"/><path d="m11.2 11.8 8.3-8.3M17 6l3 3M14.5 8.5l2.5 2.5"/></svg>授权确认</a>
<a href="#s-doctor"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 12h4l2.5-6 4 12L16 12h5"/></svg>健康检查</a>
</nav>
<div class="side-foot"><span class="dot"></span>127.0.0.1 · 本机运行<br>敏感区只显示计数</div>
</aside>
<main>
<div class="topbar"><h1>工作区</h1>
<span class="sub">一个项目一个家 · 文件自动归位 · 索引先行</span>
<span class="clock" id="clock"></span><span class="scan"></span></div>
<section class="hero" id="s-overview"><h2>总览<span class="en">OVERVIEW</span></h2><div class="cards" id="cards">加载中…</div>
<p class="muted" id="ws"></p></section>
<section id="s-projects"><h2>项目<span class="en">PROJECTS</span></h2><div id="projects">加载中…</div></section>
<section id="s-search"><h2>文件搜索<span class="en">SEARCH</span></h2>
<div class="row"><input id="q" placeholder="文件名关键词" size="28">
<select id="qproject"><option value="">全部项目</option></select>
<button onclick="search()">搜索</button></div>
<div id="results" style="margin-top:12px"></div></section>
<section id="s-pending"><h2>待归类(点选归属)<span class="en">INBOX</span></h2><div id="pending">加载中…</div></section>
<section id="s-recent"><h2>最近变化<span class="en">RECENT</span></h2><div id="recent">加载中…</div></section>
<section id="s-reports"><h2>重复文件与软件安装包<span class="en">REPORTS</span></h2><div id="reports">加载中…</div></section>
<section id="s-requests"><h2>代填请求待确认<span class="en">FILL REQUESTS</span></h2>
<p class="muted">AI 发起的浏览器代填请求只显示站点、字段名、用途和工具,不显示任何字段值。批准或拒绝只能由你本人点击。</p>
<div id="requests">加载中…</div></section>
<section id="s-import"><h2>首次导入确认<span class="en">IMPORT</span></h2>
<p class="muted">填旧文件目录先扫描出方案:可排除、改名、并入已有项目,确认后才导入(默认复制,可 undo;敏感文件只计数进内区)。</p>
<div class="row"><input id="import-src" placeholder="旧文件目录,如 /Users/你/Documents/旧项目" size="42">
<button onclick="importScan()">扫描出方案</button></div>
<div id="import-plan" style="margin-top:12px"></div></section>
<section id="s-audit"><h2>审计一屏<span class="en">AUDIT</span></h2>
<div class="row"><button class="plain" onclick="loadAudit()">刷新审计</button>
<input id="audit-q" placeholder="过滤:动作/工具/文件" size="24" oninput="renderAudit()"></div>
<div id="audit" style="margin-top:12px">加载中…</div></section>
<section id="s-grants"><h2>授权待确认(本地确认)<span class="en">GRANTS</span></h2>
<p class="muted">AI 发起的授权请求只显示类型、工具、用途、字段名与分级,不显示任何字段值。批准后 AI 一次性拿到授权码,不用经聊天传码。核对无误再批准。</p>
<div id="grantRequests">加载中…</div>
<h2 style="margin-top:22px">普通字段常用授权</h2>
<p class="muted">你预设的常用授权(常用普通最长90天、敏感普通最长7天、密码类永不)。可随时撤销。</p>
<div id="standing">加载中…</div></section>
<section id="s-doctor"><h2>健康检查<span class="en">DOCTOR</span></h2>
<button onclick="doctor()">运行健康检查</button>
<div id="doctor" style="margin-top:12px"></div></section>
<section id="s-feedback"><h2>反馈与报错<span class="en">FEEDBACK</span></h2><p class="muted">遇到报错、归档不对或有功能建议，请到 GitHub Issues 反馈，附系统版本、命令与报错信息，不要贴密码密钥或敏感文件名。</p><p><a href="https://github.com/pengyicai203-gif/one-project-home/issues/new/choose" target="_blank" rel="noopener">提交反馈 / 报错</a></p></section>
</main>
<script>
const token=new URLSearchParams(location.search).get('token')||'';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const size=n=>n>=1073741824?(n/1073741824).toFixed(1)+' GB':n>=1048576?(n/1048576).toFixed(1)+' MB':n>=1024?(n/1024).toFixed(1)+' KB':n+' B';
async function api(path,opts={}){
  const r=await fetch(path,{...opts,headers:{'X-AWM-Token':token,'Content-Type':'application/json',...(opts.headers||{})}});
  const d=await r.json().catch(()=>({}));
  if(!r.ok) throw new Error(d.error||('请求失败 '+r.status));
  return d;
}
let projectNames=[];
async function load(){
  const s=await api('/api/status');
  document.getElementById('ws').textContent='工作区:'+s.workspace;
  const sw=s.sensitive_workspace;
  document.getElementById('cards').innerHTML=[
    [s.project_count,'个项目'],[s.file_count,'个文件'],[s.pending_count,'个待归类'],
    [s.installers.count,'个安装包 · '+size(s.installers.total_bytes)],
    [s.duplicates.count,'个重复 · 可省 '+size(s.duplicates.save_bytes)],
    [sw.inner_count+sw.outer_count,'个敏感文件(内区'+sw.inner_count+'/外区'+sw.outer_count+',不显示名称)']
  ].map(([n,t])=>`<div class="card"><b>${esc(n)}</b><span>${esc(t)}</span></div>`).join('');
  const p=await api('/api/projects');
  projectNames=p.projects.map(x=>x.name);
  document.getElementById('qproject').innerHTML='<option value="">全部项目</option>'+
    projectNames.map(n=>`<option>${esc(n)}</option>`).join('');
  document.getElementById('projects').innerHTML=p.projects.length?
    '<table><tr><th>项目</th><th>文件数</th><th>别名</th><th>关键词</th></tr>'+
    p.projects.map(x=>`<tr><td>${esc(x.name)}</td><td>${x.file_count}</td><td>${esc(x.aliases.join('、'))}</td><td>${esc(x.keywords.join('、'))}</td></tr>`).join('')+'</table>'
    :'<p class="muted">还没有项目,先用命令行 add-project 建项目。</p>';
  document.getElementById('recent').innerHTML=s.recent_changes.length?
    '<table><tr><th>时间</th><th>项目</th><th>路径</th><th>状态</th></tr>'+
    s.recent_changes.map(r=>`<tr><td>${esc(r.updated)}</td><td>${esc(r.project)}</td><td>${esc(r.path)}</td><td>${esc(r.status)}</td></tr>`).join('')+'</table>'
    :'<p class="muted">暂无变化。</p>';
  await loadPending(); await loadReports(); await loadRequests();
  await loadGrantRequests(); await loadStanding(); await loadAudit();
}
async function loadPending(){
  const d=await api('/api/pending');
  const el=document.getElementById('pending');
  if(!d.files.length){el.innerHTML='<p class="muted">没有待归类文件。</p>';return;}
  el.innerHTML='<table><tr><th>文件</th><th>类型</th><th>大小</th><th>归到项目</th><th></th></tr>'+
   d.files.map(f=>`<tr><td>${esc(f.name)}<br><span class="muted">${esc(f.path)}</span></td>
    <td>${esc(f.type)}</td><td>${size(f.size)}</td>
    <td><select id="sel-${esc(f.id)}">${projectNames.map(n=>`<option>${esc(n)}</option>`).join('')}</select></td>
    <td><button onclick="assign('${esc(f.id)}')">确认归属</button></td></tr>`).join('')+'</table>';
}
async function assign(id){
  const project=document.getElementById('sel-'+id).value;
  try{const d=await api('/api/pending/assign',{method:'POST',body:JSON.stringify({file_id:id,project})});
    alert('已归到「'+d.project+'」:'+d.path); await load();
  }catch(e){alert(e.message);}
}
async function search(){
  const q=document.getElementById('q').value, pr=document.getElementById('qproject').value;
  const d=await api('/api/search?keyword='+encodeURIComponent(q)+'&project='+encodeURIComponent(pr)+'&limit=20');
  document.getElementById('results').innerHTML=d.results.length?
    '<table><tr><th>文件</th><th>项目</th><th>类型</th><th>路径</th></tr>'+
    d.results.map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(r.project)}</td><td>${esc(r.type)}</td><td>${esc(r.path)}</td></tr>`).join('')+'</table>'
    :'<p class="muted">没有找到。</p>';
}
async function loadReports(){
  const [dup,inst]=await Promise.all([api('/api/dupes'),api('/api/installers')]);
  let h='<p>重复文件:'+dup.group_count+' 组,删除重复份可省 '+size(dup.save_bytes)+'。'+esc(dup.note)+'</p>';
  if(dup.groups.length)h+='<table><tr><th>组</th><th>份数</th><th>文件</th></tr>'+
    dup.groups.map(g=>`<tr><td>${esc(g.hash_prefix)}</td><td>${g.copies}</td><td>${g.files.map(f=>'['+esc(f.role)+'] '+esc(f.path)).join('<br>')}</td></tr>`).join('')+'</table>';
  h+='<p style="margin-top:14px">软件安装包:'+inst.count+' 个,共 '+size(inst.total_bytes)+'。'+esc(inst.advice)+'</p>';
  if(inst.installers.length)h+='<table><tr><th>安装包</th><th>大小</th></tr>'+
    inst.installers.map(f=>`<tr><td>${esc(f.path)}</td><td>${size(f.size)}</td></tr>`).join('')+'</table>';
  document.getElementById('reports').innerHTML=h;
}
async function loadRequests(){
  const d=await api('/api/requests');
  const el=document.getElementById('requests');
  if(!d.requests.length){el.innerHTML='<p class="muted">没有待确认请求。</p>';return;}
  el.innerHTML='<table><tr><th>站点</th><th>字段名</th><th>用途</th><th>发起工具</th><th>状态</th><th>操作</th></tr>'+
   d.requests.map(r=>`<tr><td>${esc(r.site)}</td><td>${esc(r.fields.join('、'))}</td><td>${esc(r.purpose)}</td>
    <td>${esc(r.tool)}</td><td>${esc(r.status)}</td>
    <td>${r.status==='pending'
      ?`<button onclick="decide('${esc(r.request_id)}',true)">批准</button>
        <button class="danger" onclick="decide('${esc(r.request_id)}',false)">拒绝</button>`
      :'<span class="muted">已批准,等插件填充</span>'}</td></tr>`).join('')+'</table>';
}
async function decide(id,approve){
  try{await api('/api/requests/decide',{method:'POST',body:JSON.stringify({request_id:id,approve})});
    await loadRequests();
  }catch(e){alert(e.message);}
}
async function loadGrantRequests(){
  const d=await api('/api/grant-requests');
  const el=document.getElementById('grantRequests');
  if(!d.requests.length){el.innerHTML='<p class="muted">没有待确认授权请求。</p>';return;}
  el.innerHTML='<table><tr><th>类型</th><th>工具</th><th>用途</th><th>字段(分级)</th><th>站点/provider</th><th>状态</th><th>操作</th></tr>'+
   d.requests.map(r=>`<tr><td>${esc(r.kind)}</td><td>${esc(r.tool)}</td><td>${esc(r.purpose||'-')}</td>
    <td>${esc(r.fields.map(f=>f+'('+r.field_tiers[f]+')').join('、')||'-')}</td>
    <td>${esc(r.site||r.provider||'-')}</td><td>${esc(r.status)}</td>
    <td>${r.status==='pending'
      ?`<button onclick="decideGrant('${esc(r.request_id)}',true)">批准</button>
        <button class="danger" onclick="decideGrant('${esc(r.request_id)}',false)">拒绝</button>`
      :'<span class="muted">已批准,等 AI 领取</span>'}</td></tr>`).join('')+'</table>';
}
async function decideGrant(id,approve){
  try{await api('/api/grant-requests/decide',{method:'POST',body:JSON.stringify({request_id:id,approve})});
    await loadGrantRequests();
  }catch(e){alert(e.message);}
}
async function loadStanding(){
  const d=await api('/api/standing');
  const el=document.getElementById('standing');
  if(!d.standing_grants.length){el.innerHTML='<p class="muted">没有常用授权(用命令行 standing-grant 设置)。</p>';return;}
  el.innerHTML='<table><tr><th>工具</th><th>字段(分级)</th><th>用途</th><th>已用/上限</th><th>状态</th><th>操作</th></tr>'+
   d.standing_grants.map(r=>`<tr><td>${esc(r.tool)}</td>
    <td>${esc(r.fields.map(f=>f+'('+r.field_tiers[f]+')').join('、'))}</td>
    <td>${esc(r.purpose)}</td><td>${esc(r.uses)}/${esc(r.max_uses)}</td><td>${esc(r.status)}</td>
    <td>${r.status==='active'
      ?`<button class="danger" onclick="revokeStanding('${esc(r.id)}')">撤销</button>`:'-'}</td></tr>`).join('')+'</table>';
}
async function revokeStanding(id){
  try{await api('/api/standing/revoke',{method:'POST',body:JSON.stringify({grant_id:id})});
    await loadStanding();
  }catch(e){alert(e.message);}
}
async function doctor(){
  const d=await api('/api/doctor');
  const mark={ok:'<span class="ok">正常</span>',warn:'<span class="warn">提醒</span>',error:'<span class="err">问题</span>'};
  document.getElementById('doctor').innerHTML=
    '<table><tr><th>检查项</th><th>结果</th><th>详情</th><th>下一步</th></tr>'+
    d.checks.map(c=>`<tr><td>${esc(c.name)}</td><td>${mark[c.status]||esc(c.status)}</td><td>${esc(c.detail)}</td><td>${esc(c.suggestion)}</td></tr>`).join('')+'</table>'+
    `<p class="muted">正常 ${d.summary.ok} 项、提醒 ${d.summary.warn} 项、问题 ${d.summary.error} 项。</p>`;
}
let auditData=null;
async function loadAudit(){
  auditData=await api('/api/audit?limit=100'); renderAudit();
}
function renderAudit(){
  if(!auditData)return;
  const q=(document.getElementById('audit-q').value||'').toLowerCase();
  const rows=auditData.entries.filter(e=>!q||JSON.stringify(e).toLowerCase().includes(q));
  document.getElementById('audit').innerHTML=
    '<p>共 '+auditData.total+' 条 · 按动作:'+esc(JSON.stringify(auditData.by_action))+
    '<br>按结果:'+esc(JSON.stringify(auditData.by_result))+'</p><p class="muted">'+esc(auditData.note)+'</p>'+
    (rows.length?'<table><tr><th>时间</th><th>动作</th><th>文件</th><th>工具</th><th>结果</th></tr>'+
     rows.map(e=>`<tr><td>${esc(e.ts)}</td><td>${esc(e.action)}</td><td>${esc(e.file)}</td><td>${esc(e.tool)}</td><td>${esc(e.result)}</td></tr>`).join('')+'</table>'
     :'<p class="muted">没有匹配的审计记录。</p>');
}
let importPlan=null;
async function importScan(){
  const src=document.getElementById('import-src').value.trim();
  if(!src){alert('先填旧文件目录');return;}
  try{
    importPlan=await api('/api/import/scan?source='+encodeURIComponent(src));
    const d=importPlan;
    document.getElementById('import-plan').innerHTML=
      '<p>共 '+d.total_files+' 个文件 · 敏感 '+d.sensitive_count+' 个(只计数) · 安装包 '+
      d.installer_count+' 个 · 重复 '+d.duplicate_count+' 个</p>'+
      '<table><tr><th>顶层目录</th><th>文件</th><th>建议</th><th>导入?</th><th>改名/并入项目</th></tr>'+
      d.project_candidates.map((c,i)=>`<tr><td>${esc(c.name)}</td><td>${c.files}</td><td>${esc(c.suggested_action)}</td>
       <td><input type="checkbox" id="imp-on-${i}" checked></td>
       <td><input id="imp-name-${i}" value="${esc(c.name==='(散文件)'?'':c.name)}" size="18">
       <select id="imp-merge-${i}"><option value="">不并入</option>${projectNames.map(n=>`<option>${esc(n)}</option>`).join('')}</select></td></tr>`).join('')+
      '</table><div class="row" style="margin-top:10px"><select id="import-mode"><option value="copy">复制导入(原文件不动)</option><option value="move">移动导入</option></select>'+
      '<button onclick="importApply()">确认导入</button></div>';
  }catch(e){alert(e.message);}
}
async function importApply(){
  if(!importPlan)return;
  const decisions={};
  importPlan.project_candidates.forEach((c,i)=>{
    decisions[c.name]={action:document.getElementById('imp-on-'+i).checked?'import':'exclude',
      rename:document.getElementById('imp-name-'+i).value.trim(),
      merge_into:document.getElementById('imp-merge-'+i).value};
  });
  try{
    const d=await api('/api/import/apply',{method:'POST',body:JSON.stringify({
      source:document.getElementById('import-src').value.trim(),
      mode:document.getElementById('import-mode').value,decisions})});
    alert('导入完成:'+JSON.stringify(d.counts)+' 批次='+d.batch+'(可 undo)');
    await load();
  }catch(e){alert(e.message);}
}
const tick=()=>{const d=new Date(),p=n=>String(n).padStart(2,'0');
 document.getElementById('clock').textContent=
  d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds());};
tick();setInterval(tick,1000);
const navLinks=[...document.querySelectorAll('#nav a')];
const spy=new IntersectionObserver(es=>{es.forEach(e=>{if(e.isIntersecting)
 navLinks.forEach(a=>a.classList.toggle('on',a.hash==='#'+e.target.id));});},
 {rootMargin:'-30% 0px -60% 0px'});
document.querySelectorAll('main section').forEach(sec=>spy.observe(sec));
load().catch(e=>{document.getElementById('cards').textContent='加载失败:'+e.message;});
</script></body></html>
"""


def pending_data(root: Path, limit=100) -> dict:
    con = awm.connect(root)
    rows = con.execute(
        "SELECT * FROM files WHERE status='待归类' AND sensitive=0 "
        "ORDER BY updated DESC LIMIT ?", (max(1, min(int(limit), 500)),)).fetchall()
    rows = [r for r in rows if not awm.blocked_file_row(root, r)]
    return {"files": [{"id": r["id"], "name": r["name"], "path": r["path"],
                       "type": r["type"], "size": r["size"]} for r in rows],
            "count": len(rows)}


def assign_pending(root: Path, file_id: str, project: str):
    """用户在界面点选待归类文件归属:移动进项目下载归档,更新索引,可 undo。

    返回 (data, error)。只处理非敏感待归类文件;项目必须已存在;
    文件被其他工具锁定时拒绝。纠正记审计,供后续学习/微调样本。
    """
    project = str(project or "").strip()
    con = awm.connect(root)
    if project not in [p["name"] for p in awm.load_projects(con)]:
        return None, f"项目「{project}」不存在,先建项目再归属"
    row = con.execute(
        "SELECT * FROM files WHERE id=? AND sensitive=0 AND status='待归类'",
        (str(file_id or ""),)).fetchone()
    if row is None:
        return None, "文件不在待归类列表(可能已处理),刷新页面再看"
    blocker = awm.lock_blocker(con, row["id"], "user")
    if blocker:
        return None, f"文件被 {blocker['tool']} 锁定,等它解锁或过期后再归属"
    src = awm.safe_indexed_path(root, row)
    if src is None or not src.is_file():
        return None, "文件路径不安全或在磁盘上找不到,先运行健康检查/sync"
    _pd = awm.safe_project_dir(root, project)
    if _pd is None:
        return None, "项目目录不安全,拒绝归属"
    dest_dir = _pd / "下载归档"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = awm.unique_dest(dest_dir / row["name"])
    batch = "gui-" + secrets.token_hex(4)
    src.replace(dest)
    rel = str(dest.relative_to(root))
    con.execute(
        "UPDATE files SET name=?, path=?, project=?, status='已归档', updated=? WHERE id=?",
        (dest.name, rel, project, awm.time.time(), row["id"]))
    con.execute(
        "INSERT INTO moves(batch,file_id,from_path,to_path,ts,mode) VALUES(?,?,?,?,?,'move')",
        (batch, row["id"], str(src), str(dest), awm.time.time()))
    awm.auto_link_version(con, row["id"], dest.name, project, "user")
    con.commit()
    # 扩展功能:界面点选即纠正学习 + 旧路径记录,下次同类自动归
    try:
        awm_ext.record_path(con, row["id"], str(src), rel, "界面点选归属")
        _plat = row["source_platform"] if "source_platform" in row.keys() else ""
        awm_ext.learn_correction(con, dest.name, project, _plat or "")
    except Exception:
        pass
    awm.audit(root, "user-assign", dest.name, "user",
              f"pending->{project};batch={batch}")
    return {"file_id": row["id"], "name": dest.name, "path": rel,
            "project": project, "batch": batch,
            "note": "已归属;可用 awm undo 撤销这一批"}, ""


def make_handler(root: Path, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AWM-GUI/0.1.4"

        def log_message(self, *args):  # 不刷屏,不记录令牌
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
            return host in ("127.0.0.1", "localhost", "::1")

        def _token_ok(self):
            return secrets.compare_digest(
                self.headers.get("X-AWM-Token") or "", token)

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False))

        def _guard(self):
            if not self._host_ok():
                self._json(403, {"error": "只接受本机访问"})
                return False
            if not self._token_ok():
                self._json(401, {"error": "缺少或错误的访问令牌,请用启动时打印的完整地址打开"})
                return False
            return True

        def do_GET(self):
            parsed = urlparse(self.path)
            path, qs = parsed.path, parse_qs(parsed.query)
            if path == "/":
                if not self._host_ok():
                    return self._json(403, {"error": "只接受本机访问"})
                return self._send(200, PAGE, "text/html; charset=utf-8")
            if not self._guard():
                return
            con = awm.connect(root)
            try:
                if path == "/api/status":
                    return self._json(200, awm.status_data(root, con))
                if path == "/api/projects":
                    return self._json(200, awm.projects_data(con))
                if path == "/api/search":
                    limit = max(1, min(int(qs.get("limit", ["20"])[0] or 20), 100))
                    return self._json(200, awm.search_data(
                        con, project=qs.get("project", [""])[0],
                        type_=qs.get("type", [""])[0],
                        keyword=qs.get("keyword", [""])[0], limit=limit))
                if path == "/api/pending":
                    return self._json(200, pending_data(root))
                if path == "/api/dupes":
                    return self._json(200, awm.dupes_data(con))
                if path == "/api/installers":
                    return self._json(200, awm.installers_data(con))
                if path == "/api/requests":
                    return self._json(200, awm.list_fill_requests(root))
                if path == "/api/grant-requests":
                    return self._json(200, awm.list_grant_requests(root))
                if path == "/api/standing":
                    return self._json(200, awm.list_standing_grants(root))
                if path == "/api/doctor":
                    return self._json(200, awm.doctor_data(root, con))
                if path == "/api/audit":
                    limit = max(1, min(int(qs.get("limit", ["100"])[0] or 100), 500))
                    return self._json(200, awm_ext.audit_screen_data(root, limit))
                if path == "/api/import/scan":
                    src = Path(qs.get("source", [""])[0]).expanduser()
                    if not src.is_dir():
                        return self._json(400, {"error": f"要导入的目录不存在:{src}"})
                    if awm.source_overlaps_workspace(root, src):
                        return self._json(400, {"error": "导入源与统一工作区重叠,拒绝扫描"})
                    return self._json(200, awm.import_scan_data(root, src.resolve()))
            except (ValueError, TypeError):
                return self._json(400, {"error": "参数不对"})
            return self._json(404, {"error": "没有这个接口"})

        def do_POST(self):
            if not self._guard():
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except (ValueError, TypeError):
                return self._json(400, {"error": "Content-Length 不合法"})
            if length < 0 or length > 65536:
                return self._json(413, {"error": "请求太大或不合法"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, TypeError):
                return self._json(400, {"error": "请求内容不是合法 JSON"})
            if not isinstance(body, dict):
                return self._json(400, {"error": "请求内容必须是 JSON 对象"})
            path = urlparse(self.path).path
            if path == "/api/pending/assign":
                data, err = assign_pending(
                    root, body.get("file_id", ""), body.get("project", ""))
                return self._json(400, {"error": err}) if err else self._json(200, data)
            if path == "/api/import/apply":
                data = awm_ext.import_apply_decisions(
                    root, body.get("source", ""),
                    mode=body.get("mode", "copy"),
                    decisions=body.get("decisions") or {})
                return self._json(400, {"error": data.get("error", "导入失败")}) \
                    if not data.get("ok") else self._json(200, data)
            if path == "/api/grant-requests/decide":
                # 批准/拒绝只能由用户在界面点击触发;令牌+本机校验防跨站调用。
                data, err = awm.decide_grant_request(
                    root, body.get("request_id", ""),
                    bool(body.get("approve")), via="gui")
                return self._json(400, {"error": err}) if err else self._json(200, data)
            if path == "/api/standing/revoke":
                data, err = awm.revoke_standing_grant(root, body.get("grant_id", ""))
                return self._json(400, {"error": err}) if err else self._json(200, data)
            if path == "/api/requests/decide":
                # 批准/拒绝只能由用户在界面点击触发;令牌+本机校验防跨站调用。
                data, err = awm.decide_fill_request(
                    root, body.get("request_id", ""),
                    bool(body.get("approve")), via="gui")
                return self._json(400, {"error": err}) if err else self._json(200, data)
            return self._json(404, {"error": "没有这个接口"})

    return Handler


def create_server(root: Path, port=8765, token=None):
    """只绑 127.0.0.1。port=0 时系统分配(测试用)。"""
    token = token or secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), make_handler(root, token))
    # 请求线程不阻塞进程退出:SIGTERM/SIGINT 优雅停机时不被空闲连接拖住。
    server.daemon_threads = True
    return server, token


def serve(root_arg, port=8765, open_browser=True) -> int:
    root = awm.require_workspace(root_arg)
    if root is None:
        return 1
    try:
        server, token = create_server(root, port)
    except OSError as e:
        print(f"图形界面启动失败:端口 {port} 可能被占用({e})")
        print(f"下一步:换端口重试,如 awm gui {root} --port 8766")
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}/?token={token}"
    print(f"图形界面已启动(只绑本机 127.0.0.1):{url}", flush=True)
    print("在浏览器打开上面地址即可;Ctrl-C 停止。不要把带令牌的地址发给别人。",
          flush=True)
    if open_browser:
        webbrowser.open(url)

    # SIGTERM(kill/服务管理器停机)与 SIGINT(Ctrl-C)都优雅退出:
    # handler 只另起线程调 shutdown()(不能在 serve_forever 所在线程里调,
    # 会死锁),serve_forever 返回后关监听端口,进程以 0 退出,不需 SIGKILL。
    # 实测发现无 handler 时某些环境下 SIGTERM 不结束进程,故显式处理。
    stopped_by = []

    def _on_signal(signum, _frame):
        if stopped_by:  # 重复信号不重复 shutdown
            return
        stopped_by.append(signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                old_handlers[sig] = signal.signal(sig, _on_signal)
            except (ValueError, OSError, AttributeError):
                pass  # 平台不支持时退回默认行为
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stopped_by.append(signal.SIGINT)
    finally:
        server.server_close()
        for sig, handler in old_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError, AttributeError):
                pass
    if stopped_by:
        print("\n图形界面已停止", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="gui.py", description="AI Workspace Manager 图形界面(本地 Web,只绑 127.0.0.1)")
    ap.add_argument("root", help="统一工作区根目录")
    ap.add_argument("--port", type=int, default=8765, help="本机端口,默认 8765")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args(argv)
    return serve(args.root, args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    sys.exit(main())
