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
import os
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
import awm_macos  # noqa: E402  # Mac:外接盘检测/磁盘空间/launchd 模板
import awm_personal  # noqa: E402  # 个人文件自动分类
import awm_space  # noqa: E402  # 空间分析:大文件/重复/缓存建议/项目占用
import awm_context  # noqa: E402  # F03 轻量上下文:项目状态摘要
import awm_snapshot  # noqa: E402  # 项目快照与回滚:增量哈希/差异预览/确认回滚
import awm_tags  # noqa: E402  # 文件标签与收藏:手动/自动标签+收藏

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
input,select{max-width:100%;background:var(--inset);color:var(--text);border:1px solid var(--line2);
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
.disk{border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin-bottom:10px;background:var(--inset)}
.disk-head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.disk-head b{font-size:15px}
.disk-head .free{margin-left:auto;font-family:var(--mono);font-size:13px}
.bar{height:8px;border-radius:4px;background:rgba(237,237,235,.09);margin:10px 0 8px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--ok);border-radius:4px;transition:width .6s var(--ease)}
.bar.warn i{background:var(--warn)}.bar.critical i{background:var(--err)}
.disk-meta{font-family:var(--mono);font-size:11.5px;color:var(--dim);display:flex;gap:16px;flex-wrap:wrap}
label.f{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--dim);min-width:0;max-width:100%}
label.f input,label.f select{min-width:110px}
.chk{display:inline-flex;gap:6px;align-items:center;color:var(--muted);font-size:13px;margin-right:14px}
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
 section{padding:16px 14px}
 table{display:block;overflow-x:auto;max-width:100%}
 td{word-break:break-word}
 input[size]{width:100%}
 .row>*{max-width:100%}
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
<a href="#s-disks"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><ellipse cx="12" cy="5.5" rx="8" ry="2.8"/><path d="M4 5.5v13c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-13"/><path d="M4 12c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8"/></svg>磁盘空间</a>
<a href="#s-space"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/></svg>空间分析</a>
<a href="#s-context"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 6h16M4 12h10M4 18h7"/></svg>轻量上下文</a>
<a href="#s-snapshot"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/></svg>快照回滚</a>
<a href="#s-storage"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="7" width="18" height="10" rx="2"/><path d="M7 12h4M17.5 12h.01"/></svg>外接盘自动</a>
<a href="#s-tags"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 2l2.9 6.3 6.9.8-5.1 4.7 1.4 6.8L12 17.3 5.9 20.6l1.4-6.8L2.2 9.1l6.9-.8z"/></svg>标签收藏</a>
<a href="#s-personal"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 4h16v16H4z"/><path d="M4 9h16M9 9v11"/></svg>个人文件分类</a>
<a href="#s-feedback"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/></svg>反馈报错</a>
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
<section id="s-disks"><h2>磁盘空间<span class="en">DISK SPACE · 实时</span></h2>
<p class="muted">本机磁盘与外接盘总容量、已用、剩余和占比,每 5 秒自动刷新。剩余低于 15% 提醒、低于 5% 严重提醒,方便提前调自动移出规则。</p>
<div id="disks">加载中…</div>
<div class="row"><button class="plain" onclick="loadDisks()">立即刷新</button>
<span class="muted" id="disks-updated"></span></div></section>
<section id="s-space"><h2>空间分析<span class="en">SPACE ANALYSIS</span></h2>
<p class="muted">大文件排行、重复文件(哈希比对)、可清理缓存建议、项目占用排行。只读分析不删任何文件;缓存建议含工作区内缓存与本机标准缓存位置,只建议不自动删,删除须你勾选确认后移到废纸篓(可恢复),永不永久删除。</p>
<div class="row"><label class="f">额外扫描目录(可选)<input id="sp-path" placeholder="如 /Users/你/Downloads" size="30"></label>
<label class="f">大文件门槛(MB)<input id="sp-minmb" type="number" min="0" step="0.1" value="10"></label>
<button onclick="spaceAnalyze()">开始分析</button>
<button class="plain" onclick="spaceTrash()">勾选项移到废纸篓</button></div>
<div id="space-result" style="margin-top:12px">点「开始分析」扫描工作区。</div></section>
<section id="s-context"><h2>轻量上下文<span class="en">PROJECT CONTEXT</span></h2>
<p class="muted">项目状态摘要:目标、进展、关键文件、下一步、阻塞。本地提取不耗模型额度,敏感文件排除;AI 进项目先读摘要省 token。</p>
<div class="row"><label class="f">项目名<input id="ctx-project" placeholder="如 我的项目" size="20"></label>
<button onclick="loadContext()">生成摘要</button></div>
<div id="context-result" style="margin-top:12px">输入项目名点「生成摘要」。</div></section>
<section id="s-snapshot"><h2>项目快照与回滚<span class="en">SNAPSHOT &amp; ROLLBACK</span></h2>
<p class="muted">增量哈希只存变化,同内容去重;敏感文件不进快照。回滚先预览差异,确认后执行且自动备份回滚前状态,多出文件移入隔离区不永久删除。保留策略只建议清理,不自动删。</p>
<div class="row"><label class="f">项目名<input id="snap-project" placeholder="如 我的项目" size="18"></label>
<label class="f">快照说明<input id="snap-label" placeholder="可选" size="16"></label>
<button onclick="snapCreate()">建快照</button>
<button class="plain" onclick="snapList()">快照列表</button>
<label class="f">保留最近几个<input id="snap-keep" type="number" min="1" value="10" style="width:64px"></label>
<button class="plain" onclick="snapRetention()">清理建议</button></div>
<div class="row" style="margin-top:10px">
<label class="f">自动快照<input id="snap-auto-on" type="checkbox"> 开</label>
<label class="f">间隔(小时)<input id="snap-auto-hours" type="number" min="1" value="24" style="width:72px"></label>
<button class="plain" onclick="snapAutoConfig()">保存自动规则</button>
<button class="plain" onclick="snapAutoRun()">立即自动跑一次</button></div>
<div id="snapshot-result" style="margin-top:12px">输入项目名建快照或看列表。</div></section>
<section id="s-storage"><h2>外接盘自动<span class="en">EXTERNAL DRIVE AUTO</span></h2>
<p class="muted">规则一次设定,之后自动移到外接盘、需要时自动拉回并汇报;离线、冲突、敏感、空间不足才停下问你。手动命令仍可兜底。</p>
<div id="storage-status">加载中…</div>
<div class="row" style="margin-top:12px">
<label class="f">卷标<input id="st-label" placeholder="如 移动硬盘" size="14"></label>
<label class="f">挂载路径<input id="st-path" placeholder="/Volumes/移动硬盘" size="24"></label>
<button class="plain" onclick="storageRegister()">登记外接盘</button></div>
<div class="row" style="margin-top:12px">
<label class="f">多久不用自动移出(天)<input id="st-idle" type="number" min="0" value="30"></label>
<label class="f">多大文件才移(MB)<input id="st-minmb" type="number" min="0" value="100"></label>
<label class="f">哪些项目(逗号分隔,空=全部)<input id="st-projects" size="20"></label>
<label class="f">排除项目<input id="st-exclude" size="16"></label>
<label class="f">自动拉回项目<input id="st-pull" size="16"></label>
<label class="f">单批最多文件<input id="st-maxfiles" type="number" min="1" value="100"></label>
<label class="f">单批最多 GB<input id="st-maxgb" type="number" min="0" step="0.1" value="20"></label>
<button onclick="storageConfig()">保存自动规则</button></div>
<div class="row" style="margin-top:12px">
<button class="plain" onclick="storageRun(true)">预览自动执行</button>
<button onclick="storageRun(false)">立即自动执行一次</button>
<button class="plain" onclick="storagePause(true)">暂停自动</button>
<button class="plain" onclick="storagePause(false)">恢复自动</button>
<button class="plain" onclick="storageUndo()">撤销最近一批</button>
<label class="f">定时隔(分钟)<input id="st-interval" type="number" min="5" max="1440" value="60"></label>
<button class="plain" onclick="launchdTemplate()">生成 macOS 定时任务</button></div>
<div id="storage-result" style="margin-top:12px"></div></section>
<section id="s-tags"><h2>标签与收藏<span class="en">TAGS &amp; FAVORITES</span></h2>
<p class="muted">自动标签按类型、用途、项目、成品生成;手动标签已知词自动双语(报表=Reports)。收藏常用文件一键直达。敏感文件永不打标签、不收藏、不出现在结果里。</p>
<div id="tags-list">加载中…</div>
<div class="row" style="margin-top:12px">
<input id="tag-q" placeholder="标签/文件名/项目,中英文都行" size="26">
<span class="chk"><input type="checkbox" id="tag-fav-only">只看收藏</span>
<button onclick="tagSearch()">按标签搜索</button>
<button class="plain" onclick="tagAuto()">刷新自动标签</button>
<button class="plain" onclick="loadFavorites()">看收藏列表</button></div>
<div class="row" style="margin-top:12px">
<input id="tag-file" placeholder="文件名或文件ID" size="24">
<input id="tag-name" placeholder="标签名,如 重要 / 报表" size="18">
<button onclick="tagAdd()">打标签</button>
<button class="plain" onclick="tagRemove()">去标签</button>
<button class="plain" onclick="favoriteToggle(true)">收藏</button>
<button class="plain" onclick="favoriteToggle(false)">取消收藏</button></div>
<div id="tags-result" style="margin-top:12px"></div></section>
<section id="s-personal"><h2>个人文件分类<span class="en">PERSONAL FILES</span></h2>
<p class="muted">项目外的 PPT、Excel、报表等自动分类:文件夹按你的语言命名,AI 索引带双语别名。只看扩展名、文件名和时间,不读内容;敏感文件跳过。整盘扫描须用命令行明确授权,界面不开放。</p>
<div id="personal-status">加载中…</div>
<div class="row" style="margin-top:12px">
<span class="chk"><input type="checkbox" id="pf-desktop" checked>桌面</span>
<span class="chk"><input type="checkbox" id="pf-downloads" checked>下载</span>
<span class="chk"><input type="checkbox" id="pf-documents" checked>文稿</span>
<span class="chk"><input type="checkbox" id="pf-home">整个用户目录</span>
<label class="f">文件夹语言<select id="pf-lang">
<option value="auto">自动检测</option><option value="zh">中文</option>
<option value="en">English</option></select></label>
<span class="chk"><input type="checkbox" id="pf-auto">开启自动分类</span>
<button onclick="personalConfig()">保存分类规则</button></div>
<div class="row" style="margin-top:12px">
<button class="plain" onclick="personalPreview()">预览分类(不移动)</button>
<button onclick="personalRun()">立即分类一次</button>
<button class="plain" onclick="personalUndo()">撤销最近一批</button></div>
<div id="personal-result" style="margin-top:12px"></div></section>
<section id="s-feedback"><h2>反馈与报错<span class="en">FEEDBACK</span></h2><p class="muted">遇到报错、归档不对或有功能建议，请到 GitHub Issues 反馈，附系统版本、命令与报错信息，不要贴密码密钥或敏感文件名。</p><p><a href="https://github.com/pengyicai203-gif/one-project-home/issues/new/choose" target="_blank" rel="noopener">提交反馈 / 报错</a></p></section>
<section id="s-doctor"><h2>健康检查<span class="en">DOCTOR</span></h2>
<button onclick="doctor()">运行健康检查</button>
<div id="doctor" style="margin-top:12px"></div></section>
</main>
<script>
const token=new URLSearchParams(location.search).get('token')||'';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// 动态按钮一律 data-action/data-arg + 事件委托:标签名/ID 等用户数据
// 只作为属性值经 dataset 读取,不会被当 JS 代码解析(防存储型 XSS)。
const ACTIONS={snapDiff:id=>snapDiff(id),snapRollback:id=>snapRollback(id),
 tagQuick:zh=>tagQuick(zh),assign:id=>assign(id),
 decide:(id,v)=>decide(id,v==='true'),
 decideGrant:(id,v)=>decideGrant(id,v==='true'),
 revokeStanding:id=>revokeStanding(id)};
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-action]');if(!b)return;
 const fn=ACTIONS[b.dataset.action];if(fn)fn(b.dataset.arg||'',b.dataset.value||'');});
const size=n=>n>=1073741824?(n/1073741824).toFixed(1)+' GB':n>=1048576?(n/1048576).toFixed(1)+' MB':n>=1024?(n/1024).toFixed(1)+' KB':n+' B';
async function api(path,opts={}){
  let r;
  try{r=await fetch(path,{...opts,headers:{'X-AWM-Token':token,'Content-Type':'application/json',...(opts.headers||{})}});}
  catch(e){throw new Error('连不上本地服务,请确认图形界面还在运行后重试');}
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
  await loadDisks(); await loadStorage(); await loadPersonal(); await loadTags();
}
const kindName={local:'本机',external:'外接盘',volume:'卷'};
async function loadDisks(){
  try{
    const d=await api('/api/disks');
    document.getElementById('disks').innerHTML=d.disks.map(x=>{
      if(x.total_bytes==null)return `<div class="disk"><div class="disk-head"><b>${esc(x.name)}</b>
        <span class="muted">${esc(kindName[x.kind]||x.kind)} · ${esc(x.path)}</span>
        <span class="free warn">离线/读不到</span></div>
        <p class="muted" style="margin-top:8px">${esc(x.alert)}</p></div>`;
      const cls=x.level==='critical'?'critical':x.level==='warn'?'warn':'';
      return `<div class="disk"><div class="disk-head"><b>${esc(x.name)}</b>
        <span class="muted">${esc(kindName[x.kind]||x.kind)}${x.registered?' · 已登记':''} · ${esc(x.path)}</span>
        <span class="free ${cls==='critical'?'err':cls==='warn'?'warn':'ok'}">剩余 ${esc(x.free_human)}(${x.free_percent}%)</span></div>
        <div class="bar ${cls}"><i style="width:${Math.min(100,Math.max(0,x.used_percent))}%"></i></div>
        <div class="disk-meta"><span>总容量 ${esc(x.total_human)}</span>
        <span>已用 ${esc(x.used_human)}(${x.used_percent}%)</span>
        <span>剩余 ${esc(x.free_human)}(${x.free_percent}%)</span></div>
        ${x.alert?`<p class="${cls==='critical'?'err':'warn'}" style="margin-top:8px">${esc(x.alert)}</p>`:''}</div>`;
    }).join('')+`<p class="muted">${esc(d.note)}</p>`;
    document.getElementById('disks-updated').textContent=
      '更新于 '+new Date().toLocaleTimeString();
  }catch(e){document.getElementById('disks').textContent='空间读取失败:'+e.message;}
}
setInterval(()=>{if(!document.hidden)loadDisks();},5000);
const splitList=id=>document.getElementById(id).value.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
async function loadContext(){
  const el=document.getElementById('context-result');
  const pr=document.getElementById('ctx-project').value.trim();
  if(!pr){el.textContent='先输入项目名。';return;}
  el.textContent='生成中…';
  try{const d=await api('/api/context?project='+encodeURIComponent(pr));
    el.innerHTML='<pre style="white-space:pre-wrap">'+esc(d.summary)+'</pre><p class="muted">'+esc(d.note)+'</p>';
  }catch(e){el.textContent='生成失败:'+e.message;}
}

function snapProject(){const pr=document.getElementById('snap-project').value.trim();
  if(!pr){document.getElementById('snapshot-result').textContent='先输入项目名。';}return pr;}
async function snapCreate(){const pr=snapProject();if(!pr)return;
  const el=document.getElementById('snapshot-result');el.textContent='建快照中…';
  try{const d=await api('/api/snapshots/create',{method:'POST',body:JSON.stringify(
    {project:pr,label:document.getElementById('snap-label').value.trim()})});
    showResult('snapshot-result',d);await snapList();
  }catch(e){el.textContent='建快照失败:'+e.message;}}
async function snapList(){const pr=snapProject();if(!pr)return;
  const el=document.getElementById('snapshot-result');
  try{const d=await api('/api/snapshots?project='+encodeURIComponent(pr));
    document.getElementById('snap-auto-on').checked=!!d.auto.enabled;
    document.getElementById('snap-auto-hours').value=d.auto.interval_hours;
    el.innerHTML='<p class="muted">共 '+d.count+' 个快照,内容存储 '+esc(d.objects_human)
      +'。'+esc(d.note)+'</p><table>'+(d.snapshots.map(x=>'<tr><td>'+esc(x.created_text)
      +'</td><td>'+esc(x.label)+'<br><span class="muted">'+esc(x.id)+'</span></td><td>'
      +x.file_count+' 文件</td><td><button class="plain" data-action="snapDiff" data-arg="'+esc(x.id)
      +'">预览差异</button> <button class="plain" data-action="snapRollback" data-arg="'+esc(x.id)
      +'">回滚到此</button></td></tr>').join('')||'<tr><td>暂无快照</td></tr>')+'</table>';
  }catch(e){el.textContent='读取失败:'+e.message;}}
async function snapDiff(id){const pr=snapProject();if(!pr)return;
  const el=document.getElementById('snapshot-result');el.textContent='比对中…';
  try{const d=await api('/api/snapshots/diff?project='+encodeURIComponent(pr)
      +'&snapshot='+encodeURIComponent(id));
    const list=(t,a)=>a.length?'<h3>'+t+' ('+a.length+')</h3><pre style="white-space:pre-wrap">'
      +esc(a.slice(0,50).join('\n'))+'</pre>':'';
    el.innerHTML='<p>快照 '+esc(id)+' 与当前:未变 '+d.unchanged+'</p>'
      +list('快照后新增(回滚会移入隔离区)',d.added_since_snapshot)
      +list('快照后删除(回滚会恢复)',d.removed_since_snapshot)
      +list('快照后修改(回滚会恢复)',d.changed_since_snapshot)
      +'<p class="muted">'+esc(d.note)+'</p>';
  }catch(e){el.textContent='比对失败:'+e.message;}}
async function snapRollback(id){const pr=snapProject();if(!pr)return;
  await snapDiff(id);
  if(!confirm('确认回滚到快照 '+id+'?执行前会自动备份当前状态,多出文件移入隔离区不永久删除。'))return;
  try{const d=await api('/api/snapshots/rollback',{method:'POST',
      body:JSON.stringify({project:pr,snapshot:id,confirm:true})});
    showResult('snapshot-result',d);
  }catch(e){alert('回滚失败:'+e.message);}}
async function snapRetention(){const pr=snapProject();if(!pr)return;
  const keep=document.getElementById('snap-keep').value||10;
  try{const d=await api('/api/snapshots/retention?project='+encodeURIComponent(pr)
      +'&keep='+encodeURIComponent(keep));
    showResult('snapshot-result',d);
  }catch(e){alert('读取失败:'+e.message);}}
async function snapAutoConfig(){const pr=snapProject();if(!pr)return;
  try{const d=await api('/api/snapshots/auto-config',{method:'POST',body:JSON.stringify({
      enabled:document.getElementById('snap-auto-on').checked,
      interval_hours:Number(document.getElementById('snap-auto-hours').value||24),
      projects:[pr]})});
    showResult('snapshot-result',d);
  }catch(e){alert('保存失败:'+e.message);}}
async function snapAutoRun(){
  try{const d=await api('/api/snapshots/auto-run',{method:'POST',body:'{}'});
    showResult('snapshot-result',d);
  }catch(e){alert('执行失败:'+e.message);}}
async function spaceAnalyze(){
  const el=document.getElementById('space-result');el.textContent='分析中…';
  try{
    const path=document.getElementById('sp-path').value.trim();
    const minmb=document.getElementById('sp-minmb').value||10;
    const d=await api('/api/space?min_mb='+encodeURIComponent(minmb)+(path?'&path='+encodeURIComponent(path):''));
    const row=(c,a,b)=>'<tr><td>'+c+'</td><td>'+a+'</td><td class="muted">'+b+'</td></tr>';
    const chk=p=>'<input type="checkbox" class="sp-pick" value="'+esc(p)+'">';
    el.innerHTML='<p class="muted">扫描 '+d.file_count+' 个文件共 '+esc(d.total_human)
      +(d.truncated?'(已达上限截断)':'')+';重复可省 '+esc(d.duplicate_wasted_human)
      +';缓存建议共 '+esc(d.cache_total_human)+'。'+esc(d.note)+'</p>'
      +'<h3>项目占用排行</h3><table>'+d.projects.map(x=>row('',esc(x.size_human)+' ('+x.percent+'%)',esc(x.name)+' · '+x.file_count+' 文件')).join('')+'</table>'
      +'<h3>大文件排行</h3><table>'+(d.large_files.map(f=>row('',esc(f.size_human),esc(f.path))).join('')||row('','无',''))+'</table>'
      +'<h3>重复文件(勾选多余副本)</h3><table>'+(d.duplicates.flatMap(g=>g.extra.map(p=>row(chk(p),esc(g.size_human),'保留 '+esc(g.keep)+' · 副本 '+esc(p)))).join('')||row('','无',''))+'</table>'
      +'<h3>可清理缓存建议(勾选后确认才移废纸篓)</h3><table>'+(d.cache_suggestions.map(c=>row(chk(c.path),esc(c.size_human),esc(c.path)+' · '+esc(c.reason))).join('')||row('','无',''))+'</table>';
  }catch(e){el.textContent='分析失败:'+e.message;}
}
async function spaceTrash(){
  const paths=[...document.querySelectorAll('.sp-pick:checked')].map(x=>x.value);
  if(!paths.length){alert('先勾选要移到废纸篓的缓存或重复副本');return;}
  if(!confirm('把勾选的 '+paths.length+' 项移到废纸篓?可在废纸篓恢复,不会永久删除。'))return;
  try{const d=await api('/api/space/trash',{method:'POST',body:JSON.stringify({paths,confirm:true})});
    showResult('space-result',d);await loadDisks();
  }catch(e){alert('移动失败:'+e.message);}
}
async function loadStorage(){
  const d=await api('/api/storage/status');
  const r=d.rule,dev=d.device;
  document.getElementById('storage-status').innerHTML=
    `<p>自动规则:${r.enabled?(r.paused?'<span class="warn">已启用但暂停</span>':'<span class="ok">已启用</span>'):'未启用'}
     · 外接盘:${dev?esc(dev.label)+'('+(dev.online?'<span class="ok">在线</span>':'<span class="warn">离线</span>')+')':'还没登记'}
     · 本机资产 ${d.local_assets} · 外接资产 ${d.external_assets}</p>
     <p class="muted">${esc(d.note||'')}</p>`;
  if(dev){document.getElementById('st-label').value=dev.label;
    document.getElementById('st-path').value=dev.mount_path;}
  document.getElementById('st-idle').value=r.idle_days;
  document.getElementById('st-minmb').value=r.min_size_mb;
  document.getElementById('st-projects').value=(r.projects||[]).join(',');
  document.getElementById('st-exclude').value=(r.exclude_projects||[]).join(',');
  document.getElementById('st-pull').value=(r.pull_projects||[]).join(',');
  document.getElementById('st-maxfiles').value=r.max_batch_files;
  document.getElementById('st-maxgb').value=r.max_batch_gb;
}
const showResult=(id,d)=>{
  const bits=[];
  if(typeof d.moved==='number')bits.push('已移动 '+d.moved+' 个');
  if(typeof d.pulled==='number'&&d.pulled)bits.push('已拉回 '+d.pulled+' 个');
  if(typeof d.restored==='number')bits.push('已恢复 '+d.restored+' 个');
  if(typeof d.suggested_count==='number')bits.push('建议清理 '+d.suggested_count+' 个快照,可回收 '+esc(d.reclaimable_human||''));
  if(Array.isArray(d.plans))bits.push(d.plans.length?d.plans.map(p=>(p.direction==='pull'?'拉回':'移出')+' '+esc(p.project)+' '+p.count+' 个').join('；'):'没有符合规则的文件');
  if(Array.isArray(d.generated))bits.push('已生成 '+d.generated.length+' 个文件');
  if(Array.isArray(d.results))bits.push('执行 '+d.results.length+' 批');
  document.getElementById(id).innerHTML='<p>'+esc(d.note||d.error||'完成')+'</p>'
   +(bits.length?'<p>'+bits.join(' · ')+'</p>':'')
   +'<details><summary class="muted">技术详情</summary><p class="muted" style="word-break:break-all">'
   +esc(JSON.stringify(d).slice(0,1200))+'</p></details>';};
async function storageRegister(){
  try{const d=await api('/api/storage/register',{method:'POST',body:JSON.stringify({
    label:document.getElementById('st-label').value.trim(),
    path:document.getElementById('st-path').value.trim()})});
    showResult('storage-result',d);await loadStorage();await loadDisks();
  }catch(e){alert(e.message);}
}
async function storageConfig(){
  try{const d=await api('/api/storage/config',{method:'POST',body:JSON.stringify({
    idle_days:Number(document.getElementById('st-idle').value),
    min_size_mb:Number(document.getElementById('st-minmb').value),
    projects:splitList('st-projects'),exclude_projects:splitList('st-exclude'),
    pull_projects:splitList('st-pull'),
    max_batch_files:Number(document.getElementById('st-maxfiles').value),
    max_batch_gb:Number(document.getElementById('st-maxgb').value)})});
    showResult('storage-result',d);await loadStorage();
  }catch(e){alert(e.message);}
}
async function storageRun(dry){
  try{const d=await api('/api/storage/run',{method:'POST',
    body:JSON.stringify({dry_run:dry})});
    showResult('storage-result',d);await loadStorage();await loadDisks();
  }catch(e){alert(e.message);}
}
async function storagePause(paused){
  try{const d=await api('/api/storage/pause',{method:'POST',
    body:JSON.stringify({paused})});
    showResult('storage-result',d);await loadStorage();
  }catch(e){alert(e.message);}
}
async function storageUndo(){
  try{const d=await api('/api/storage/undo',{method:'POST',body:'{}'});
    showResult('storage-result',d);await loadStorage();await loadDisks();
  }catch(e){alert(e.message);}
}
async function launchdTemplate(){
  try{const d=await api('/api/macos/launchd',{method:'POST',body:JSON.stringify({
    interval_minutes:Number(document.getElementById('st-interval').value)})});
    showResult('storage-result',d);
  }catch(e){alert(e.message);}
}
async function loadPersonal(){
  const d=await api('/api/personal/status');
  const c=d.config;
  document.getElementById('personal-status').innerHTML=
    `<p>已分类 ${d.classified_count} 个 · 自动分类:${c.auto?'<span class="ok">开</span>':'关(只预览)'}
     · 文件夹语言:${esc(d.effective_language)} · 范围:${esc((c.scopes||[]).map(s=>({desktop:'桌面',downloads:'下载',documents:'文稿',home:'整个用户目录'}[s]||s)).join('、')||'未设定(默认勾选桌面/下载/文稿,保存后生效)')}</p>
     <p class="muted">${d.resolved_roots.map(r=>esc({desktop:'桌面',downloads:'下载',documents:'文稿',home:'用户目录',disk:'整盘',source:'指定目录'}[r.scope]||r.scope)+':'+esc(r.path)+(r.exists?'':' (不存在)')).join('<br>')}</p>
     <p class="muted">${esc(d.note)}</p>`;
  const scopes=(c.scopes&&c.scopes.length)?c.scopes:['desktop','downloads','documents'];
  for(const s of ['desktop','downloads','documents','home'])
    document.getElementById('pf-'+s).checked=scopes.includes(s);
  document.getElementById('pf-lang').value=c.language||'auto';
  document.getElementById('pf-auto').checked=!!c.auto;
}
async function personalConfig(){
  const scopes=['desktop','downloads','documents','home']
    .filter(s=>document.getElementById('pf-'+s).checked);
  if(!scopes.length){alert('先勾选至少一个范围:桌面、下载或文稿');return;}
  try{const d=await api('/api/personal/config',{method:'POST',body:JSON.stringify({
    scopes,language:document.getElementById('pf-lang').value,
    auto:document.getElementById('pf-auto').checked})});
    showResult('personal-result',d);await loadPersonal();
  }catch(e){alert(e.message);}
}
async function personalPreview(){
  try{const d=await api('/api/personal/preview');
    document.getElementById('personal-result').innerHTML=
      `<p>预览:${d.items.length} 个待分类(未移动),跳过 ${d.skipped.length} 个。${esc(d.note)}</p>`+
      (d.items.length?'<table><tr><th>文件</th><th>将归到</th></tr>'+
       d.items.slice(0,30).map(x=>`<tr><td>${esc(x.name)}</td><td>${esc(x.folder_zh)} · ${esc(x.folder_en)}</td></tr>`).join('')+'</table>':'');
  }catch(e){alert(e.message.includes('未设定扫描范围')?'还没保存分类范围:先勾选桌面/下载/文稿,点「保存分类规则」再预览':e.message);}
}
async function personalRun(){
  try{const d=await api('/api/personal/run',{method:'POST',body:'{}'});
    showResult('personal-result',d);await loadPersonal();
  }catch(e){alert(e.message);}
}
async function personalUndo(){
  try{const d=await api('/api/personal/undo',{method:'POST',body:'{}'});
    showResult('personal-result',d);await loadPersonal();
  }catch(e){alert(e.message);}
}

async function loadTags(){
  const d=await api('/api/tags');
  document.getElementById('tags-list').innerHTML=
    `<p>收藏 ${d.favorites} 个 · 标签 ${d.tags.length} 种</p>`+
    (d.tags.length?'<p>'+d.tags.slice(0,40).map(t=>
      `<button class="plain" data-action="tagQuick" data-arg="${esc(t.zh)}">${esc(t.zh)}${t.en&&t.en!==t.zh?' / '+esc(t.en):''} (${t.files})</button>`).join(' ')+'</p>'
      :'<p class="muted">还没标签,点「刷新自动标签」按类型用途项目生成。</p>');
}
function tagQuick(zh){document.getElementById('tag-q').value=zh;tagSearch();}
function renderTagFiles(d){
  document.getElementById('tags-result').innerHTML=
    `<p>查到 ${d.count} 个</p>`+(d.files.length?
    '<table><tr><th>文件</th><th>项目</th><th>标签</th></tr>'+
    d.files.map(x=>`<tr><td>${x.favorite?'★ ':''}${esc(x.name)}<br><span class="muted">${esc(x.path)}</span></td><td>${esc(x.project)}</td><td>${x.tags.map(t=>esc(t.zh)).join('、')}</td></tr>`).join('')+'</table>':'');
}
async function tagSearch(){
  try{const q=document.getElementById('tag-q').value;
    const fav=document.getElementById('tag-fav-only').checked?'1':'';
    renderTagFiles(await api('/api/tags/search?keyword='+encodeURIComponent(q)+'&favorites='+fav));
  }catch(e){alert(e.message);}
}
async function loadFavorites(){
  try{renderTagFiles(await api('/api/tags/search?favorites=1'));}catch(e){alert(e.message);}
}
async function tagAuto(){
  try{const d=await api('/api/tags/auto',{method:'POST',body:'{}'});
    document.getElementById('tags-result').innerHTML=`<p>${d.files} 个文件,${d.auto_tags} 个自动标签。${esc(d.note)}</p>`;
    await loadTags();
  }catch(e){alert(e.message);}
}
async function tagAdd(){await tagOp('/api/tags/add');}
async function tagRemove(){await tagOp('/api/tags/remove');}
async function tagOp(path){
  const file=document.getElementById('tag-file').value.trim();
  const tag=document.getElementById('tag-name').value.trim();
  if(!file||!tag){alert('先填文件名(或文件ID)和标签名,再点打标签/去标签');return;}
  try{const d=await api(path,{method:'POST',body:JSON.stringify({file,tag})});
    document.getElementById('tags-result').innerHTML=`<p>${esc(d.note||'')}</p>`;
    await loadTags();
  }catch(e){alert(e.message);}
}
async function favoriteToggle(on){
  const file=document.getElementById('tag-file').value.trim();
  if(!file){alert('先填文件名(或文件ID),再点收藏/取消收藏');return;}
  try{const d=await api('/api/tags/favorite',{method:'POST',body:JSON.stringify({file,on})});
    document.getElementById('tags-result').innerHTML=`<p>${esc(d.note)}${esc(d.file.name)}</p>`;
    await loadTags();
  }catch(e){alert(e.message);}
}
async function loadPending(){
  const d=await api('/api/pending');
  const el=document.getElementById('pending');
  if(!d.files.length){el.innerHTML='<p class="muted">没有待归类文件。</p>';return;}
  el.innerHTML='<table><tr><th>文件</th><th>类型</th><th>大小</th><th>归到项目</th><th></th></tr>'+
   d.files.map(f=>`<tr><td>${esc(f.name)}<br><span class="muted">${esc(f.path)}</span></td>
    <td>${esc(f.type)}</td><td>${size(f.size)}</td>
    <td><select id="sel-${esc(f.id)}">${projectNames.map(n=>`<option>${esc(n)}</option>`).join('')}</select></td>
    <td><button data-action="assign" data-arg="${esc(f.id)}">确认归属</button></td></tr>`).join('')+'</table>';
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
      ?`<button data-action="decide" data-arg="${esc(r.request_id)}" data-value="true">批准</button>
        <button class="danger" data-action="decide" data-arg="${esc(r.request_id)}" data-value="false">拒绝</button>`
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
      ?`<button data-action="decideGrant" data-arg="${esc(r.request_id)}" data-value="true">批准</button>
        <button class="danger" data-action="decideGrant" data-arg="${esc(r.request_id)}" data-value="false">拒绝</button>`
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
      ?`<button class="danger" data-action="revokeStanding" data-arg="${esc(r.id)}">撤销</button>`:'-'}</td></tr>`).join('')+'</table>';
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
const auditActionName={'user-assign':'待归类确认','snapshot-create':'建快照',
 'storage-register':'登记外接盘','storage-auto-config':'外接盘自动规则',
 'storage-auto-run':'外接盘自动执行','storage-undo':'撤销外接盘批次',
 'storage-move':'移到外接盘','storage-pull':'从外接盘拉回',
 'storage-auto-pause':'暂停外接盘自动','storage-auto-resume':'恢复外接盘自动',
 'passport-export':'导出护照','passport-import':'导入护照','personal-run':'个人文件分类',
 'import-apply':'首次导入','import-apply-gui':'首次导入(界面)','grant':'授权取用',
 'grant-request':'授权请求','fetch':'凭授权取用','deliver':'密码交付',
 'configure':'配置注入','profile':'个人信息取用','fill-request':'代填请求',
 'browser-fill-request':'代填请求','macos-launchd-template':'生成定时任务',
 'cold-archive':'冷归档','cold-restore':'冷恢复','lock':'加锁','mark-final':'标最终版',
 'relay-create':'建接力','relay-accept':'接接力','relay-void':'作废接力',
 'adapt-apply':'工具对接','adapt-restore':'恢复对接','model-classify':'本地模型分类',
 'model-summarize':'本地模型摘要','model-autoconnect':'模型自动接入',
 'finetune-export':'脱敏导出','ingest-secret-shape':'密钥形态拦截',
 'project-lifecycle':'项目生命周期','register-source':'登记来源'};
const auditResultName={ok:'成功',approved:'已批准',rejected:'已拒绝',denied:'已拒绝',
 error:'失败',failed:'失败'};
const auditResultText=r=>String(r||'').replace(/^pending->/,'待归类归到 ')
  .replace(/;batch=.*/,'');
const auditCounts=(obj,names)=>{const ks=Object.keys(obj||{});
  return ks.length?ks.map(k=>esc(names[k]||auditResultText(k))+' '+obj[k]+' 次').join('、'):'无';};
function renderAudit(){
  if(!auditData)return;
  const q=(document.getElementById('audit-q').value||'').toLowerCase();
  const rows=auditData.entries.filter(e=>!q||JSON.stringify(e).toLowerCase().includes(q));
  document.getElementById('audit').innerHTML=
    '<p>共 '+auditData.total+' 条 · 按动作:'+auditCounts(auditData.by_action,auditActionName)+
    '<br>按结果:'+auditCounts(auditData.by_result,auditResultName)+'</p><p class="muted">'+esc(auditData.note)+'</p>'+
    (rows.length?'<table><tr><th>时间</th><th>动作</th><th>文件</th><th>工具</th><th>结果</th></tr>'+
     rows.map(e=>`<tr><td>${esc(e.ts)}</td><td>${esc(auditActionName[e.action]||e.action)}</td><td>${esc(e.file)}</td><td>${esc(e.tool)}</td><td>${esc(auditResultName[e.result]||auditResultText(e.result))}</td></tr>`).join('')+'</table>'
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
      d.project_candidates.map((c,i)=>`<tr><td>${esc(c.name)}${(c.sample_files&&c.sample_files.length)?'<br><span class="muted">'+c.sample_files.map(esc).join('<br>')+(c.files>c.sample_files.length?'<br>等共 '+c.files+' 个':'')+'</span>':''}</td><td>${c.files}</td><td>${esc(c.suggested_action)}</td>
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
    const cnt=Object.entries(d.counts||{}).map(([k,v])=>k+' '+v+' 个').join('、');
    alert('导入完成'+(cnt?':'+cnt:'')+'。批次 '+d.batch+',可撤销(undo)。');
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
    with awm.connect(root) as con:
        rows = con.execute(
            "SELECT * FROM files WHERE status='待归类' AND sensitive=0 "
            "ORDER BY updated DESC LIMIT ?", (max(1, min(int(limit), 500)),)).fetchall()
        rows = [r for r in rows if not awm.blocked_file_row(root, r)]
        return {"files": [{"id": r["id"], "name": r["name"], "path": r["path"],
                           "type": r["type"], "size": r["size"]} for r in rows],
                "count": len(rows)}


def assign_pending(root: Path, file_id: str, project: str):
    root = awm.canon_path(root)  # 入口规范化:resolve 形式统一(CI#29)
    """用户在界面点选待归类文件归属:移动进项目下载归档,更新索引,可 undo。

    返回 (data, error)。只处理非敏感待归类文件;项目必须已存在;
    文件被其他工具锁定时拒绝。纠正记审计,供后续学习/微调样本。
    """
    project = str(project or "").strip()
    with awm.connect(root) as con:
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
        rel = awm.rel_posix(dest, root)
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


# 单用户本地界面:请求串行处理。磁盘每 5 秒自动刷新与写操作并发抢
# SQLite 写锁曾实测 database is locked 空响应,串行后不再并发碰库。
_REQUEST_LOCK = threading.Lock()


def make_handler(root: Path, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AWM-GUI/0.2.0"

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
            with _REQUEST_LOCK:
                return self._do_get(path, qs)

        def _do_get(self, path, qs):
            con = None
            try:
                con = awm.connect(root)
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
                if path == "/api/space":
                    extra = [qs.get("path", [""])[0]] if qs.get("path", [""])[0] else []
                    return self._json(200, awm_space.space_analyze_data(
                        root, extra_paths=extra,
                        min_mb=float(qs.get("min_mb", ["10"])[0] or 10)))
                if path == "/api/context":
                    return self._json(200, awm_context.context_data(
                        root, qs.get("project", [""])[0]))
                if path == "/api/snapshots":
                    return self._json(200, awm_snapshot.snapshot_list_data(
                        root, qs.get("project", [""])[0]))
                if path == "/api/snapshots/diff":
                    return self._json(200, awm_snapshot.snapshot_diff_data(
                        root, qs.get("project", [""])[0],
                        qs.get("snapshot", [""])[0]))
                if path == "/api/snapshots/retention":
                    return self._json(200, awm_snapshot.snapshot_retention_data(
                        root, qs.get("project", [""])[0],
                        keep=int(qs.get("keep", ["10"])[0] or 10)))
                if path == "/api/disks":
                    return self._json(200, awm_macos.disk_space_data(root))
                if path == "/api/macos/status":
                    return self._json(200, awm_macos.macos_status_data(root))
                if path == "/api/storage/status":
                    data = awm_ext.storage_auto_status_data(root)
                    listing = awm_ext.storage_list_data(root)
                    data["local_assets"] = listing.get("local_assets", 0)
                    data["external_assets"] = listing.get("external_assets", 0)
                    data["devices"] = listing.get("devices", [])
                    if not data.get("device") and data["devices"]:
                        data["device"] = data["devices"][0]
                    return self._json(200, data)
                if path == "/api/tags":
                    return self._json(200, awm_tags.tag_list_data(root))
                if path == "/api/tags/search":
                    return self._json(200, awm_tags.tag_search_data(
                        root, qs.get("keyword", [""])[0],
                        qs.get("favorites", [""])[0] in ("1", "true")))
                if path == "/api/personal/status":
                    return self._json(200, awm_personal.personal_status_data(root))
                if path == "/api/personal/preview":
                    data = awm_personal.personal_preview_data(root)
                    return self._json(200 if data.get("ok") else 400, data)
                if path == "/api/import/scan":
                    src = Path(qs.get("source", [""])[0]).expanduser()
                    if not src.is_dir():
                        return self._json(400, {"error": f"要导入的目录不存在:{src}"})
                    if awm.source_overlaps_workspace(root, src):
                        return self._json(400, {"error": "导入源与统一工作区重叠,拒绝扫描"})
                    return self._json(200, awm.import_scan_data(root, src.resolve()))
            except (ValueError, TypeError) as e:
                msg = str(e)
                return self._json(400, {"error": msg if any(
                    '\u4e00' <= ch <= '\u9fff' for ch in msg) else "参数不对"})
            except Exception as e:  # 不空响应:中文兜底,细节进服务端日志
                print(f"GUI GET {path} 失败:{type(e).__name__}: {e}",
                      file=sys.stderr, flush=True)
                return self._json(500, {"error": "操作失败,请重试;"
                                        "若反复出现,先看健康检查"})
            finally:
                if con is not None:
                    con.close()
            return self._json(404, {"error": "没有这个接口"})

        def do_POST(self):
            with _REQUEST_LOCK:
                return self._do_post()

        def _do_post(self):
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
            try:
                return self._post(path, body)
            except (ValueError, TypeError) as e:
                return self._json(400, {"error": str(e) or "参数不对"})
            except Exception as e:  # 不空响应:中文兜底,细节进服务端日志
                print(f"GUI POST {path} 失败:{type(e).__name__}: {e}",
                      file=sys.stderr, flush=True)
                return self._json(500, {"error": "操作失败,请重试;"
                                        "若反复出现,先看健康检查"})

        def _post(self, path, body):
            if path == "/api/storage/register":
                label = str(body.get("label") or "").strip()
                mount = str(body.get("path") or "").strip()
                if not label or not mount:
                    return self._json(400, {"error": "卷标和挂载路径都要填"})
                data = awm_ext.storage_register_data(root, label, mount)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/storage/config":
                def num(key, lo, hi):
                    v = float(body.get(key))
                    if not lo <= v <= hi:
                        raise ValueError(f"{key} 超出范围 {lo}–{hi}")
                    return v
                def names(key):
                    v = body.get(key) or []
                    if not isinstance(v, list) or len(v) > 50:
                        raise ValueError(f"{key} 须为项目名数组")
                    return [str(x).strip() for x in v if str(x).strip()]
                data = awm_ext.storage_auto_config_data(
                    root, idle_days=num("idle_days", 0, 3650),
                    min_size_mb=num("min_size_mb", 0, 102400),
                    projects=names("projects"),
                    exclude_projects=names("exclude_projects"),
                    pull_projects=names("pull_projects"),
                    max_batch_files=int(num("max_batch_files", 1, 10000)),
                    max_batch_gb=num("max_batch_gb", 0, 10000))
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/storage/run":
                data = awm_ext.storage_auto_run_data(
                    root, dry_run=bool(body.get("dry_run")))
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/storage/pause":
                data = awm_ext.storage_auto_pause_data(
                    root, paused=bool(body.get("paused", True)))
                return self._json(200, data)
            if path == "/api/storage/undo":
                data = awm_ext.storage_undo_data(root)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/space/trash":
                paths = body.get("paths") or []
                if not isinstance(paths, list) or len(paths) > 200:
                    return self._json(400, {"error": "paths 须为不超过 200 项的数组"})
                if body.get("confirm") is not True:
                    return self._json(400, {"error": "移到废纸篓须用户确认(confirm=true)"})
                data = awm_space.space_trash_data(root, paths, confirm=True)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/macos/launchd":
                interval = int(body.get("interval_minutes") or 60)
                data = awm_macos.launchd_template_data(
                    root, interval_minutes=interval)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/tags/auto":
                return self._json(200, awm_tags.tag_auto_data(root))
            if path == "/api/tags/add":
                data = awm_tags.tag_add_data(
                    root, str(body.get("file") or "")[:200],
                    str(body.get("tag") or "")[:40])
                return self._json(200, data)
            if path == "/api/tags/remove":
                data = awm_tags.tag_remove_data(
                    root, str(body.get("file") or "")[:200],
                    str(body.get("tag") or "")[:40])
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/tags/favorite":
                data = awm_tags.favorite_data(
                    root, str(body.get("file") or "")[:200],
                    bool(body.get("on", True)))
                return self._json(200, data)
            if path == "/api/personal/config":
                scopes = body.get("scopes") or []
                allowed = {"desktop", "downloads", "documents", "home"}
                if (not isinstance(scopes, list)
                        or not set(scopes) <= allowed):
                    return self._json(400, {
                        "error": "界面只开放桌面/下载/文稿/用户目录;"
                                 "整盘扫描须用命令行明确授权"})
                data = awm_personal.personal_config_data(
                    root, language=str(body.get("language") or "auto"),
                    scopes=scopes, auto=bool(body.get("auto")))
                return self._json(200, data)
            if path == "/api/personal/run":
                data = awm_personal.personal_run_data(root)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/personal/undo":
                data = awm_personal.personal_undo_data(root)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/snapshots/create":
                data = awm_snapshot.snapshot_create_data(
                    root, str(body.get("project") or ""),
                    str(body.get("label") or "")[:100])
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/snapshots/rollback":
                if body.get("confirm") is not True:
                    return self._json(400, {"error": "回滚须用户确认(confirm=true)"})
                data = awm_snapshot.snapshot_rollback_data(
                    root, str(body.get("project") or ""),
                    str(body.get("snapshot") or ""), confirm=True)
                return self._json(200 if data.get("ok") else 400, data)
            if path == "/api/snapshots/auto-config":
                projects = body.get("projects") or []
                if not isinstance(projects, list) or len(projects) > 50:
                    return self._json(400, {"error": "projects 须为项目名数组"})
                data = awm_snapshot.snapshot_auto_config_data(
                    root, enabled=bool(body.get("enabled")),
                    interval_hours=float(body.get("interval_hours") or 24),
                    projects=[str(x) for x in projects])
                return self._json(200, data)
            if path == "/api/snapshots/auto-run":
                data = awm_snapshot.snapshot_auto_run_data(root)
                return self._json(200 if data.get("ok") else 400, data)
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
    root = awm.canon_path(root)  # 入口规范化:resolve 形式统一(CI#29)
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
    # 守护模式:令牌经环境变量传入(AWM_GUI_TOKEN),日志不打印完整令牌,
    # 可打开地址由 awm service-status 在人类终端输出。
    env_token = os.environ.get("AWM_GUI_TOKEN", "").strip()
    try:
        server, token = create_server(root, port, token=env_token or None)
    except OSError as e:
        print(f"图形界面启动失败:端口 {port} 可能被占用({e})")
        print(f"下一步:换端口重试,如 awm gui {root} --port 8766")
        return 1
    url = f"http://127.0.0.1:{server.server_address[1]}/?token={token}"
    if env_token:
        print(f"图形界面已启动(只绑本机 127.0.0.1,端口 "
              f"{server.server_address[1]};令牌由守护管理,不打印到日志,"
              f"运行 awm service-status 看可打开地址)", flush=True)
    else:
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
    for _s in (sys.stdout, sys.stderr):  # Windows cp1252 中文 print 防崩
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        prog="gui.py", description="AI Workspace Manager 图形界面(本地 Web,只绑 127.0.0.1)")
    ap.add_argument("root", help="统一工作区根目录")
    ap.add_argument("--port", type=int, default=8765, help="本机端口,默认 8765")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args(argv)
    ok, reason = awm.require_human_confirmation(args.root, "gui", "打开图形界面(含批准接口)")
    if not ok:
        print(reason); return 2
    return serve(args.root, args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    sys.exit(main())
