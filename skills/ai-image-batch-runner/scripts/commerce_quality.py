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


def direction(view, margin, previous=None):
    # The capture target has extra space for downstream cropping. Keep the
    # merchant's actual acceptance threshold separate (including explicit 0).
    subject, inset = {
        "flatlay": ("垂直俯拍，含两侧最外沿和全部原有细节的完整衣物", 15),
        "hanging": ("正面远拍，从挂钩最高点到衣物最低端的衣架和衣物", 11),
        "model": ("全身远景，从头顶发丝到双鞋鞋底的成年模特", 14),
    }[view]
    edges = [SIDES[k] for k in SIDES if previous and
             (k in previous.get("touching", []) or k in previous.get("short", []))]
    space = max(margin, inset + (4 if edges else 0))
    limit = 100 - 2 * space
    instruction = (f"{subject}整体居中。主体占画宽和画高均不超过 {limit}%，"
                   f"四边拍摄时各留约 {space}% 或更多连续背景，成片每边至少 {margin}%。"
                   "保持原比例，空间不足时后退取景，不裁切、不挤压、不画边框。")
    if view == "model":
        instruction += "头顶上方清楚露出整片背景，双脚下方露出一段地面。"
    if edges:
        instruction += "上次" + "、".join(edges) + "侧空间不足，本次特别留足这些方向。"
    return instruction


def silhouette(reference, cutout):
    """Return visible bounds and the approximate height of any soft lower edge."""
    if Image is None:
        raise ValueError("自动摆位需要 Pillow，或请用手动 layout 并预检。")
    try:
        with Image.open(reference, formats=["PNG", "JPEG", "WEBP"]) as im:
            if (im.width * im.height > 50_000_000 or max(im.size) > 16384
                    or getattr(im, "is_animated", False) or im.getexif().get(274, 1) != 1):
                raise ValueError("原图尺寸、方向或帧数不适合自动摆位，请核对原片。")
            tail = None
            if cutout == "alpha":
                alpha = im.convert("RGBA").getchannel("A")
                if alpha.getextrema()[0] != 0 or not alpha.getbbox():
                    raise ValueError("没有可用的透明背景或主体，请先核对原片与轮廓。")
                l, t, r, b = alpha.getbbox()
                w, h = r-l, b-t
                solid = alpha.point([0]*221 + [255]*35).getbbox()
                if solid:
                    tail = b-solid[3]
            else:
                xs, ys = zip(*(point for ring in cutout for point in ring))
                w = (max(xs)-min(xs))*im.width/1000
                h = (max(ys)-min(ys))*im.height/1000
            if min(w, h) < 2:
                raise ValueError("轮廓过小，请核对原图。")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取轮廓，请核对原图或改用手动摆位。") from exc
    return w, h, tail


def placement_advice(reference, cutout, size, pose, layout, *, pixels=True):
    """Size in the actual output grid; an aspect ratio alone cannot predict sharpness."""
    w, h, tail = silhouette(reference, cutout)
    ratio = h / w * size[0] / size[1]
    if layout == "auto":
        # A centred garment and a standing object have different support points.
        limit = 100 - 2 * (DEFAULTS.get(pose, 8) + 2)
        width = min(limit, limit/ratio) if pose else min(68, 70/ratio)
        if pixels:
            width = min(width, 150*w/size[0])
        if width < 1:
            raise ValueError("原片主体太小，请补清晰大图后再预检。")
        layout = [50, round(50 + width*ratio/2, 3) if pose else 80, round(width, 3)]
    _, base, width = layout
    advice = []
    if pixels:
        scale = width * size[0] / (100*w)
        if scale > 1.001:
            advice.append(f"主体将放大约 {scale:.2f} 倍，建议原主体宽至少 {round(width*size[0]/100)} 像素。")
    else:
        advice.append("当前仅按比例摆位，待实际像素尺寸确定后核对清晰度。")
    if max(width, width*ratio) < 45:
        advice.append("主体在画面中偏小，请核对可读性或换用更清晰的原图。")
    if not pose and tail is not None:
        shift = tail/h * width * ratio
        if shift >= 1.5:
            advice.append(f"底部含半透明区域。实体底边估计在 {base-shift:.1f}%，请看实际承托面，不能按阴影落位。")
    return layout, advice


def fit_layout(reference, cutout, size, pose):
    return placement_advice(reference, cutout, size, pose, "auto")[0]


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


def disconnected(mask):
    # Large empty intervals can separate a product from a prop or caption.
    for size in ((mask.width, 1), (1, mask.height)):
        line = mask.resize(size, Image.Resampling.BOX).point(lambda v: 255 if v >= 2 else 0)
        if bytes(max(3, round(max(size)*.03))) in line.tobytes().strip(bytes(1)):
            return True
    return False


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
        if threshold == 36:
            separated = disconnected(mask)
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
    result = summarize(view, margin, w, h, bounds[0])
    if separated and not result["touching"]:
        return manual("轮廓分离，可能包含独立装饰或其他物品", margin)
    return result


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
            edges = plain_edges(im)
            result = estimate(im, view, margin)
            if result.get("margins_pct") and not result["touching"]:
                if not edges:
                    return manual("边缘不稳定，可能有细带或浅色轮廓贴边", margin)
                if result["short"] and scale_for(result) * max(result["width_pct"], result["height_pct"]) < 45:
                    return manual("按目标留白缩放后主体过小", margin)
                result["plain_edges"] = True
            return result
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return manual("本机未能解码成片", margin)


# A contrast measurement does not establish product identity or merchant approval.
GRADES = {"ready": "构图达标", "adjust": "可本地校正", "redo": "建议重新生成", "manual": "需人工复核"}
FEATURES = ("领口与肩部", "格纹与图案", "腰带与飘带", "下摆与版型")
GENERAL_CHECKS = ("主体外形", "色彩与图案", "部件与位置", "边缘与完整性")
VERDICTS = {"match": "相符", "diff": "有差异", "unknown": "待核实", "na": "不适用"}


def grade(check):
    if check["status"] in ("manual", "layout"):
        return "manual"
    if check["touching"]:
        return "redo"
    if max(check["width_pct"], check["height_pct"]) < 45:
        return "manual"
    if check["short"]:
        return "adjust" if check.get("plain_edges") else "manual"
    return "ready" if check["status"] == "estimated" else "manual"


def plain_edges(im):
    # Check narrow details on the original grid that can vanish in the thumbnail.
    w, h = im.size
    if im.mode not in ("RGB", "L", "RGBA") or "transparency" in im.info:
        return False
    if im.mode == "RGBA" and im.getchannel("A").getextrema()[0] != 255:
        return False
    for strip in [(0, 0, w, 2), (0, h-2, w, h), (0, 0, 2, h), (w-2, 0, w, h)]:
        edge = im.crop(strip).convert("RGB")
        # JPEG chroma ringing may spike in a single channel without a visible edge.
        dark, light = edge.convert("L").getextrema()
        if any(hi-lo > 24 for lo, hi in edge.getextrema()) or light-dark > 18:
            return False
        # A short pale strap may cover too little of the edge to move its mean.
        if edge.width == 2:
            edge = edge.transpose(Image.Transpose.TRANSPOSE)
        delta = ImageChops.difference(edge.crop((0, 0, edge.width-4, 2)), edge.crop((4, 0, edge.width, 2)))
        if delta.convert("L").getextrema()[1] >= 14 or any(hi >= 22 for _, hi in delta.getextrema()):
            return False
    return True


def scale_for(check):
    # Leave a one-point buffer for pixel rounding and the re-measured silhouette.
    return (49 - check["target_pct"]) / (50 - min(check["margins_pct"].values()))


def reframe(raw, view, check):
    """Resize the entire frame once. Only extend its outermost background pixels."""
    if grade(check) != "adjust":
        raise ValueError("仅支持主体完整、背景简单且留白不足的服装成片。请核对原图。")
    target_pct = check["target_pct"]
    scale = scale_for(check)
    with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG"]) as src:
        w, h = src.size
        nw, nh = round(w*scale), round(h*scale)
        x, y = (w-nw)//2, (h-nh)//2
        canvas = Image.new("RGB", (w, h))
        inner = src.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
        canvas.paste(inner, (x, y))
        # Fade the sampled edge to the mean corner colour, only outside the photo.
        bg = tuple(round(sum(c)/4) for c in zip(*(inner.getpixel((i, j))
                   for i in (0, nw-1) for j in (0, nh-1))))
        gradient = Image.linear_gradient("L")
        def extend(strip, size, rotation=None):
            mask = gradient.transpose(rotation) if rotation is not None else gradient
            return Image.composite(strip.resize(size), Image.new("RGB", size, bg), mask.resize(size))
        rot = Image.Transpose
        canvas.paste(extend(inner.crop((0, 0, 1, nh)), (x, nh), rot.ROTATE_90), (0, y))
        canvas.paste(extend(inner.crop((nw-1, 0, nw, nh)), (w-x-nw, nh), rot.ROTATE_270), (x+nw, y))
        canvas.paste(extend(canvas.crop((0, y, w, y+1)), (w, y)), (0, 0))
        end = y + nh
        canvas.paste(extend(canvas.crop((0, end-1, w, end)), (w, h-end), rot.ROTATE_180), (0, end))
        buf = io.BytesIO()
        canvas.save(buf, "PNG", icc_profile=src.info.get("icc_profile"))
    data = buf.getvalue()
    after = measure(data, view, target_pct)
    if grade(after) != "ready":
        raise ValueError("校正后复测未达标，请保留原稿并人工核对。")
    return data, after
