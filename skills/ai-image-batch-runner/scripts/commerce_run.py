"""Run selected marketing shots through the existing runner, with a first-shot review gate."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from html import escape
import io
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import uuid
from string import Template

import batch_runner
from apparel_constraints import single_frame_constraint
import commerce_quality as quality
import commerce_details as details
import consistency_review
from commerce_delivery import deliver
import commerce_plan as commerce
import creative_plan as creative
import product_identity
from batch_state import (check_path, digest, journal_path, load_state, locked,
                         safe_path, write_atomic, write_json)
from image_validation import validate_image_bytes

STATES = {"layout": "待预检构图", "new": "未提交", "recover": "需查原单", "compose": "待本机合成",
          "review": "待审看", "approve": "已选用", "reject": "已退回"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def checksum(data):
    return digest(json.dumps(data, sort_keys=True).encode())


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def layout_for(path):
    layout = read(creative.local_input(path, {".json"}))
    require(isinstance(layout, dict) and set(layout) == {"background", "layout", "cutout", "protect"},
            "空景需提供 background、layout、cutout 和 protect。")
    creative.validate_fields({"background": layout["background"]}, ("background",))
    return layout


def image_panel(item, label):
    url = escape(Path(item["image"]).as_uri())
    check = item["framing"]
    grade = quality.GRADES[item["grade"]]
    return (f'<div><b>{label}</b><a href="{url}" target="_blank" rel="noopener">'
            f'<img alt="{label}" src="{url}"></a>'
            f'<div class="measure {check["status"]}"><b>{grade}</b> · {escape(check["summary"])}'
            f'<div>{escape(check["detail"])}</div></div></div>')


def feature_checks(review, names, strict, *, historical=False):
    values = review.get("checks", ["unknown"] * len(names))
    require(isinstance(values, list) and len(values) == len(names)
            and all(v in quality.VERDICTS for v in values), "请按本款细节顺序逐项核对。")
    if review.get("decision") == "approve" and not historical:
        require("checks" in review and ("na" not in values if strict else any(v != "na" for v in values)),
                "本款须保留的细节请逐项核对，无法确认用 unknown。")
        require(all(v in ("match", "na") for v in values) or review.get("sample_only") is True,
                "本款细节存在差异或未核实。请退回，或经商家明确同意后用 --sample-only 仅选作示意。")
    return dict(zip(names, values))


def fidelity_prompt(features, prior):
    lines = ["本款外观以原片为准。光线和姿态可变，款式优先于造型。不要镜像或按同类商品重新设计。"]
    for item in features:
        label = {"diff": "纠正上次偏差", "match": "保持已确认特征"}.get(prior.get(item["name"]), "保留")
        lines.append(f'{label} · {item["name"]} · {item["keep"]}')
    return "\n".join(lines)


def review_details(shot):
    if "candidate" in shot:
        html = image_panel(shot, "原稿") + image_panel(shot["candidate"], "本地校正版 · 未选用")
    elif "original" in shot:
        html = image_panel(shot["original"], "原稿") + image_panel(shot, "本地校正版 · 已选用")
    else:
        html = image_panel(shot, "候选成片")
    html = f'<div class="compare">{html}</div>'
    if "original_review" in shot:
        prior = shot["original_review"]
        values = "，".join(escape(k) + " " + quality.VERDICTS[v] for k, v in prior["checks"].items())
        html += (f'<details><summary>原稿选用记录</summary><p>{values}</p>'
                 f'<p>{escape(prior["note"])}</p></details>')
    if shot.get("contact_note"):
        html += f'<p class="warn">{escape(shot["contact_note"])}</p>'
    if shot.get("candidate_error"):
        html += f'<p class="warn">{escape(shot["candidate_error"])}</p>'
    if shot.get("prior_crop"):
        html += '<p class="warn">沿用同一张图此前检测到的贴边记录，请核对原图。</p>'
    if shot.get("checks"):
        html += '<b>商品对照</b><div class="checks">'
        for name, value in shot["checks"].items():
            html += f'<span class="{value}">{escape(name)} · {quality.VERDICTS[value]}</span>'
        html += '</div>'
    return html


def delivery_checks(latest):
    risks = {}
    for key, shot in latest.items():
        if shot["state"] != "approve":
            continue
        details = [] if shot["grade"] == "ready" else [shot["framing"]["summary"]]
        details.extend(name + " " + quality.VERDICTS[v] for name, v in shot.get("checks", {}).items()
                       if v in ("diff", "unknown"))
        if shot.get("sample_only"):
            details.insert(0, "仅作示意")
        previous = shot.get("original_review", {}).get("checks", {})
        details.extend(name + " 原稿有差异，请复核" for name, v in previous.items()
                       if v == "diff" and shot["checks"][name] != "diff")
        if details:
            risks[key] = details
    return risks


class Campaign:
    def __init__(self, root, reference):
        self.root = root
        self.record = safe_path(root, "execution/record.json")
        self.folder = self.record.parent
        self.plan = read(safe_path(root, "plan.json"))
        self.ref, self.ref_sha = commerce.inspect_photo(reference)
        plan = self.plan
        self.info = plan["product"]
        self.cfg = plan["estimate"]["spec"]
        require(plan["preview"] is True and plan["local_only"] is False and self.cfg
                and not self.info.get("identity_conflict"), "本方案没有可执行的展示项，请先核实计划与授权范围。")
        require(self.ref_sha == plan["assets"]["reference"]["sha256"], "原片与策划时不同，请核对原工作区。")
        self.identity_card = plan.get("identity_card")
        if self.identity_card is not None:
            product_identity.bind(self.identity_card, plan["assets"])
            self.identity_lock = product_identity.lock_prompt(self.identity_card)
        else:
            self.identity_lock = ""
        self.sources = {asset["sha256"] for asset in plan["assets"].values()}
        self.pose = plan.get("keep_pose")
        garment = self.info["category"] == "garment"
        views = [r["view"] for r in plan["items"] if r["state"] == "planned"]
        require(commerce.resolve_pose(self.info, self.pose, views) == self.pose
                and (self.pose is None or plan["no_upload"] is True), "原片姿态或上传设置不一致。")
        self.edit = garment and not self.pose
        self.features = self.info.get("features", [])
        if "features" in self.info:
            commerce.validate_features(self.features)
        self.legacy = "review_version" not in plan
        require(self.legacy or plan["review_version"] == 2, "请使用与方案匹配的版本审看。")
        fallback = quality.FEATURES if self.legacy and garment else quality.GENERAL_CHECKS
        self.names = tuple(f["name"] for f in self.features) or fallback
        require(not self.edit or plan["no_upload"] is False, "原片禁止上传。")
        self.rows = {r["id"]: r for r in plan["items"] if r["state"] == "planned"}
        require(len(self.rows) == plan["estimate"]["count"], "展示项数量不符。")
        for key, row in self.rows.items():
            view = row["view"]
            require(re.fullmatch("C[1-9][0-9]*", key) and view in commerce.VIEWS
                    and self.edit == (view != "scene")
                    and row["method"] == ("edit" if self.edit else "background")
                    and row["requires_photo_upload"] is self.edit, "只可执行原方案的营销展示项。")
        require(set(self.cfg) == {"model", "size", "quality", "aspect_ratio"}
                and self.cfg["model"] in (creative.SUN, creative.NANO)
                and self.cfg["quality"] in (None, "low", "medium", "high", "max")
                and self.cfg["aspect_ratio"] in (None, *creative.RATIOS), "请核对模型和规格。")
        self.flags = creative.options(argparse.Namespace(**self.cfg))
        cost = plan["estimate"]["total"]
        self.price = cost.get("unit_price_usd") if cost["source"] == "user" else None
        self.ext = "jpg" if self.cfg["model"] == creative.NANO else "png"
        self.dest = "images" if self.edit else "backgrounds"

    def save(self):
        write_json(self.record, self.data)

    def open(self):
        self.data = read(self.record)
        require(self.data["plan"] == checksum(self.plan), "套图计划有变化，保留原目录并核对订单。")
        selected = self.data["selected"]
        require(selected and len(set(selected)) == len(selected) and set(selected) <= self.rows.keys()
                and set(selected) == set(self.data["shots"]), "原选图记录不完整。")

    def check_background(self, text):
        if not self.edit:
            # A literal guard only. The operator must still inspect the final free-form prompt.
            private = [self.info[k] for k in ("sku", "product", "identity")]
            private.extend(f["keep"] for f in self.features)
            require(not any(len(value) >= 2 and value.casefold() in text.casefold() for value in private),
                    "空景描述含商品资料原文，请仅描述背景、光线与摆位。")

    def prepare(self, selected, composition, margin=None):
        require(len(set(selected)) == len(selected) and set(selected) <= self.rows.keys(),
                "请选择不重复的可用 C 编号，第一项为试稿。")
        require(self.edit == (composition is None), "换景须附本地构图文件，服装改图不用构图文件。")
        for key in selected:
            quality.target(self.rows[key]["view"], margin)
        self.data = dict(plan=checksum(self.plan), selected=selected, shots={k: [] for k in selected},
                         composition=None if self.edit else layout_for(composition))
        if not self.edit:
            comp = self.data["composition"]
            self.check_background(comp["background"])
            creative.validate_cutout(comp["cutout"])
            auto = comp["layout"] == "auto"
            require(auto or creative.numbers(comp["layout"], 3, 100), "请给出构图百分数或 auto。")
            size = list(map(int, (self.cfg["aspect_ratio"] or self.cfg["size"]).replace(":", "x").split("x")))
            try:
                comp["layout"], advice = quality.placement_advice(
                    self.ref, comp["cutout"], size, self.pose, comp["layout"],
                    pixels=not self.cfg["aspect_ratio"])
            except ValueError as exc:
                if auto:
                    raise
                advice = [f"本机未能预估清晰度，请在工作台预检。{exc}"]
            self.data["layout_advice"] = advice
        if self.folder.exists():
            require(not self.record.exists() and (self.folder / ".building").is_file()
                    and not any(self.folder.rglob(".image-batch")),
                    "已有执行记录，请用 preview 查看原进度。")
            self.folder.rename(self.root / ("incomplete-" + uuid.uuid4().hex))
        self.folder.mkdir(mode=0o700)
        building = self.folder / ".building"
        write_atomic(building, b"draft", force=False)
        for key in selected:
            self.add_version(key, margin=margin)
        self.save()
        building.unlink()

    def add_version(self, key, correction=None, margin=None):
        row, info = self.rows[key], self.info
        versions = self.data["shots"][key]
        folder = self.folder / f"{key}-v{len(versions)+1}"
        check_path(self.root, folder)
        view = row["view"]
        if margin is None and versions:
            margin = versions[-1].get("margin")
        margin = quality.target(view, margin)
        title, direction = commerce.VIEWS[view][0], commerce.shot_direction(info, view)
        shot = dict(title=title, check=info.get("focus", info["identity"]), visual=direction)
        brief = dict(product=info["product"], goal=info["channel"] + " · 营销展示示意",
                     reason="沿用套图计划，先审看样张。", identity=info["identity"],
                     style=info.get("style", "自然柔光，保留商品原色和结构。"),
                     category="garment" if self.edit or self.pose else "object", model=self.cfg["model"],
                     scene="fashion" if self.edit else "relight", shots=[shot])
        if self.edit:
            brief["presentation"] = view
            prior = feature_checks(versions[-1]["review"], self.names, bool(self.features)) if versions else {}
            previous = versions[-1]["review"].get("framing") if versions else None
            shot["visual"] = quality.direction(view, margin, previous) + direction
            shot["visual"] += "\n" + fidelity_prompt(self.features, prior) + "\n"
            if self.identity_lock:
                shot["visual"] += self.identity_lock + "\n"
            shot["visual"] += "单张完整商品摄影，不增加商品、文字、水印或配件。" + single_frame_constraint()
        else:
            comp = self.data["composition"]
            brief.update(cutout=comp["cutout"], protect=comp["protect"], presentation=self.pose or "tabletop")
            shot.update(layout=comp["layout"], visual=comp["background"])
        if correction:
            shot["visual"] += "\n本次修正要求：" + correction
        source = safe_path(self.folder, folder.name + ".json")
        if correction and source.exists():
            # Preserve interrupted local drafts. Never move a folder containing orders.
            require(not any(folder.rglob(".image-batch")), "存在未知回执，请先核对原单。")
            archive = self.folder / ("incomplete-" + uuid.uuid4().hex)
            archive.mkdir(mode=0o700)
            if folder.exists():
                folder.rename(archive / folder.name)
            source.rename(archive / source.name)
        write_atomic(source, json.dumps(brief, ensure_ascii=False).encode(), force=False)
        args = argparse.Namespace(**self.cfg, brief=source, reference=self.ref, workspace=folder,
                                  blend=False, preserve=not self.edit, unit_price_usd=self.price)
        creative.prepare(args, commerce_shot=key)
        first = read(folder / "previews.json")["first"]["plan"]
        versions.append(dict(signature=first["items"][0]["signature"], order=None,
                             inputs=self.inputs(folder), correction=correction, margin=margin,
                             check_crop=self.edit))

    def inputs(self, folder):
        paths = ["first.tsv", "prompts/01.txt", "previews.json", ".commerce-shot"]
        if not self.edit:
            paths.append("studio.html")
        return {name: digest(safe_path(folder, name).read_bytes()) for name in paths}

    def inspect(self, key, number, version, framing=False):
        folder = self.folder / f"{key}-v{number}"
        check_path(self.root, folder)
        require(version["inputs"] == self.inputs(folder), "提示词或执行清单已变更，停止执行。")
        output = safe_path(folder, self.dest + "/01." + self.ext)
        receipt = load_state(journal_path(output))
        status = dict(id=key, revision=number, title=self.rows[key]["title"], state="new",
                      workspace=str(folder), prompt=(folder / "prompts/01.txt").read_text(encoding="utf-8").strip())
        if not self.edit:
            status["studio"] = str(folder / "studio.html")
        if not receipt:
            require(not output.exists() and version["order"] is None and "review" not in version,
                    "原单回执缺失，请核对用量与原工作区，禁止重投。")
            if not self.edit:
                proof = safe_path(folder, "layout-check.json")
                if not proof.exists():
                    status["state"] = "layout"
                else:
                    require(read(proof) == self.placement(version), "构图预检与本次原片或方案不符。")
            return status
        require(receipt["signature"] == version["signature"] and
                receipt["mode"] == ("sync" if self.ext == "jpg" else "async"), "回执与原计划不符。")
        require(receipt["order"] == version["order"] and receipt["phase"] != "planned",
                "套图订单与原回执不符或提交中断，请核对原单，禁止重投。")
        if receipt["phase"] != "complete" or not output.is_file():
            status["state"] = "recover"
            return status
        raw = output.read_bytes()
        require(receipt["sha256"] == digest(raw), "已保存图片与回执不符。")
        validate_image_bytes(raw, "jpeg" if self.ext == "jpg" else "png")
        if not self.edit:
            status["background"] = str(output)
            output = safe_path(folder, "product-01.png")
            if not output.exists():
                require("review" not in version, "已审成片缺失，请找回本机原文件。")
                status["state"] = "compose"
                return status
            raw = output.read_bytes()
            validate_image_bytes(raw, "png")
            proof = read(safe_path(folder, "product-01.json"))
            require(digest(raw) != receipt["sha256"] and proof == dict(
                self.placement(version), order=receipt["order"], background=receipt["sha256"], image=digest(raw)),
                "成片与本机构图、背景订单或原片不符。")
        status.update(image=str(output), sha256=digest(raw), state="review")
        if framing:
            view = self.rows[key]["view"]
            margin = quality.target(view, version.get("margin"))
            placement = None if self.edit else read(folder / "previews.json")["placement"]
            status["framing"] = quality.measure(raw, view, margin, placement)
            status["grade"] = quality.grade(status["framing"])
        review = version.get("review", {})
        if "contact" in version:
            self.inspect_contact(status, version, receipt)
        elif not self.edit and not self.pose and "review" not in version:
            status["contact_note"] = ("尚未检查落点。有明确台面时先在本机检查落点，核对实体底边与阴影。"
                                      "地板、俯拍和无缝背景请人工确认。")
        if "candidate" in version:
            self.inspect_candidate(status, version, folder, framing)
        if "review" in version:
            require(bool(review.get("corrected")) == bool(status.get("corrected")),
                    "已选校正版缺失或已变化，不能用原稿替代。")
            require(review["sha256"] == status["sha256"] and review["decision"] in ("approve", "reject")
                    and review["order"] == receipt["order"], "审看记录与当前成片或回执不匹配。")
            status.update(state=review["decision"], note=review["note"])
            if review.get("contact_binding") or "contact" in version:
                require("contact" in version and review["contact_binding"] == checksum(version["contact"]),
                        "落点检查与选图记录不一致。")
                require(not (status["state"] == "approve" and status["contact"]["proposed"] is not None)
                        or status.get("corrected") or review.get("sample_only") is True,
                        "悬空原稿缺少示意限制，请重新核对。")
            if version.get("check_crop") and status["state"] == "approve" and review.get("sample_only") is not True:
                saved = review["framing"]
                require(not saved.get("touching") and (saved["method"] != "contrast" or saved["touching"] == []),
                        "疑似裁切的选用记录缺少示意限制，请核实原单。")
        if "original_review" in version:
            prior = version["original_review"]
            require(status.get("corrected") and prior["sha256"] == status["original"]["sha256"]
                    and prior["order"] == receipt["order"] and prior["decision"] == "approve",
                    "原稿审看记录与回执不符，请核实。")
            status["original_review"] = dict(note=prior["note"], checks=feature_checks(
                prior, self.names, bool(self.features), historical=self.historical(prior)))
            require(not prior.get("sample_only") or review.get("sample_only") is True,
                    "校正留白不能解除原稿使用限制。")
        if self.names:
            status["checks"] = feature_checks(review, self.names, bool(self.features),
                                               historical=self.historical(review))
            if self.historical(review) and status["state"] == "approve" and "checks" in review:
                # An old decision with known differences must not authorize another normal ZIP.
                if (not review.get("sample_only") and
                        (not any(v != "na" for v in review["checks"]) or
                         any(v in ("diff", "unknown") for v in review["checks"]))):
                    status.update(state="review", legacy_recheck=True)
        if review.get("sample_only"):
            status["sample_only"] = True
        return status

    def historical(self, review):
        # Only completed, unversioned decisions may predate mandatory item checks.
        return (self.legacy and not self.features and not self.pose
                and "review_version" not in review and review.get("decision") == "approve")

    def inspect_contact(self, shot, version, receipt):
        record = version["contact"]
        info = record["measurement"]
        require(not self.edit and not self.pose and record == dict(
            self.placement(version), source=shot["sha256"], order=version["order"],
            background=receipt["sha256"], measurement=info), "落点检查与原稿或订单不符。")
        proposed = info["proposed"]
        require((proposed is not None) == ("candidate" in version)
                and info["sha256"] == version.get("candidate", {}).get("sha256")
                and info["baseline"] == self.data["composition"]["layout"][1],
                "落点校正记录不完整，请核对原稿。")
        shot["contact"] = info
        if proposed is not None:
            require(info["uncertain"] is False and 0 <= info["contact"] < info["edge"] <= 100
                    and info["baseline"] < proposed <= 95, "请核对台面和商品底边。")
            shot["contact_note"] = (f'原稿实体底边约 {info["contact"]}%，台面约 {info["edge"]}%，疑似悬空。'
                                    f'另存底边调至 {proposed}% 的校正版，请核对接触面、阴影和完整性。')
        elif info["uncertain"]:
            shot["contact_note"] = "无法可靠判断承托面，保留原位。请人工确认底边、阴影和遮挡。"
        else:
            shot["contact_note"] = "未发现明显悬空，保留原位。请人工确认接触面。"

    def inspect_candidate(self, shot, version, folder, framing):
        proof = version["candidate"]
        view = self.rows[shot["id"]]["view"]
        margin = quality.target(view, version.get("margin"))
        require(proof["source"] == shot["sha256"] and proof["order"] == version["order"] and
                (proof["target_pct"] == margin if self.edit else "contact" in shot),
                "校正版与原图或订单不一致，请核对工作区。")
        path = safe_path(folder, "reframed.png" if self.edit else "contact-01.png")
        if not path.is_file() or digest(data := path.read_bytes()) != proof["sha256"]:
            shot["candidate_error"] = "校正版缺失或已变化，请核对原文件。"
            return
        validate_image_bytes(data, "png")
        candidate = dict(image=str(path), sha256=proof["sha256"])
        if framing:
            if self.edit:
                candidate["framing"] = quality.measure(data, view, margin)
            else:
                x, _, width = self.data["composition"]["layout"]
                layout = [x, shot["contact"]["proposed"], width]
                candidate["framing"] = quality.measure(data, view, margin, {"layouts": [layout]})
                candidate["framing"]["summary"] = "落点校正版，需核对实际接触面"
            candidate["grade"] = quality.grade(candidate["framing"])
        if not self.edit:
            candidate["contact_adjusted"] = True
        if version.get("review", {}).get("corrected"):
            shot["original"] = {k: shot[k] for k in candidate if k in shot}
            shot.update(candidate, corrected=True)
        else:
            shot["candidate"] = candidate

    def placement(self, version):
        return dict(reference=self.ref_sha, preview=version["inputs"]["previews.json"])

    def scan(self, framing=False):
        self.history = {}
        self.latest = {}
        changed = False
        for key in self.data["selected"]:
            versions = self.data["shots"][key]
            require(versions, "缺少版本记录。")
            history = [self.inspect(key, i, v, framing) for i, v in enumerate(versions, 1)]
            require(all(prev["state"] == "reject" for prev in history[:-1]),
                    "返修前的退回记录或成片不完整，请先找回该版本的原文件。")
            self.history[key] = history
            shot = self.latest[key] = history[-1]
            if self.edit and shot["state"] in ("review", "approve", "reject"):
                changed |= self.crop_guard(versions[-1], shot)
        if changed:
            self.save()

    @staticmethod
    def crop_guard(version, shot):
        """A detected crop must survive a move to a machine without Pillow."""
        approved = shot["state"] == "approve" and not shot.get("sample_only")
        record = version.get("crop_evidence")
        if record is not None:
            require(record["order"] == version["order"] and record["sha256"] == shot["sha256"]
                    and record["framing"]["touching"], "裁切记录与当前成片或订单不符，请核实原单。")
            if shot.get("grade") != "redo":
                shot.update(grade="redo", framing=record["framing"], prior_crop=True)
        else:
            # Do not change settled pre-upgrade approvals.
            pending = shot["state"] == "review" or (approved and version.get("check_crop"))
            if not pending or shot.get("grade") != "redo":
                return False
            version["crop_evidence"] = dict(order=version["order"], sha256=shot["sha256"],
                                            framing=shot["framing"])
        if approved:
            shot.update(state="review", crop_recheck=True)
        return record is None

    def runner(self, shot, *, resume=False, expect=None):
        folder = Path(shot["workspace"])
        argv = ["--manifest", str(folder / "first.tsv"), "--out-dir", str(folder / self.dest),
                "--results", "first-results.json", "--timeout", "900", "--concurrency", "1", *self.flags]
        if resume:
            argv.append("--resume")
        if expect is None:
            argv.append("--preview")
            if self.price is not None:
                argv.extend(["--unit-price-usd", self.price])
        else:
            argv.extend(["--expect-plan", expect])
        return batch_runner.parse_args(self.edit, argv)

    def preflight(self, shot, resume=False):
        stream = io.StringIO()
        with redirect_stdout(stream):
            batch_runner.execute(self.runner(shot, resume=resume))
        preview = json.loads(stream.getvalue())
        version = self.data["shots"][shot["id"]][-1]
        require(preview["count"] == 1 and preview["items"][0]["signature"] == version["signature"]
                and preview["items"][0]["output"] == "01." + self.ext, "实际请求与原计划不匹配。")
        action = preview["items"][0]["action"]
        if resume:
            require(action in ("recover", "skip"), "无法自动恢复此项，先核对原单与计费。")
        else:
            require(action == "submit" and preview["new_submissions"] == 1, "请先核对原单。")
        return preview["plan_id"]

    def queue(self):
        current = list(self.latest.values())
        if any(s["state"] in ("layout", "recover", "compose", "review") for s in current):
            return "hold", []
        for shot in current:
            if shot["revision"] > 1 and shot["state"] == "new":
                return "repair", [shot]
        if any(s["state"] == "reject" for s in current):
            return "hold", []
        if current[0]["state"] == "new":
            return "trial", current[:1]
        return "remaining", [s for s in current if s["state"] == "new"]

    def proposal(self, *, packing=False):
        phase, queue = self.queue()
        if packing and queue:
            # Exports neither authorize nor need a preflight of unrelated future requests.
            phase, queue = "hold", []
        ids = [s["id"] for s in queue]
        jobs = [self.preflight(s) for s in queue]
        args = argparse.Namespace(**self.cfg, unit_price_usd=self.price)
        cost, _ = commerce.budget(args, [self.rows[k] for k in ids])
        token = checksum([self.data, phase, ids, jobs]) if jobs else None
        return dict(phase=phase if ids or phase == "hold" else "done", selected=ids,
                    submissions=len(jobs), photo_uploads=cost["photo_submissions"],
                    estimate=cost["total"], spec=self.cfg, plan_id=token), jobs

    def submit(self, args):
        proposal, jobs = self.proposal()
        require(jobs and args.expect_plan == proposal["plan_id"], "没有可提交项或计划已变化，请重新预览。")
        require(args.allow_upload == self.edit, "改图须明确授权上传，空景不使用上传选项。")
        for key, expected in zip(proposal["selected"], jobs):
            self.scan(framing=True)
            require(not any(s["state"] in ("recover", "layout", "compose") or s.get("crop_recheck")
                            for s in self.latest.values())
                    and (proposal["phase"] != "remaining" or next(iter(self.latest.values()))["state"] == "approve"),
                    "已有成片或订单状态变化，停止后续提交。")
            require(digest(self.ref.read_bytes()) == self.ref_sha and
                    checksum(read(self.root / "plan.json")) == self.data["plan"],
                    "原图或计划已变化，请停止并重新核对。")
            shot = self.latest[key]
            require(shot["state"] == "new" and self.preflight(shot) == expected, "任务状态已变更。")
            def mark(items):
                item, = items
                self.data["shots"][key][-1]["order"] = item.state["order"]
                self.save()
            with redirect_stdout(io.StringIO()):
                code = batch_runner.execute(self.runner(shot, expect=expected), on_planned=mark)
            if code:
                return False
        return True

    def verify_resume(self, items):
        require(len(items) == 1 and items[0].action in ("recover", "skip"), "只允许查原单。")

    def recover(self, key):
        shot = self.latest[key]
        require(shot["state"] == "recover", "只有未完成的原单可以恢复。")
        expected = self.preflight(shot, resume=True)
        with redirect_stdout(io.StringIO()):
            return batch_runner.execute(self.runner(shot, resume=True, expect=expected), on_planned=self.verify_resume) == 0

    def unique(self, shot, image):
        hashes = {shot["sha256"], image["sha256"]}
        require(not hashes & self.sources, "结果与原始素材完全相同，不能作为新成片选用。")
        for key, versions in self.history.items():
            for other, version in zip(versions, self.data["shots"][key]):
                if other is shot or other["state"] not in ("reject", "approve"):
                    continue
                require(not hashes & {other["sha256"], other.get("original", {}).get("sha256"),
                                      version.get("candidate", {}).get("sha256")},
                        "成片与已选用或已退回的版本相同，请核对原单。")

    def contact(self, args):
        """Inspect an explicitly chosen support surface. No order or original image is replaced."""
        shot = self.latest[args.item]
        require(not self.edit and not self.pose and shot["state"] == "review"
                and not shot.get("legacy_recheck") and args.expect_image == shot["sha256"],
                "请先确认有实际承托台面的待审换景原稿及其摘要。")
        version = self.data["shots"][args.item][-1]
        if "contact" in version and not shot.get("candidate_error"):
            return
        folder = Path(shot["workspace"])
        self.unique(shot, shot)
        try:
            result = subprocess.run(["node", str(creative.ROOT / "scripts/compose.cjs"),
                                     str(folder), str(self.ref), "--contact", "1"],
                                    capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("本机落点检查未完成，请核对 Node、Playwright 和 Chrome。保留原稿，不要重新下单。") from exc
        require(result.returncode == 0, "请核对构图预检、原片、背景回执、合成原稿及本机依赖。勿覆盖已有校正版。")
        info = json.loads(result.stdout)
        binding = dict(self.placement(version), source=shot["sha256"], order=version["order"],
                       background=digest(Path(shot["background"]).read_bytes()), measurement=info)
        require(version.get("contact", binding) == binding, "落点复测与已存结果不符，请保留原文件。")
        pending = dict(version, contact=binding)
        if info["proposed"] is not None:
            pending["candidate"] = dict(source=shot["sha256"], order=version["order"], sha256=info["sha256"])
            self.unique(shot, pending["candidate"])
        verified = self.inspect(args.item, shot["revision"], pending)
        require("candidate_error" not in verified, "落点校正版未能核验。")
        version.update(pending)
        self.save()

    def reframe(self, args):
        shot = self.latest[args.item]
        require(self.edit and shot["state"] in ("review", "approve") and not shot.get("corrected")
                and args.expect_image == shot["sha256"], "请核对当前服装原稿和摘要。")
        self.unique(shot, shot)
        if "candidate" in shot:
            return
        raw = Path(shot["image"]).read_bytes()
        require(digest(raw) == shot["sha256"], "原稿已变化，请重新核对。")
        data, after = quality.reframe(raw, self.rows[args.item]["view"], shot["framing"])
        version = self.data["shots"][args.item][-1]
        proof = dict(source=shot["sha256"], order=version["order"], target_pct=after["target_pct"],
                     sha256=digest(data))
        require(version.get("candidate", proof) == proof, "校正结果已变化，请保留原记录并核对。")
        self.unique(shot, proof)
        path = safe_path(Path(shot["workspace"]), "reframed.png")
        if path.exists():
            require(path.read_bytes() == data, "同名校正版已变化，请核对文件，不能覆盖。")
        else:
            write_atomic(path, data, force=False)
        version["candidate"] = proof
        self.save()

    def review(self, args):
        shot = self.latest[args.item]
        version = self.data["shots"][args.item][-1]
        image = shot
        if args.corrected:
            require(shot["grade"] != "redo", "复测疑似裁切，请先按当前摘要重新审看，补边无法恢复截断处。")
            require(args.decision == "approve" and "candidate" in shot and args.checks,
                    "请核对校正版和商品细节。退回整张请使用原稿摘要。")
            image = shot["candidate"]
            if self.edit:
                require(image["grade"] == "ready", "校正版需复测通过才能选用。")
            else:
                require(image.get("contact_adjusted"), "请核对换景校正版。")
        require((shot["state"] == "review" or (args.corrected and shot["state"] == "approve"))
                and args.expect_image == image["sha256"], "只可审核已核验的当前版本，请核对图片摘要。")
        require(self.names or not args.checks, "本方案没有逐项核对清单。")
        require(not args.sample_only or args.decision == "approve", "仅选用时可标记为示意。")
        if args.decision == "approve":
            require(image["grade"] != "redo" or args.sample_only,
                    "主体疑似裁切。请退回，或由商家明确仅选作示意后加 --sample-only。")
            self.unique(shot, image)
        creative.validate_fields(dict(note=args.note), ("note",))
        review = dict(decision=args.decision, note=args.note, sha256=image["sha256"], review_version=2,
                      order=version["order"], framing=image["framing"],
                      corrected=args.corrected or bool(shot.get("corrected")))
        if "contact" in version:
            review["contact_binding"] = checksum(version["contact"])
            if args.decision == "approve" and shot["contact"]["proposed"] is not None:
                require(args.corrected or args.sample_only, "原稿疑似悬空。请选校正版，或明确仅选作示意。")
        if args.checks:
            review["checks"] = args.checks
        if args.sample_only or shot.get("sample_only"):
            review["sample_only"] = True
        feature_checks(review, self.names, bool(self.features))
        if shot.get("legacy_recheck"):
            version["before_legacy_recheck"] = version["review"]
        elif shot.get("crop_recheck"):
            version["before_crop_recheck"] = version["review"]
        elif "review" in version:
            version["original_review"] = version["review"]
        version["check_crop"] = self.edit
        version["review"] = review
        self.save()

    def consistency(self, args):
        require(self.identity_card is not None, "当前计划没有身份卡，不能写入跨图一致性审看。")
        shots = []
        for key in self.data["selected"]:
            shot = self.latest[key]
            require(shot["state"] in ("approve", "review"), "请先逐张核对当前成片，再提交跨图一致性审看。")
            shots.append(dict(id=key, sha256=shot["sha256"]))
        names = [feature["name"] for feature in self.identity_card["locked_features"]]
        require(len(args.features) == len(names), "跨图审看须按身份卡顺序逐项填写锁定特征。")
        review = consistency_review.build(
            self.identity_card, shots, args.score,
            dict(zip(consistency_review.DIMENSIONS, args.dimensions)),
            dict(zip(names, args.features)), args.decision, args.note,
            self.identity_card["style"]["sha256"] if self.identity_card["style"] else None)
        path = safe_path(self.folder, "consistency.json")
        if path.exists():
            previous = consistency_review.validate(self.identity_card, read(path))
            if previous != review:
                archive = safe_path(self.folder, "consistency-" + previous["sha256"][:12] + ".json")
                if not archive.exists():
                    write_json(archive, previous)
                write_json(path, review)
        else:
            write_json(path, review)
        return review

    def repair(self, args):
        shot = self.latest[args.item]
        require(shot["state"] == "reject" and shot["sha256"] == args.expect_image,
                "只能返修已退回的当前版本。")
        require(not any(s["state"] in ("recover", "review", "compose") or
                        (s["revision"] > 1 and s["state"] == "new") for s in self.latest.values()),
                "请先核对其他待审、待合成或中断的原单。")
        creative.validate_fields({"instruction": args.instruction}, ("instruction",))
        self.check_background(args.instruction)
        self.add_version(args.item, args.instruction, args.min_margin)
        self.save()

    def report(self, args):
        self.scan(framing=True)
        consistency = None
        consistency_path = safe_path(self.folder, "consistency.json")
        if consistency_path.exists():
            require(self.identity_card is not None, "跨图一致性记录缺少身份卡绑定。")
            consistency = consistency_review.validate(self.identity_card, read(consistency_path))
            current = [{"id": key, "sha256": self.latest[key]["sha256"]}
                       for key in self.data["selected"] if "sha256" in self.latest[key]]
            require(current == consistency["shots"], "跨图一致性记录与当前成片摘要不一致，请重新审看。")
        packing = args.action == "pack"
        proposal, _ = self.proposal(packing=packing)
        delivery = problem = None
        complete = proposal["phase"] == "done"
        if packing and consistency and consistency["decision"] != "approve":
            problem = "跨图一致性审看尚未批准，暂不打包。"
        elif packing or (complete and args.action != "consistency") or (args.action == "preview" and any(
                shot["state"] == "approve" for shot in self.latest.values())):
            try:
                delivery = deliver(self.folder, self.latest, self.rows, self.sources,
                                   create=packing or args.action == "review",
                                   partial=not packing or getattr(args, "selected_only", False))
            except (OSError, ValueError, RuntimeError) as exc:
                problem = "请检查存储空间和交付目录权限。" if isinstance(exc, OSError) else str(exc)
        risks = delivery_checks(self.latest)
        banner = ""
        if problem:
            banner = f'<p class="warn">未打包 · {escape(problem)} 保留原单，核对后仅重试打包。</p>'
        elif delivery:
            scope = "部分选图" if delivery["omitted"] else "全部选图"
            url = escape(Path(delivery["path"]).as_uri())
            banner = (f'<p class="download"><a href="{url}" download>下载{scope} · {len(delivery["files"])} 张成片 ↓</a>'
                      '　仅含已选用成片</p>')
        elif proposal["phase"] == "done":
            banner = "<p>已完成选图。可在对话中要求打包原图，无需重新生成。</p>"
        if risks:
            lines = "".join(f'<li>{k} · {escape("，".join(v))}</li>' for k, v in risks.items())
            banner += f'<div class="warn"><b>已选图仍需留意</b><ul>{lines}</ul></div>'
        advice = self.data.get("layout_advice", [])
        if advice:
            banner += '<p class="warn">' + escape(" ".join(advice)) + '</p>'
        review = safe_path(self.folder, "review.html")
        cards = []
        for versions in self.history.values():
            for shot in reversed(versions):
                detail = ""
                if "image" in shot:
                    detail = review_details(shot)
                    if shot.get("legacy_recheck"):
                        detail += '<p class="warn">旧稿有差异或待核实，请暂停使用旧包并重新审看。</p>'
                    if shot.get("crop_recheck"):
                        detail += '<p class="warn">复测发现疑似裁切，已暂停选用。请停用旧包，退回或明确仅作示意。</p>'
                elif "studio" in shot:
                    detail = f'<a href="{escape(Path(shot["studio"]).as_uri())}">打开本机构图工作台</a>'
                tag = '<article class="pair">' if "original" in shot or "candidate" in shot else "<article>"
                cards.append(f'{tag}<div><b>{shot["id"]} · {escape(shot["title"])} · 第 {shot["revision"]} 版</b>'
                             f'<span>{("仅作示意" if shot.get("sample_only") else STATES[shot["state"]])}</span></div>{detail}'
                             f'<p>{escape(shot.get("note", self.rows[shot["id"]]["note"]))}</p>'
                             f'<details><summary>核对提示词</summary><pre>{escape(shot["prompt"])}</pre></details></article>')
        template = Template((creative.ROOT / "scripts/commerce_review.html").read_text(encoding="utf-8"))
        title = {"trial": "先试一张", "remaining": "剩余展示图", "repair": "单张返修",
                 "hold": "先处理待核对项", "done": "已完成逐张选用"}[proposal["phase"]]
        actions = proposal["selected"]
        if packing and not complete:
            title = "本次仅检查交付，继续制作前请重新预览"
        elif proposal["phase"] == "hold":
            for state, label in (("recover", "先查原单"), ("layout", "先预检构图"), ("compose", "待本机合成"),
                                 ("review", "请对照原片审看"), ("reject", "已退回，可单张返修")):
                actions = [k for k, shot in self.latest.items() if shot["state"] == state]
                if actions:
                    title = label
                    break
        names = "、".join(f'{key} {self.latest[key]["title"]}' for key in actions)
        features = "".join(f'<li><b>{escape(row["name"])}</b> · {escape(row["keep"])}</li>'
                           for row in self.features)
        identity_lock = (f"身份卡已绑定 · {self.identity_card['sha256']} · 视觉一致性评分需人工填写，"
                         f"当前 {consistency['consistency_score']} 分，状态 {consistency['decision']}。"
                         if consistency else
                         ("身份卡已绑定 · 视觉一致性评分需人工填写，7 分为最佳，6 分以上才可选用。"
                          if self.identity_card else
                         "旧版计划没有身份卡，仍按原有逐项人工审看。")
                        )
        page = template.substitute(product=escape(self.info["product"]), sku=escape(self.info["sku"]),
                                   features=f'<ol>{features}</ol>' if features else "请依次核对" + "、".join(self.names) + "。",
                                   identity_lock=escape(identity_lock),
                                   nonce=secrets.token_urlsafe(20),
                                   detail_data=details.comparison(self.latest, self.ref_sha, self.names, self.features, self.ref),
                                   photo=escape(self.ref.as_uri()), identity=escape(self.info["identity"]),
                                   focus=escape(self.info.get("focus", commerce.PROFILES[self.info["category"]][-1])),
                                   model=escape(" · ".join(v for v in self.cfg.values() if v)),
                                   delivery=banner, title=title, ids=escape(names), count=proposal["submissions"],
                                   uploads=proposal["photo_uploads"], price=escape(creative.amount(proposal["estimate"])),
                                   note=escape(proposal["estimate"]["note"]), cards="".join(cards))
        write_atomic(review, page.encode("utf-8"))
        return dict(next=proposal, current=list(self.latest.values()), review=str(review),
                    delivery=delivery, delivery_error=problem, delivery_warnings=risks,
                    features=self.features, check_names=self.names, layout_advice=advice,
                    reference_sha256=self.ref_sha,
                    identity_card_sha256=self.identity_card["sha256"] if self.identity_card else None,
                    consistency=consistency)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    def command(name):
        return sub.add_parser(name, allow_abbrev=False)
    init = command("prepare")
    init.add_argument("--select", nargs="+", required=True)
    init.add_argument("--composition", type=Path)
    init.add_argument("--min-margin", type=int, metavar="PERCENT")
    command("preview").add_argument("--regions", type=Path, help="在本机标出原片与成片对应的细节区域")
    command("pack").add_argument("--selected-only", action="store_true")
    consistency = command("consistency")
    consistency.add_argument("--score", type=int, required=True)
    consistency.add_argument("--dimensions", nargs=len(consistency_review.DIMENSIONS),
                             choices=tuple(consistency_review.VERDICTS), required=True)
    consistency.add_argument("--features", nargs="*", choices=tuple(consistency_review.VERDICTS), default=[])
    consistency.add_argument("--decision", choices=tuple(consistency_review.DECISIONS), required=True)
    consistency.add_argument("--note", required=True)
    paid = command("run")
    paid.add_argument("--expect-plan", required=True)
    paid.add_argument("--confirm-submit", action="store_true", required=True)
    paid.add_argument("--allow-upload", action="store_true")
    command("recover").add_argument("item")
    frame = command("reframe")
    frame.add_argument("item")
    frame.add_argument("--expect-image", required=True)
    contact = command("contact")
    contact.add_argument("item", help="仅用于有明确承托台面的换景原稿")
    contact.add_argument("--expect-image", required=True)
    review = command("review")
    review.add_argument("--corrected", action="store_true")
    review.add_argument("--sample-only", action="store_true", help="商家明确仅选作示意")
    review.add_argument("--checks", nargs="+", choices=tuple(quality.VERDICTS),
                        help="按预览 check_names 顺序逐项核对")
    review.add_argument("item")
    review.add_argument("decision", choices=("approve", "reject"))
    review.add_argument("--note", required=True)
    review.add_argument("--expect-image", required=True)
    repair = command("repair")
    repair.add_argument("item")
    repair.add_argument("--min-margin", type=int, metavar="PERCENT")
    repair.add_argument("--expect-image", required=True)
    repair.add_argument("--instruction", required=True)
    argv = sys.argv[1:]
    # Old clients could put --checks and four verdicts before the shot ID.
    if "--checks" in argv:
        i = argv.index("--checks")
        end = i + 1
        while end < len(argv) and argv[end] in quality.VERDICTS:
            end += 1
        if end < len(argv) and re.fullmatch(r"C[1-9][0-9]*", argv[end]):
            argv = argv[:i] + argv[end:] + argv[i:end]
    args = parser.parse_args(argv)
    try:
        root = creative.local_path(args.workspace)
        require(root.is_dir() and root != creative.ROOT and creative.ROOT not in root.parents,
                "请指定安装目录外的原套图工作区。")
        ok = True
        with locked(root / ".commerce"):
            campaign = Campaign(root, args.reference)
            if args.action == "prepare":
                campaign.prepare(args.select, args.composition, args.min_margin)
            else:
                campaign.open()
                campaign.scan(framing=args.action in ("review", "reframe", "run", "repair"))
                if hasattr(args, "item"):
                    require(args.item in campaign.latest, "请使用已选择的展示图编号。")
                if args.action == "preview" and args.regions:
                    details.annotate(args.regions, campaign.latest, campaign.ref_sha, campaign.names)
                elif args.action == "run":
                    ok = campaign.submit(args)
                elif args.action == "recover":
                    ok = campaign.recover(args.item)
                elif args.action == "contact":
                    campaign.contact(args)
                elif args.action == "reframe":
                    campaign.reframe(args)
                elif args.action == "review":
                    campaign.review(args)
                elif args.action == "consistency":
                    campaign.consistency(args)
                elif args.action == "repair":
                    campaign.repair(args)
            report = campaign.report(args)
            ok = ok and not report["delivery_error"]
        print(json.dumps(dict(ok=ok, **report), ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))
        return 0 if ok else 1
    except (OSError, KeyError, TypeError, IndexError, AttributeError):
        parser.error("工作区或记录不完整，请保留现场并核对原计划。")
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
