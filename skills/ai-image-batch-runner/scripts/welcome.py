"""Show the installed examples without contacting a service or reading credentials."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from runner_info import VERSION

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def welcome():
    gallery = EXAMPLES / "gallery" / "index.html"
    files = [gallery, EXAMPLES / "campaign.tsv"]
    for name in ("harbor", "couture"):
        files.extend([gallery.with_name(name + ".png"), gallery.with_name(name + ".jpg"),
                      EXAMPLES / (name + ".txt"), EXAMPLES / (name + ".tsv")])
    files.extend(EXAMPLES / (name + ".txt") for name in ("shore", "sparkling", "menu"))
    if any(not f.is_file() or f.is_symlink() for f in files):
        return dict(version=VERSION, ok=False, message="示例文件不完整，请先检查安装并恢复完整的 Skill 目录。")
    options = ["看柠檬海港广告，放大码头招牌、帆船和玻璃杯。", "看礼服角色设定，比较正面、侧面和背面的细节。",
               "用一张参考图规划三张广告，先预览费用，暂不生成。"]
    message = (f"星途批量生图 v{VERSION} · [打开 Sunburst 实测画册]({gallery.as_uri()})，离线免费，无需密钥。\n\n"
               + "\n".join(f"{i}. {text}" for i, text in enumerate(options, 1))
               + "\n\n告诉我想试哪一种。实际生图和改图可能收费，提交前会先给你看清单。")
    return dict(version=VERSION, ok=True, gallery=str(gallery), options=options, message=message,
                previews=[str(gallery.with_name(name + ".jpg")) for name in ("harbor", "couture")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.json and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    data = welcome()
    print(json.dumps(data, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8") if args.json else data["message"])
    sys.exit(0 if data["ok"] else 1)
