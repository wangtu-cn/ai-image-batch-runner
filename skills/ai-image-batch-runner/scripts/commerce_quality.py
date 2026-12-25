"""Offline framing estimates. They do not identify a product or approve a shot."""
from __future__ import annotations

import io
from statistics import median

try:
    from PIL import Image, ImageChops, ImageStat
except (ImportError, OSError):
    Image = None

DEFAULTS = {"flatlay": 10, "hanging": 5, "model": 5}
SIDES = {"left": "左", "right": "右", "top": "上", "bottom": "下"}


def target(view, override=None):
    if override is None:
        return DEFAULTS.get(view)
    if view not in DEFAULTS or type(override) is not int or not 0 <= override <= 40:
        raise ValueError("服装四边留白可设为 0 到 40 的整数百分比，换景沿用本机构图。")
    return override


def direction(view, margin):
    subject = {"flatlay": "衣物最外沿和完整下摆", "hanging": "衣架、挂钩和完整衣物",
               "model": "人物头顶、发梢到鞋底及完整衣物"}[view]
    return (f"完整呈现{subject}，上下左右分别留出画面对应边长至少 {margin}% 的干净背景。"
            "空间不够时拉远镜头，等比缩小并居中，不裁边、不挤压、不画边框。")


def summarize(view, margin, width, height, bounds):
    """Use exclusive right and bottom coordinates on the measurement grid."""
    l, t, r, b = bounds
    ratios = dict(left=l/width, right=(width-r)/width, top=t/height, bottom=(height-b)/height)
    touching = [k for k, v in ratios.items() if v <= .005]
    short = [k for k, v in ratios.items() if v < margin/100 and k not in touching]
    w, h = (r-l)/width, (b-t)/height
    warnings = []
    if touching:
        warnings.append("、".join(SIDES[k] for k in touching) + "侧贴边，可能被裁切")
    if short:
        warnings.append("、".join(SIDES[k] for k in short) + f"侧留白低于 {margin}%")
    if max(w, h) < .45:
        warnings.append("主体偏小，请核对缩略图可读性")
    label = {"model": "全身轮廓", "hanging": "含衣架轮廓", "flatlay": "平铺轮廓"}[view]
    detail = "　".join(f"{SIDES[k]} {v*100:.1f}%" for k, v in ratios.items())
    return dict(status="warning" if warnings else "estimated", method="contrast", target_pct=margin,
                margins_pct={k: round(v*100, 2) for k, v in ratios.items()},
                touching=touching, short=short, width_pct=round(w*100, 2), height_pct=round(h*100, 2),
                summary="。".join(warnings) or "未发现明显贴边，仍需看图确认",
                detail=f"{label}估计占宽 {w*100:.1f}%、占高 {h*100:.1f}% · 参考留白 {margin}%\n{detail}")


def manual(reason, margin):
    return dict(status="manual", method="unknown", target_pct=margin, margins_pct=None,
                summary="请人工核对构图", detail=f"{reason}。四边参考留白 {margin}%。")


def mask_bounds(mask):
    # Row/column means ignore isolated speckles, while retaining narrow straps and shoes.
    w, h = mask.size
    def limits(size):
        values = mask.resize(size, Image.Resampling.BOX).point(lambda v: 255 if v >= 2 else 0)
        return values.getbbox()
    x, y = limits((w, 1)), limits((1, h))
    return (x[0], y[1], x[2], y[3]) if x and y else None


def estimate(image, view, margin):
    image.thumbnail((960, 960), Image.Resampling.BOX)
    w, h = image.size
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] < 250:
            return manual("含透明区域，背景对比不可靠", margin)
    rgb = image.convert("RGB")
    side = max(2, min(w, h)//25)
    corners = [ImageStat.Stat(rgb.crop((x, y, x+side, y+side))) for x in (0, w-side) for y in (0, h-side)]
    color = tuple(int(median(v)) for v in zip(*(c.median for c in corners)))
    if any(max(c.stddev) > 16 or max(abs(a-b) for a, b in zip(color, c.median)) > 28 for c in corners):
        return manual("背景复杂或轮廓延伸至角落", margin)
    red, green, blue = ImageChops.difference(rgb, Image.new("RGB", rgb.size, color)).split()
    contrast = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    bounds = []
    for threshold in (36, 64):
        mask = contrast.point(lambda v: 255 if v >= threshold else 0)
        coverage = mask.histogram()[255] / (w*h)
        box = mask_bounds(mask)
        if not box or not .015 <= coverage <= .90:
            return manual("未识别到稳定的主体轮廓", margin)
        bounds.append(box)
    # A pale garment can disappear into a pale background while its print remains.
    # Look for broad areas of lower contrast outside the detected silhouette.
    faint = contrast.point(lambda v: 255 if v >= 14 else 0)
    l, t, r, b = bounds[0]
    for gap, strip in ((l, (0, 0, 2, h)), (t, (0, 0, w, 2)),
                       (w-r, (w-2, 0, w, h)), (h-b, (0, h-2, w, h))):
        if gap > 2 and ImageStat.Stat(faint.crop(strip)).mean[0] > 25:
            return manual("外围存在浅色轮廓或背景渐变，可能贴边", margin)
    if any(abs(a-b) > n*.06 for a, b, n in zip(*bounds, (w, h, w, h))):
        return manual("阴影或低对比区域影响了边缘判断", margin)
    return summarize(view, margin, w, h, bounds[0])


def measure(raw, view, margin, placement=None):
    if view == "scene":
        x, y, width = placement["layouts"][0]
        return dict(status="layout", method="placement", width_pct=width, margins_pct=None,
                    summary="按本机合成位置核对",
                    detail=f"主体占宽 {width:g}% · 水平中心 {x:g}% · 底边 {y:g}%。请核对落点、轮廓与字标。")
    if Image is None or not hasattr(Image, "Resampling"):
        return manual("当前 Python 缺少可用的 Pillow（需 9.1 或以上）", margin)
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG"]) as im:
            if min(im.size) < 64 or im.width*im.height > 50_000_000 or max(im.size) > 16384:
                return manual("图片尺寸超出检测范围", margin)
            if getattr(im, "is_animated", False) or im.getexif().get(274, 1) != 1:
                return manual("存在多帧或方向标记", margin)
            return estimate(im, view, margin)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return manual("本机未能解码成片", margin)
