"""Show the installed examples without contacting a service or reading credentials."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from runner_info import VERSION
import promo

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def welcome():
    gallery = EXAMPLES / "gallery" / "index.html"
    folder = gallery.parent
    names = ("07-harbor", "03-orbit", "02-tea", "01-tide", "05-campaign",
             "04-return", "06-atlas", "08-couture")
    garment = promo.APPAREL.works
    names += garment
    reference = folder / "tartan-dress.webp"
    manifest = folder / "garment.tsv"
    previews = [folder / "previews" / (name + ".jpg") for name in names]
    film = EXAMPLES / "promo"
    files = [film / "index.html", film / "shots.js",
             *(film / shot.thumbnail for shot in promo.SHOTS),
             *(film / (shot.source + ".txt") for shot in promo.SHOTS),
             gallery, reference, manifest, *previews, folder / "generate.tsv", folder / "landscape.tsv",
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
    message = (f"[打开宣传片 12 镜]({(film / 'index.html').as_uri()}) · 选一张，复制同款指令，或换成你的商品。\n"
               + f"星途批量生图 v{VERSION} · [打开 Sunburst 实测画册]({gallery.as_uri()})\n"
               + "首屏看格纹裙的平铺、挂拍和模特上身，可切换领口和腰结细节。\n11 张作品可离线浏览、复制提示词，无需密钥。高清原图另见 Sunburst-Max-11.zip。\n\n"
               + "\n".join(f"{i}. {text}" for i, text in enumerate(options, 1))
               + "\n\n想试自己的产品，可以先免费预览清单和费用。实际生图与改图可能收费。")
    return dict(version=VERSION, ok=True, gallery=str(gallery), options=options, message=message,
                promo=str(film / "index.html"),
                featured=featured, previews=[str(p) for p in previews[:3]], hd_pack="Sunburst-Max-11.zip",
                works={p.stem: str(p) for p in previews})


def promo_details(name):
    case = promo.lookup(name)
    if isinstance(case, promo.Edit):
        paths = [EXAMPLES / "gallery" / "previews" / (work + ".jpg") for work in case.works]
        data = dict(title=case.title, category=case.category, operation="edit", requires_image=True,
                    scenes=list(case.scenes), scene_count=len(case.scenes),
                    model=promo.SUNBURST, quality=promo.QUALITY, size=case.size)
        message = (f"{case.title} · 商品改图 · {len(case.scenes)} 个场景，{len(paths)} 张{case.category}。\n"
                   f"{'、'.join(case.scenes)}。\n"
                   f"制作时需自备 1 张有权上传的商品原图。默认 Sunburst {promo.QUALITY} · {case.size}。\n"
                   "仅查看案例，未上传、未提交。\n案例预览\n" + "\n".join(map(str, paths)))
    else:
        paths = [promo.ROOT / case.thumbnail]
        data = dict(**case.card(), operation="generate", requires_image=False, scene_count=1)
        message = (f"第 {case.id} 镜《{case.title}》 · 文生图 1 张，无需原图 · Sunburst {promo.QUALITY} · "
                   f"{case.size} · 仅查看，未提交。\n" + data["prompt"])
    if any(path.is_symlink() or not path.is_file() for path in paths):
        raise ValueError("缺少案例预览图，请先检查安装包。")
    previews = [str(path.resolve(strict=True)) for path in paths]
    data.update(ok=True, count=len(previews), preview=previews[0], previews=previews, message=message)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--promo", action="append", help="Look up one film shot (01–12), 香水四格 or 服装三拍 offline")
    args = parser.parse_args()
    if not args.json and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.promo is not None:
        try:
            if len(args.promo) != 1:
                raise ValueError("一次只能查看一个宣传片案例。")
            data = promo_details(args.promo[0])
        except (ValueError, OSError) as exc:
            data = dict(ok=False, message=str(exc))
    else:
        data = welcome()
    print(json.dumps(data, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8") if args.json else data["message"])
    sys.exit(0 if data["ok"] else 1)
