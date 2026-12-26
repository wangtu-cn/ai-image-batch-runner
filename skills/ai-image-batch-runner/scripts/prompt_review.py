"""Review directions in a Codex brief. Literal copy and labels are opaque."""
from __future__ import annotations

import re

WHITE = re.compile(r"纯白(?:无缝)?背景|纯白底|背景(?:为|用|是)?纯白|白底主图")
NO_TEXT = re.compile(r"(?:全图|整张|整幅|整图|画面|全画面|全幅)(?:都)?(?:不含|不出现|不要|禁止|无)(?:任何)?(?:文字|字样|字)(?:$|[，。；、\s])")
EDGE = r"上缘|下缘|左缘|右缘|底边|下摆|末端|尾端|尖端"
LOCK = re.compile(r"(?:保持|保留|维持|锁定)(" + EDGE + r")[^，。；]{0,6}(?:完整|闭合|不变|封闭)|"
                  r"(" + EDGE + r")(?:必须|始终|保持|完全|要)*(?:完整|闭合|封闭|不变)")
FLOW = re.compile(r"(" + EDGE + r")[^。；]{0,32}?(?:化为|化成|化作|变成|变为|融入|铺展成|延伸成|消散成|散开成)")
MARGIN = re.compile(r"(?:四周|四边|每边|上下左右)(?:都|各|均|至少|要|预|留|出|白|空|约|\s)*(\d{1,3}\s*[%％]|[一二三四]成)")
NEGATIVE = re.compile(r"避免|禁止|去掉|不用|不要|不许|不使用|无需|无须|排除|非纯白|不能|不允许|不得")
PRODUCTS = ("metal", "label", "glass", "food", "drink", "outfit", "accessory", "impact", "world", "metaphor")
POSITIONS = dict(left="左侧", right="右侧", top="上部", bottom="下部", center="中央")
DIRECTIONS = dict(left="左", right="右", up="上", down="下")


def declared_counts(b, positive, field, unit):
    if field in b:
        yield b[field]
    # Look for a declared total, not ordinals, single grid cells or the copy.
    numbers = {s: n for n, s in enumerate("零一二三四五六七八九十")}
    numbers["两"] = 2
    pattern = (r"(?:^|[，。]|共|恰好|只画|只排|仅排|排印|只要|分成|分为|总计|一张|的)\s*"
               r"(\d{1,4}|[两二三四五六七八九十])\s*(?:个)?" + unit)
    for token in re.findall(pattern, b["subject"] + "。" + positive):
        yield int(token) if token.isdecimal() else numbers[token]


def text_questions(b, text, clauses, positive, excluded):
    if b["copy"] or b["labels"]:
        if (b["no_text"] or NO_TEXT.search(text) or "一个字都不能有" in text or excluded & {"文字", "字", "一切文字", "所有文字", "任何文字"}
                or any(s in ("无字", "无文字", "不要文字", "不要字") for s in clauses)):
            yield "既要求整图无字，又指定了文案或标签。保留指定文字，还是改为无字图？"
    elif re.search(r"(?:印上指定|写上指定|排印指定|保留指定|必须印上)的?(?:文字|字样|文案|标题|字标)|"
                   r"(?:印上?|写上?|排印|标注)\s*[「『“\"]", positive):
        yield "画面要求出现文字，但没有提供照排文案。请确认要保留的原文或改为无字。"
    copy_count = len(b["copy"])
    for n in declared_counts(b, positive, "copy_count", r"行(?:文字|文案|原文|中文|标题)"):
        if n != copy_count:
            yield f"要求 {n} 行文案，已提供 {copy_count} 行。请核实原文和换行位置。"
            break
    if b["goal"] in ("steps", "parts"):
        count = len(b["labels"])
        noun = "步骤" if b["goal"] == "steps" else "局部"
        if not count:
            yield "请按顺序提供已确认的部件名或步骤原文，避免凭空补写。"
        unit = r"(?:步(?:骤)?|格)" if noun == "步骤" else r"局部"
        for n in declared_counts(b, positive, "label_count", unit):
            if count and n != count:
                follow_up = "请补充缺少的原文和插入位置，或确认是否调整数量。" if n > count else "请核对要保留的内容和顺序。"
                yield f"要求 {n} 个{noun}，已提供 {count} 条标签。{follow_up}"
                break


def percent(token):
    return "零一二三四五六七八九".index(token[0]) * 10 if token.endswith("成") else int(token[:-1])


def margin_for(b, positive, questions):
    # A poster's text-safe area is not the bounding box of its artwork.
    values = set()
    if b["goal"] in PRODUCTS:
        values.update(percent(t) for t in MARGIN.findall(positive))
    if "margin_percent" in b:
        values.add(b["margin_percent"])
    if len(values) > 1 or any(not 0 < n < 50 for n in values):
        questions.append("四边留白要求不一致或没有剩余画面，请确认每边占比。")
        return None
    return next(iter(values), None)


def space_limits(b, positive, pct, questions):
    """Compare each axis separately. Margins are minimums measured from opposite edges."""
    f = b.get("framing", {})
    margins = f.get("margins", {})
    if not margins and pct is None:
        return []
    notes = []
    sizes = re.findall(
        r"(?:主体|商品|产品|整机|整[支件只台个张套瓶杯][^，。]{0,6}?)(?:([宽高])度?)?"
        r"(?:必须|正好|恰好|约|要|为|刚好)*占画(?:面|幅)?(?:([宽高])度?)?(?:的|约)?\s*"
        r"(\d{1,3}\s*[%％]|[一二三四五六七八九]成)", positive)
    for axis, start, end, sides in (("宽", "left", "right", "左右"), ("高", "top", "bottom", "上下")):
        a, z = (max(pct or 0, margins.get(k, 0)) for k in (start, end))
        if not a + z:
            continue
        centered = f.get("position") == "center"
        limit = 100 - (2 * max(a, z) if centered else a + z)
        if limit <= 0:
            questions.append(f"当前落点和{sides}留白没有给主体留下空间，请确认落点和边距。")
            continue
        if (f.get("position") == start and a >= 50) or (f.get("position") == end and z >= 50):
            questions.append(f"主体所在的半幅已全部留空，请确认{sides}位置和边距。")
        if start in margins or end in margins:
            labels = [f"{side}侧至少留 {value}%" for side, value in zip(sides, (a, z)) if value]
            notes.append("，".join(labels) + f"，主体{axis}度不超过画{axis}的 {limit}%")
        for before, after, token in sizes:
            if not (before or after) and percent(token) > limit:
                questions.append(f"主体占比 {percent(token)}% 未注明宽高，按{sides}留白最多占画{axis} {limit}%。请确认按宽还是按高。")
                break
            if (after or before) != axis:
                continue
            if percent(token) > limit:
                questions.append(f"要求占画{axis} {percent(token)}%，按{sides}留白最多占 {limit}%。保留留白还是主体占比？")
                break
    return notes


def framing_for(b, positive, questions):
    """Only infer shot scale for a single subject. Never inspect copy, labels or exclusions."""
    f = b.get("framing", {})
    if not f and b["goal"] not in PRODUCTS:
        return None
    subject = b["subject"]
    only = re.search(r"只(?:取|拍|看|呈现)[^，。]{0,12}(?:局部|细节)|局部特写", positive)
    detail = only or "微距" in positive or re.search(r"微距$|局部特写", subject)
    whole = re.search(r"(?:主体|商品|产品|整机)(?:必须|要)?完整(?:清晰)?入(?:画|镜)|全身入镜|拍全(?:主体|商品|整件)|整杯|全都在框内", positive)
    view = f.get("view")
    if (whole or view == "whole") and (only or view == "detail"):
        questions.append("同一张既要拍全主体又只取局部。希望保留完整外形还是放大细节？")
    if not view:
        if detail and not whole:
            view = "detail"
        elif whole or re.search(r"完整(?:清晰)?入(?:画|镜)", positive):
            view = "whole"
    if not view:
        return None
    if view == "detail" and ("edges" in f or f.get("margins") or "margin_percent" in b
                             or (b["goal"] in PRODUCTS and MARGIN.search(positive))):
        questions.append("局部取景同时指定了整个主体的留边或外沿。请确认要拍全还是仅给细节留空间。")
    if view == "whole":
        edges = re.split(r"[，、与和及]", f.get("edges", ""))
        protected = ["主体", "商品", "产品", *[re.sub(r"^[一二两三四五六七八九十0-9]+", "", s) for s in edges]]
        for clause in re.split(r"[，。]", positive):
            if ("不" not in clause and any(s and s in clause for s in protected)
                    and re.search(r"被裁掉|伸出画面|出框|裁掉一部分", clause)):
                questions.append("主体既要完整入画，又指定了出框裁切。希望保留全貌还是裁掉指定部位？")
                break
    position = f.get("position")
    extension = f.get("extension")
    target = b.get("transition", {}).get("target", "")
    # A direction in the target is less ambiguous than the light or camera direction.
    directions = [k for k, d in DIRECTIONS.items() if re.search(r"(?:向|朝|往)" + d, target)
                  or (target and re.search(r"(?:向|朝|往)" + d + r"(?:逐渐|慢慢)?(?:化为|化成|变成|延伸成)", positive))]
    if len(directions) == 1:
        if extension and extension != directions[0]:
            questions.append("创意延伸方向和目标描述不一致，请确认画面中的延伸方向。")
        extension = extension or directions[0]
    if view == "whole":
        for key in ("left", "right"):
            if re.search(r"(?:位于|放在|在)(?:画面|画幅)?" + POSITIONS[key] + r"(?:三分线|完整|[，。]|$)", positive):
                if position and key != position:
                    questions.append("主体落点与构图描述不一致，请确认主体位置。")
                position = position or key
                break
    return dict(view=view, position=position, extension=extension, edges=f.get("edges", ""))


def frame_instruction(layout, pct, limits):
    """The product box and the area for its continuing material have different roles."""
    pos = POSITIONS.get(layout["position"])
    side = DIRECTIONS.get(layout["extension"])
    instructions = []
    if layout["view"] == "whole":
        edges = layout["edges"] or "主体的最外沿"
        gap = f"至少 {pct}% 的背景" if pct else "一段清楚可见的背景"
        placement = f"主体放在画面{pos}，" if pos else ""
        instructions.append(f"{placement}镜头退到能看全{edges}，四边都留出{gap}")
        instructions.extend(limits)
        check = f"检查{edges}，没有贴边或裁断，" + ("，".join(limits) if limits else f"四边均有{gap}")
    else:
        if pos:
            instructions.append(f"让关键细节落在画面{pos}")
        check = "焦点落在指定细节，画外部分不必补全"
    if side:
        instructions.append(f"向{side}预留连续的延伸空间，让变化在画内展开，转折与远端都看得见，不遮挡识别特征")
        check += f"，向{side}能从起点追到变化的末端"
    return instructions, check


def diagram_order(b):
    if "composition" in b:
        return ""
    if b["goal"] == "steps":
        for pattern, direction in ((r"(?:从|由)右[向至到往]左", "从右至左"), (r"自上而下|从上[到至]下", "自上而下"),
                                   (r"(?:从|由)左[向至到往]右", "从左至右")):
            if re.search(pattern, b["visual"]):
                return direction
    elif b["goal"] == "parts" and re.search(r"主图在|整体在|左侧|右侧|上方|下方", b["visual"]):
        return ""
    return None


def review(b, goal, frame, questions):
    visual = b["visual"]
    text = visual + "。" + b.get("composition", "")
    clauses = [s.strip() for s in re.split(r"[，,。；;！]", text)]
    positive = "。".join("，".join(s for s in sentence.split("，") if not NEGATIVE.search(s))
                        for sentence in re.split(r"[。；;！]", text.replace(",", "，")))
    excluded = set(re.split(r"[、，,和及与；。\s]+", b["avoid"]))
    questions.extend(text_questions(b, text, clauses, positive, excluded))
    for name, axis in (("横版", "landscape"), ("竖版", "portrait"), ("方形画幅", "square")):
        if frame and frame != axis and any(re.match(r"(?:画面|构图|画幅|海报|采用|做成)?(?:为|用)?" + name +
                                                    r"(?:$|画幅|构图|海报|画面|主图|广告|横幅)", s) for s in clauses):
            questions.append("画面描述和输出方向不同，请确认最终使用的画幅。")
            break

    # Only compare named anchors. Two different components can both have an edge.
    transition = b.get("transition")
    locked = {a or c for a, c in LOCK.findall(positive)}
    changing = set(FLOW.findall(positive))
    if transition:
        origin = transition["origin"]
        changing.update(re.findall(EDGE, origin))
        anchors = re.split(r"[、，,和及与；。]", transition["keep"])
        if any(s.strip() == origin or (re.fullmatch(EDGE, s.strip()) and s.strip() in origin) for s in anchors):
            questions.append("变化起点与要求完全保留的位置相同。可以改用其他识别特征吗？")
    if locked & changing:
        questions.append("同一处轮廓既要保持闭合又要延伸变化。哪些部位必须保留，哪一处可以展开？")
    white = b["white_background"] or WHITE.search(positive)
    if white and (re.search(r"(?:纯黑|深色|黑色|暗色)背景|压暗背景|背景(?:为|用|是)纯黑", positive)
                  or excluded & {"白底", "纯白背景", "纯白底"}):
        questions.append("背景同时要求纯白和非白，请确认最终底色。")
    spatial = "。".join(c for c in re.split(r"[，。]", positive)
                       if not re.search(r"标题|文案|文字区|文字安全|排字|标签区", c))
    pct = margin_for(b, spatial, questions)
    layout = framing_for(b, spatial, questions)
    limits = space_limits(b, spatial, pct, questions)
    if questions:
        return None

    # Choose the base composition once, then add all user constraints independently.
    changes = []
    flow = transition or (changing and b["goal"] in ("impact", "metaphor", "world"))
    detail = layout and layout["view"] == "detail"
    craft = b.get("composition", goal["craft"])
    bleed = b["goal"] in ("launch", "event", "paper") and not b["copy"] and "满版" in spatial and not layout
    if "composition" not in b:
        if bleed:
            craft = "按指定方向把背景铺到画框之外，画面边界保持连续。"
        elif layout and b["goal"] in ("launch", "event", "paper") and not detail:
            craft = "主视觉和文字区域分开，按指定位置组织画面，直接输出平面原稿。"
            if not b["copy"]:
                craft = "只保留一个视觉中心，按指定位置组织画面，直接输出平面原稿。"
        elif detail:
            craft = "收紧取景，让最重要的局部纹理处在焦平面上，用明暗层次强调细微变化。"
            changes.append("按局部特写取景，去掉模板中的全景要求。")
        elif b["goal"] == "metal" and (white or excluded & {"暗色背景", "黑色背景", "暗背景", "暗底", "深色背景"}):
            craft = "用柔光照清接缝，侧面以窄反光带勾出金属外沿，保持完整入画。"
            changes.append("去掉与指定背景冲突的暗场布光。")
        elif b["goal"] == "steps" and ("箭头" in excluded or re.search(r"(?:不要|禁止|不用|无)箭头", visual)):
            craft = "每步只画一个动作，统一视角，以间距和对齐关系引导阅读。"
            changes.append("用对齐和间距表达顺序，去掉默认连接符号。")
        elif flow and b["goal"] in ("impact", "metaphor", "world"):
            craft = "缩小看先认出主体，近看能沿同一条纹理追踪变化。"
        elif (pct or layout) and b["goal"] in ("food", "impact"):
            craft = "用掠射光照出表面纹理，焦点落在主体上，四边完整入画。"
    parts = [craft.rstrip("。")]
    risks = []
    framing_check = "取景与指定构图相符，重要信息没有被裁切"
    if bleed:
        risks.append("满版画面容易出现意外白边，检查背景能否延伸到指定边缘。")
        framing_check = "指定边缘铺满，画面没有多余边框"
    if layout:
        extra, framing_check = frame_instruction(layout, pct, limits)
        parts.extend(extra)
        if not detail:
            changes.append("明确最外沿和画框之间应看到的背景，给完整主体留边。")
            risks.append("偏置和突出部件容易贴边，按原画幅核对四边。")
        if layout["extension"]:
            changes.append("单独给变化方向留空间，避免延伸画面挤掉主体。")
    if detail:
        risks.append("局部放大后容易失去焦点，检查细节是否清楚、取景是否包含无关部位。")
    if flow:
        if transition:
            parts.append(f"以{transition['keep']}保持辨识度。让{transition['origin']}沿同一束高光与材质纹理连续展开，逐渐形成{transition['target']}")
        parts.append("变化处的纹理与光向连贯，不另铺背景，不以包边、暗缝或投影隔开")
        risks.append("变化处容易断开，放大看纹理是否从起点一直延伸到目标。")
        changes.append("把识别特征和允许变化的部位分开，指定过渡路径。")
    if white:
        parts.append("空白背景统一为纯白 RGB(255,255,255)，靠主体边缘的明暗差分出轮廓")
        risks.append("先看缩略图的轮廓，再取样检查空白背景是否为纯白。")
        changes.append("明确纯白底色和主体分离方法。")
    if pct:
        parts.append(f"按全部外伸部位的最外沿取景，主体宽高各不超过画幅对应尺寸的 {100 - 2 * pct}%，上下左右各留至少 {pct}%")
        risks.append("按最外侧细节量四边余量。")
        changes.append("把四边留白换算成整个主体的最大占幅。")
    check = "放大能看清指定局部的纹理和前后层次" if detail else goal["check"]
    if bleed:
        check = "主要视觉关系与指定的满版构图一致"
    return dict(craft="。".join(parts), changes=changes, risk="".join(risks) or goal["risk"], bleed=bleed,
                check=b.get("check", check), framing_check=framing_check, order=diagram_order(b))
