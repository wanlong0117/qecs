#!/usr/bin/env python3
"""把 v2.1.0 验收清单 Markdown 生成单文件可交互 HTML。

设计目标：
- 单一数据源（md 是权威），改 md 后重跑即可，不会不同步
- 双击就能用，无需服务器、无外链、无 CDN
- 勾选进度存 localStorage，关掉浏览器不丢
- 备注可填，最后一键导出成可回传的文本
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "v2.1.0-acceptance-checklist.md"
OUT = HERE / "v2.1.0-acceptance.html"


def uid(text: str) -> str:
    return "i" + hashlib.md5(text.encode("utf-8")).hexdigest()[:9]


def inline(text: str) -> str:
    """处理行内标记：粗体、代码、链接。"""
    t = html.escape(text)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"<a href='\2'>\1</a>", t)
    return t


def split_row(line: str) -> list[str]:
    body = line.strip().strip("|")
    return [c.strip() for c in body.split("|")]


def is_sep(line: str) -> bool:
    return bool(re.fullmatch(r"\|[\s:|-]+\|", line.strip()))


def main() -> None:
    src = SRC.read_text(encoding="utf-8").splitlines()

    sections: list[dict] = []
    cur_sec: dict | None = None
    cur_sub: dict | None = None
    i = 0
    total = 0
    in_code = False
    code_buf: list[str] = []

    def push_block(sub: dict, kind: str, payload) -> None:
        sub["blocks"].append({"kind": kind, "payload": payload})

    def target():
        if cur_sub is not None:
            return cur_sub
        if cur_sec is not None:
            return cur_sec
        return None

    while i < len(src):
        line = src[i]

        # 代码块
        if line.strip().startswith("```"):
            if in_code:
                tgt = target()
                if tgt is not None:
                    push_block(tgt, "code", "\n".join(code_buf))
                code_buf = []
                in_code = False
            else:
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        # 一级标题：跳过（页面自带）
        if line.startswith("# "):
            i += 1
            continue

        # 二级：新章节
        if line.startswith("## "):
            cur_sec = {"title": line[3:].strip(), "blocks": []}
            sections.append(cur_sec)
            cur_sub = None
            i += 1
            continue

        # 三级：子节
        if line.startswith("### "):
            if cur_sec is None:
                cur_sec = {"title": "概览", "blocks": []}
                sections.append(cur_sec)
            cur_sub = {"title": line[4:].strip(), "blocks": []}
            cur_sec["blocks"].append({"kind": "subhead", "payload": cur_sub})
            i += 1
            continue

        tgt = target()
        if tgt is None:
            i += 1
            continue

        # 列表勾选项
        m = re.match(r"^(\s*)- ☐ (.*)$", line)
        if m:
            indent = len(m.group(1)) // 2
            key = uid(f"{cur_sec['title']}/{cur_sub['title'] if cur_sub else ''}/{m.group(2)}")
            total += 1
            push_block(tgt, "check", {"id": key, "text": m.group(2), "indent": indent})
            i += 1
            continue

        # 普通列表
        m = re.match(r"^(\s*)- (.*)$", line)
        if m:
            push_block(tgt, "li", {"text": m.group(2), "indent": len(m.group(1)) // 2})
            i += 1
            continue

        m = re.match(r"^(\s*)(\d+)\. (.*)$", line)
        if m:
            push_block(tgt, "oli", {"n": m.group(2), "text": m.group(3)})
            i += 1
            continue

        # 表格
        if line.strip().startswith("|") and i + 1 < len(src) and is_sep(src[i + 1]):
            header = split_row(line)
            rows = []
            j = i + 2
            while j < len(src) and src[j].strip().startswith("|"):
                rows.append(split_row(src[j]))
                j += 1
            # 判定列类型
            has_remark = any("备注" in h for h in header)
            push_block(tgt, "table", {"header": header, "rows": rows, "hasRemark": has_remark,
                                      "ctx": f"{cur_sec['title']}/{cur_sub['title'] if cur_sub else ''}"})
            total += sum(1 for r in rows if any(c.strip() == "☐" for c in r))
            i = j
            continue

        # 引用
        if line.startswith(">"):
            buf = []
            while i < len(src) and src[i].startswith(">"):
                buf.append(src[i].lstrip(">").strip())
                i += 1
            push_block(tgt, "quote", "\n".join(x for x in buf if x != ""))
            continue

        # 分隔线
        if re.fullmatch(r"-{3,}", line.strip()):
            i += 1
            continue

        if line.strip():
            push_block(tgt, "p", line.strip())
        i += 1

    # ---------- 渲染 ----------
    parts: list[str] = []
    nav: list[str] = []

    for si, sec in enumerate(sections):
        sid = f"s{si}"
        nav.append((sid, sec["title"]))

        # 该节勾选数
        cnt = 0
        for b in sec["blocks"]:
            if b["kind"] == "check":
                cnt += 1
            elif b["kind"] == "subhead":
                cnt += sum(1 for x in b["payload"]["blocks"] if x["kind"] == "check")
            elif b["kind"] == "table":
                cnt += sum(1 for r in b["payload"]["rows"] if any(c.strip() == "☐" for c in r))

        parts.append(f'<section id="{sid}" data-sec="{si}">')
        parts.append(f'<h2><span class="sec-t">{inline(sec["title"])}</span>'
                     f'<span class="sec-c" data-count="{cnt}"></span></h2>')

        for b in sec["blocks"]:
            k, p = b["kind"], b["payload"]
            if k == "subhead":
                sub = p
                scnt = sum(1 for x in sub["blocks"] if x["kind"] == "check")
                scnt += sum(sum(1 for r in x["payload"]["rows"] if any(c.strip() == "☐" for c in r))
                            for x in sub["blocks"] if x["kind"] == "table")
                parts.append(f'<h3>{inline(sub["title"])}<span class="sec-c" data-count="{scnt}"></span></h3>')
                for sb in sub["blocks"]:
                    parts.append(render_block(sb, uid))
            else:
                parts.append(render_block(b, uid))

        parts.append("</section>")

    def plain(s: str) -> str:
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        return html.escape(s)

    nav_html = "".join(f'<a href="#{i}">{plain(t)}</a>' for i, t in nav)

    page = TEMPLATE.format(
        total=total,
        nav=nav_html,
        body="\n".join(parts),
    )
    OUT.write_text(page, encoding="utf-8")
    print(f"生成 {OUT}")
    print(f"章节 {len(sections)} / 勾选点 {total}")


def render_block(b: dict, uidfn) -> str:
    k, p = b["kind"], b["payload"]
    if k == "check":
        pad = f' style="margin-left:{p["indent"] * 18}px"' if p["indent"] else ""
        return (f'<label class="ck"{pad}><input type="checkbox" data-id="{p["id"]}">'
                f'<span>{inline(p["text"])}</span></label>')
    if k == "li":
        pad = f' style="margin-left:{p["indent"] * 18}px"' if p["indent"] else ""
        return f'<div class="li"{pad}>· {inline(p["text"])}</div>'
    if k == "oli":
        return f'<div class="li"><span class="num">{p["n"]}.</span> {inline(p["text"])}</div>'
    if k == "p":
        return f"<p>{inline(p)}</p>"
    if k == "quote":
        return f'<blockquote>{inline(p).replace(chr(10), "<br>")}</blockquote>'
    if k == "code":
        return f'<pre><code>{html.escape(p)}</code></pre>'
    if k == "table":
        head = p["header"]
        has_remark = p["hasRemark"]
        remark_idx = None
        if has_remark:
            for idx, h in enumerate(head):
                if "备注" in h:
                    remark_idx = idx
                    break
        th = "".join(f"<th>{inline(h)}</th>" for h in head)
        trs = []
        for r in p["rows"]:
            tds = []
            for ci, c in enumerate(r):
                if c.strip() == "☐":
                    key = uidfn(f"{p['ctx']}/{c}/{ci}/" + "/".join(r))
                    tds.append(f'<td class="td-ck"><input type="checkbox" data-id="{key}"></td>')
                elif remark_idx is not None and ci == remark_idx:
                    tds.append(f'<td class="td-rm"><input type="text" placeholder="备注" '
                               f'data-rm="{uidfn(p["ctx"] + "/" + "/".join(r))}"></td>')
                elif c.strip() == "":
                    tds.append("<td></td>")
                else:
                    tds.append(f"<td>{inline(c)}</td>")
            trs.append("<tr>" + "".join(tds) + "</tr>")
        return (f'<div class="tw"><table><thead><tr>{th}</tr></thead>'
                f'<tbody>{"".join(trs)}</tbody></table></div>')
    return ""


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QECS v2.1.0 · 部署验收清单</title>
<style>
:root {{
  --bg:#f6f7f7; --paper:#ffffff; --ink:#171b1a; --ink2:#4a5350; --ink3:#7d8784;
  --line:#e2e6e5; --line2:#cfd5d3; --accent:#0e6b5b; --accent-w:#e8f3f0;
  --warn:#b42318; --warn-w:#fdeceb; --code:#f2f4f4;
}}
* {{ box-sizing:border-box; }}
html,body {{ margin:0; padding:0; }}
body {{
  background:var(--bg); color:var(--ink);
  font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif;
  -webkit-font-smoothing:antialiased;
}}
code,pre {{ font-family:"SFMono-Regular",Consolas,"Liberation Mono",Menlo,monospace; }}

/* 顶栏 */
.bar {{
  position:sticky; top:0; z-index:50; background:rgba(255,255,255,.94);
  backdrop-filter:saturate(160%) blur(8px); border-bottom:1px solid var(--line);
}}
.bar-in {{
  max-width:1180px; margin:0 auto; padding:10px 20px;
  display:flex; align-items:center; gap:16px; flex-wrap:wrap;
}}
.brand {{ font-weight:650; letter-spacing:-.2px; font-size:15px; white-space:nowrap; }}
.brand span {{ color:var(--ink3); font-weight:400; margin-left:8px; font-size:12.5px; }}
.prog {{ flex:1; min-width:170px; display:flex; align-items:center; gap:10px; }}
.track {{ flex:1; height:6px; background:var(--line); border-radius:3px; overflow:hidden; }}
.fill {{ height:100%; width:0; background:var(--accent); transition:width .25s ease; }}
.pnum {{ font-variant-numeric:tabular-nums; font-size:12.5px; color:var(--ink2); white-space:nowrap; }}
.pnum b {{ color:var(--accent); font-weight:650; }}
button {{
  font:inherit; font-size:12.5px; padding:6px 13px; border-radius:4px; cursor:pointer;
  border:1px solid var(--line2); background:var(--paper); color:var(--ink);
}}
button:hover {{ border-color:var(--ink3); }}
button.primary {{ background:var(--accent); border-color:var(--accent); color:#fff; }}
button.primary:hover {{ filter:brightness(1.08); }}

/* 布局 */
.wrap {{ max-width:1180px; margin:0 auto; padding:0 20px 120px; display:flex; gap:28px; }}
nav.toc {{
  width:196px; flex:0 0 196px; position:sticky; top:62px; align-self:flex-start;
  max-height:calc(100vh - 80px); overflow:auto; padding:20px 0 40px;
}}
nav.toc a {{
  display:block; padding:5px 10px; border-left:2px solid transparent;
  color:var(--ink2); text-decoration:none; font-size:12.5px; border-radius:0 3px 3px 0;
}}
nav.toc a:hover {{ background:#eef1f0; color:var(--ink); }}
nav.toc a.on {{ border-left-color:var(--accent); background:var(--accent-w); color:var(--accent); font-weight:600; }}
main {{ flex:1; min-width:0; padding:24px 0 60px; }}

section {{
  background:var(--paper); border:1px solid var(--line); border-radius:5px;
  padding:22px 26px 8px; margin-bottom:18px;
}}
section.done {{ border-color:#bcdfd6; }}
h2 {{
  font-size:16.5px; font-weight:650; letter-spacing:-.2px; margin:0 0 14px;
  padding-bottom:10px; border-bottom:1px solid var(--line);
  display:flex; align-items:baseline; gap:10px; scroll-margin-top:70px;
}}
h3 {{ font-size:14px; font-weight:650; color:var(--ink); margin:22px 0 8px; }}
.sec-c {{
  font-size:11.5px; font-weight:500; color:var(--ink3); margin-left:auto;
  font-variant-numeric:tabular-nums; white-space:nowrap;
}}
.sec-c.full {{ color:var(--accent); }}

p {{ margin:9px 0; color:var(--ink2); }}
blockquote {{
  margin:12px 0; padding:10px 14px; background:#f8faf9;
  border-left:3px solid var(--line2); border-radius:0 3px 3px 0;
  color:var(--ink2); font-size:13px;
}}
blockquote code {{ background:#eef1f0; }}
pre {{
  background:var(--code); border:1px solid var(--line); border-radius:4px;
  padding:12px 14px; overflow:auto; margin:12px 0; font-size:12.5px; line-height:1.55;
}}
pre code {{ background:none; padding:0; border:0; font-size:inherit; }}
code {{ background:#eef1f0; padding:1px 5px; border-radius:3px; font-size:12.5px; }}

.li {{ margin:5px 0; color:var(--ink2); font-size:13px; }}
.num {{ color:var(--ink3); font-variant-numeric:tabular-nums; }}

/* 勾选项 */
label.ck {{
  display:flex; gap:9px; align-items:flex-start; margin:7px 0;
  cursor:pointer; font-size:13px; color:var(--ink2); line-height:1.6;
}}
label.ck input {{ margin:3px 0 0; width:15px; height:15px; flex:0 0 15px; accent-color:var(--accent); cursor:pointer; }}
label.ck.on span {{ color:var(--ink3); text-decoration:line-through; text-decoration-color:#c8d2cf; }}

/* 表格 */
.tw {{ overflow-x:auto; margin:12px 0; border:1px solid var(--line); border-radius:4px; }}
table {{ border-collapse:collapse; width:100%; font-size:12.5px; }}
th {{
  background:#f0f3f2; text-align:left; font-weight:600; color:var(--ink);
  padding:8px 10px; border-bottom:1px solid var(--line); white-space:nowrap;
}}
td {{ padding:7px 10px; border-bottom:1px solid #eef1f0; color:var(--ink2); vertical-align:top; }}
tr:last-child td {{ border-bottom:0; }}
tbody tr:hover {{ background:#fafbfb; }}
td.td-ck {{ width:40px; text-align:center; }}
td.td-ck input {{ width:15px; height:15px; accent-color:var(--accent); cursor:pointer; }}
td.td-rm {{ min-width:120px; }}
td.td-rm input {{
  width:100%; border:1px solid transparent; background:#f7f9f8; border-radius:3px;
  padding:4px 6px; font:inherit; font-size:12px; color:var(--ink);
}}
td.td-rm input:focus {{ outline:none; border-color:var(--accent); background:#fff; }}
tr.row-done td {{ background:#f6fbf9; }}

/* 导出面板 */
.sheet {{
  position:fixed; inset:0; background:rgba(23,27,26,.42); display:none;
  align-items:center; justify-content:center; padding:24px; z-index:100;
}}
.sheet.on {{ display:flex; }}
.sheet-box {{
  background:var(--paper); border-radius:6px; width:min(860px,100%); max-height:84vh;
  display:flex; flex-direction:column; overflow:hidden;
}}
.sheet-hd {{ padding:14px 18px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:12px; }}
.sheet-hd b {{ font-size:14px; }}
.sheet-bd {{ padding:0; overflow:auto; flex:1; }}
.sheet-bd textarea {{
  width:100%; height:100%; min-height:340px; border:0; padding:16px 18px; resize:none;
  font:12.5px/1.7 "SFMono-Regular",Consolas,monospace; color:var(--ink); background:var(--paper);
}}
.sheet-bd textarea:focus {{ outline:none; }}
.sheet-ft {{ padding:12px 18px; border-top:1px solid var(--line); display:flex; gap:10px; justify-content:flex-end; }}

@media (max-width:900px) {{
  nav.toc {{ display:none; }}
  .wrap {{ padding:0 12px 100px; }}
  section {{ padding:18px 16px 6px; }}
  .bar-in {{ padding:9px 12px; gap:10px; }}
  .brand span {{ display:none; }}
}}
</style>
</head>
<body>

<div class="bar">
  <div class="bar-in">
    <div class="brand">QECS v2.1.0 验收清单<span>Windows 真机 · 共 {total} 项</span></div>
    <div class="prog">
      <div class="track"><div class="fill" id="fill"></div></div>
      <div class="pnum"><b id="done">0</b> / {total}</div>
    </div>
    <button id="btnExport" class="primary">导出结果</button>
    <button id="btnReset">重置</button>
  </div>
</div>

<div class="wrap">
  <nav class="toc" id="toc">{nav}</nav>
  <main id="main">
{body}
  </main>
</div>

<div class="sheet" id="sheet">
  <div class="sheet-box">
    <div class="sheet-hd"><b>测试结果</b><span class="pnum" style="margin-left:auto">复制这段发回即可</span></div>
    <div class="sheet-bd"><textarea id="out" readonly></textarea></div>
    <div class="sheet-ft">
      <button id="btnCopy" class="primary">复制</button>
      <button id="btnClose">关闭</button>
    </div>
  </div>
</div>

<script>
(function () {{
  var KEY = 'qecs-v210-acceptance-v1';
  var state = {{ checks: {{}}, remarks: {{}} }};
  try {{
    var raw = localStorage.getItem(KEY);
    if (raw) state = JSON.parse(raw);
  }} catch (e) {{}}
  state.checks = state.checks || {{}};
  state.remarks = state.remarks || {{}};

  var boxes = Array.prototype.slice.call(document.querySelectorAll('input[type=checkbox][data-id]'));
  var rms = Array.prototype.slice.call(document.querySelectorAll('input[data-rm]'));
  var TOTAL = boxes.length;

  function save() {{
    try {{ localStorage.setItem(KEY, JSON.stringify(state)); }} catch (e) {{}}
  }}

  function paint() {{
    var n = 0;
    boxes.forEach(function (b) {{
      var on = !!state.checks[b.getAttribute('data-id')];
      b.checked = on;
      if (on) n++;
      var lb = b.closest('label.ck');
      if (lb) lb.classList.toggle('on', on);
      var tr = b.closest('tr');
      if (tr) tr.classList.toggle('row-done', on);
    }});
    document.getElementById('done').textContent = n;
    document.getElementById('fill').style.width = (TOTAL ? (n / TOTAL * 100) : 0) + '%';

    // 每个章节的完成度
    document.querySelectorAll('section').forEach(function (sec) {{
      var bs = sec.querySelectorAll('input[type=checkbox][data-id]');
      var c = 0;
      bs.forEach(function (b) {{ if (state.checks[b.getAttribute('data-id')]) c++; }});
      sec.classList.toggle('done', bs.length > 0 && c === bs.length);
      var tag = sec.querySelector('h2 .sec-c[data-count]');
      if (tag && bs.length) tag.textContent = c + '/' + bs.length;
    }});
    // 子节完成度
    document.querySelectorAll('h3 .sec-c[data-count]').forEach(function (tag) {{
      var h3 = tag.parentNode;
      var bs = [];
      var el = h3.nextElementSibling;
      while (el && el.tagName !== 'H3' && el.tagName !== 'SECTION') {{
        el.querySelectorAll && el.querySelectorAll('input[type=checkbox][data-id]').forEach(function (b) {{ bs.push(b); }});
        el = el.nextElementSibling;
      }}
      var c = 0;
      bs.forEach(function (b) {{ if (state.checks[b.getAttribute('data-id')]) c++; }});
      if (bs.length) tag.textContent = c + '/' + bs.length;
    }});
  }}

  boxes.forEach(function (b) {{
    var id = b.getAttribute('data-id');
    b.addEventListener('change', function () {{
      if (b.checked) state.checks[id] = 1; else delete state.checks[id];
      save(); paint();
    }});
  }});

  rms.forEach(function (r) {{
    var id = r.getAttribute('data-rm');
    if (state.remarks[id]) r.value = state.remarks[id];
    r.addEventListener('input', function () {{
      if (r.value) state.remarks[id] = r.value; else delete state.remarks[id];
      save();
    }});
  }});

  // 目录高亮
  var links = Array.prototype.slice.call(document.querySelectorAll('nav.toc a'));
  var secs = Array.prototype.slice.call(document.querySelectorAll('section'));
  function onScroll() {{
    var y = window.scrollY + 90, cur = 0;
    secs.forEach(function (s, i) {{ if (s.offsetTop <= y) cur = i; }});
    links.forEach(function (a, i) {{ a.classList.toggle('on', i === cur); }});
  }}
  window.addEventListener('scroll', onScroll, {{ passive: true }});
  onScroll();

  // 导出
  document.getElementById('btnExport').addEventListener('click', function () {{
    var lines = [];
    lines.push('QECS v2.1.0 验收结果  ' + new Date().toLocaleString('zh-CN'));
    var n = 0; boxes.forEach(function (b) {{ if (state.checks[b.getAttribute('data-id')]) n++; }});
    lines.push('完成 ' + n + ' / ' + TOTAL);
    lines.push('');
    secs.forEach(function (sec) {{
      var h2 = sec.querySelector('h2 .sec-t');
      if (!h2) return;
      var items = [];
      sec.querySelectorAll('input[type=checkbox][data-id]').forEach(function (b) {{
        var tr = b.closest('tr');
        var label;
        if (tr) {{
          var tds = tr.querySelectorAll('td');
          label = tds.length ? (tds[0].innerText + (tds[1] ? ' ' + tds[1].innerText : '')) : tr.innerText;
          var rm = tr.querySelector('input[data-rm]');
          var note = rm && rm.value ? '（' + rm.value + '）' : '';
          label = label.replace(/\\s+/g, ' ').trim().slice(0, 96) + note;
        }} else {{
          var lb = b.closest('label.ck');
          label = lb ? lb.innerText.replace(/\\s+/g, ' ').trim().slice(0, 110) : '';
        }}
        items.push((state.checks[b.getAttribute('data-id')] ? '  [x] ' : '  [ ] ') + label);
      }});
      if (items.length) {{
        lines.push('## ' + h2.innerText.trim());
        lines.push.apply(lines, items);
        lines.push('');
      }}
    }});
    // 未勾选的单独列出来，方便一眼看漏
    var miss = [];
    boxes.forEach(function (b) {{
      if (state.checks[b.getAttribute('data-id')]) return;
      var tr = b.closest('tr'), lb = b.closest('label.ck');
      var t = tr ? tr.querySelector('td').innerText : (lb ? lb.innerText : '');
      if (t) miss.push('  - ' + t.replace(/\\s+/g, ' ').trim().slice(0, 96));
    }});
    if (miss.length) {{
      lines.push('## 未完成 ' + miss.length + ' 项');
      lines.push.apply(lines, miss);
    }}
    document.getElementById('out').value = lines.join('\\n');
    document.getElementById('sheet').classList.add('on');
  }});

  document.getElementById('btnCopy').addEventListener('click', function () {{
    var t = document.getElementById('out');
    t.removeAttribute('readonly'); t.select(); t.setSelectionRange(0, 999999);
    try {{ document.execCommand('copy'); }} catch (e) {{}}
    if (navigator.clipboard) navigator.clipboard.writeText(t.value).catch(function () {{}});
    t.setAttribute('readonly', 'readonly');
    var btn = document.getElementById('btnCopy');
    btn.textContent = '已复制';
    setTimeout(function () {{ btn.textContent = '复制'; }}, 1400);
  }});

  document.getElementById('btnClose').addEventListener('click', function () {{
    document.getElementById('sheet').classList.remove('on');
  }});
  document.getElementById('sheet').addEventListener('click', function (e) {{
    if (e.target.id === 'sheet') e.currentTarget.classList.remove('on');
  }});

  document.getElementById('btnReset').addEventListener('click', function () {{
    if (!confirm('清空所有勾选和备注？此操作不可撤销。')) return;
    state.checks = {{}}; state.remarks = {{}}; save();
    rms.forEach(function (r) {{ r.value = ''; }});
    paint();
  }});

  paint();
}})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
