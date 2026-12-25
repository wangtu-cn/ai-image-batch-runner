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
    folder = gallery.parent
    names = ("07-harbor", "03-orbit", "02-tea", "01-tide", "05-campaign",
             "04-return", "06-atlas", "08-couture")
    garment = ("09-flatlay", "10-hanging", "11-model")
    names += garment
    reference = folder / "tartan-dress.webp"
    manifest = folder / "garment.tsv"
    previews = [folder / "previews" / (name + ".jpg") for name in names]
    files = [gallery, reference, manifest, *previews, folder / "generate.tsv", folder / "landscape.tsv",
             EXAMPLES / "campaign.tsv", folder / "harbor.jpg"]
    files.extend(folder / "prompts" / (name + ".txt") for name in names)
    files.extend(EXAMPLES / (name + ".txt") for name in ("shore", "sparkling", "menu"))
    if any(not f.is_file() or f.is_symlink() for f in files):
        return dict(version=VERSION, ok=False, message="示例文件不完整，请先检查安装并恢复完整的 Skill 目录。")
    options = ["商业广告 · 逛柠檬海港，对照香水原片和四种布光。",
               "人物分镜 · 从发射场到《归途》，看同一位工程师的三个镜头和独立礼服设定稿。",
               "中文图文 · 看《春山有信》的竖排字和《可可的一生》的六幅工艺图。"]
    featured = dict(title="同一条格纹裙，三种拍法", reference=str(reference),
                    works=list(garment), manifest=str(manifest))
    message = (f"星途批量生图 v{VERSION} · [打开 Sunburst 实测画册]({gallery.as_uri()})\n"
               + "首屏看格纹裙的平铺、挂拍和模特上身，可切换领口和腰结细节。\n11 张作品可离线浏览、复制提示词，无需密钥。高清原图另见 Sunburst-Max-11.zip。\n\n"
               + "\n".join(f"{i}. {text}" for i, text in enumerate(options, 1))
               + "\n\n想试自己的产品，可以先免费预览清单和费用。实际生图与改图可能收费。")
    return dict(version=VERSION, ok=True, gallery=str(gallery), options=options, message=message,
                featured=featured, previews=[str(p) for p in previews[:3]], hd_pack="Sunburst-Max-11.zip",
                works={p.stem: str(p) for p in previews})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.json and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    data = welcome()
    print(json.dumps(data, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8") if args.json else data["message"])
    sys.exit(0 if data["ok"] else 1)
