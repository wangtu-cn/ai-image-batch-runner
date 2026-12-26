"""Local, disposable view of validated results. The journal remains authoritative."""
from __future__ import annotations

from pathlib import Path
import sys
from urllib.parse import quote
import uuid

from batch_state import check_path, write_atomic

HEADER = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>星途 AI · 本批图片</title>
<style>
*{box-sizing:border-box}body{max-width:1220px;margin:auto;padding:24px clamp(16px,4vw,48px);
background:#f7f6f1;color:#18352e;font:16px/1.65 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header,figcaption{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
header{border-bottom:1px solid #becdc5;padding-bottom:12px}h1{font-size:clamp(25px,4vw,39px);line-height:1.3;margin:25px 0 6px}
p,small{margin:0;color:#546861;font-size:14px}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:24px;margin-top:22px}
figure{margin:0;min-width:0}a{display:block;color:inherit}img,aside{display:block;width:100%;
height:clamp(220px,38vw,490px);object-fit:contain;background:#eaece7;border-radius:4px}
aside{display:grid;place-content:center;text-align:center;color:#597168}
aside.issue{color:#973c23;background:#f2e8e1}
figcaption{padding:8px 0}footer{border-top:1px solid #becdc5;margin-top:14px;padding:14px 0}
</style><header><strong>星途 AI　/　批量生图</strong><small>本地审看</small></header>"""

# Reload only the local document. A closed runner must not leave a perpetual refresh loop.
REFRESH = """<script>
if (Date.now()-Date.parse(document.lastModified)<600000) setTimeout(()=>location.reload(), 2000);
else document.querySelector("footer").textContent="页面较久未更新，请核对本地任务记录。";
</script>"""


def card(index, row, root):
    if row["ok"] and row["stage"] in ("complete", "skipped"):
        # File URLs are relative to this batch. Never embed request data or response URLs.
        ref = "./" + quote(Path(row["output"]).relative_to(root).as_posix())
        image = f'<a href="{ref}" target="_blank" rel="noopener"><img loading="lazy" src="{ref}" alt="第 {index} 张"></a>'
        status = "已跳过 · 本地已有" if row.get("skipped") else f'已保存 · 本批第 {row["ready_seconds"]:.1f} 秒'
    else:
        label = ("未提交" if row.get("not_submitted") else
                 "任务失败" if row.get("job_status") == "failed" else "待核对原单")
        image = f'<aside class="issue">{label}</aside>'
        status = "请查阅本批报告"
    return f'<figure>{image}<figcaption><strong>第 {index:02} 张</strong><small>{status}</small></figcaption></figure>'


class ProgressPage:
    def __init__(self, root, items):
        self.path = root / f"progress-{uuid.uuid4().hex}.html"
        self.indices = {str(item.output): item.index for item in items}
        self.cards = {}
        self.failed = False
        self.completed = self.skipped = 0
        self.publish()
        if not self.failed:
            print(f"[progress-page] {self.path}", file=sys.stderr, flush=True)

    def update(self, row):
        if self.failed:
            return
        index = self.indices[row["output"]]
        self.cards[index] = card(index, row, self.path.parent)
        if row.get("skipped"):
            self.skipped += 1
        elif row["ok"]:
            self.completed += 1
        self.publish()

    def publish(self):
        total = len(self.indices)
        left = total - len(self.cards)
        issues = len(self.cards) - self.completed - self.skipped
        heading = f"已保存 {self.completed} 张" if left else "本批处理结束"
        note = "每 2 秒刷新本地页面，点击图片查看原图。" if left else "点击图片查看原图。选用前请核对画面内容。"
        summary = (f'<h1>{heading}</h1><p>共 {total} 张　·　已保存 {self.completed}　·　'
                   f'本地跳过 {self.skipped}　·　需查看 {issues}　·　等待结果 {left}</p>')
        # Keep the first arrivals in place as later files finish out of order.
        html = HEADER + summary + '<main>' + ''.join(self.cards.values()) + '</main>'
        html += f'<footer><small>{note}</small></footer>' + (REFRESH if left else '') + '</html>'
        try:
            check_path(self.path.parent, self.path)
            write_atomic(self.path, html.encode("utf-8"), force=bool(self.cards))
        except (OSError, RuntimeError):
            # Display failure must not discard successful files or create a new order.
            self.failed = True
            print("[progress-page] Cannot update local page. Check individual outputs and final report.",
                  file=sys.stderr, flush=True)
