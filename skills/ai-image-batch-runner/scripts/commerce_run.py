"""Run selected marketing shots through the existing runner, with a first-shot review gate."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from html import escape
import io
import json
from pathlib import Path
import re
import sys
import uuid
from string import Template

import batch_runner
import commerce_quality as quality
from commerce_delivery import deliver
import commerce_plan as commerce
import creative_plan as creative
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
        self.sources = {asset["sha256"] for asset in plan["assets"].values()}
        self.edit = self.info["category"] == "garment"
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

    def prepare(self, selected, composition, margin=None):
        require(len(set(selected)) == len(selected) and set(selected) <= self.rows.keys(),
                "请选择不重复的可用 C 编号，第一项为试稿。")
        require(self.edit == (composition is None), "换景须附本地构图文件，服装改图不用构图文件。")
        for key in selected:
            quality.target(self.rows[key]["view"], margin)
        self.data = dict(plan=checksum(self.plan), selected=selected, shots={k: [] for k in selected},
                         composition=None if self.edit else layout_for(composition))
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
        title, direction = commerce.VIEWS[view]
        shot = dict(title=title, check=info.get("focus", info["identity"]), visual=direction)
        brief = dict(product=info["product"], goal=info["channel"] + " · 营销展示示意",
                     reason="沿用套图计划，先审看样张。", identity=info["identity"],
                     style=info.get("style", "自然柔光，保留商品原色和结构。"),
                     category="garment" if self.edit else "object", model=self.cfg["model"],
                     scene="fashion" if self.edit else "relight", shots=[shot])
        if self.edit:
            brief["presentation"] = view
            shot["visual"] += quality.direction(view, margin)
            shot["visual"] += "单张完整商品摄影，不拼图，不增加商品、文字、水印或配件。"
        else:
            comp = self.data["composition"]
            brief.update(cutout=comp["cutout"], protect=comp["protect"], presentation="tabletop")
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
                             inputs=self.inputs(folder), correction=correction, margin=margin))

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
        if "review" in version:
            review = version["review"]
            require(review["sha256"] == status["sha256"] and review["decision"] in ("approve", "reject")
                    and review["order"] == receipt["order"], "审看记录与当前成片或回执不匹配。")
            status.update(state=review["decision"], note=review["note"])
        return status

    def placement(self, version):
        return dict(reference=self.ref_sha, preview=version["inputs"]["previews.json"])

    def scan(self, framing=False):
        self.history = {}
        self.latest = {}
        for key in self.data["selected"]:
            versions = self.data["shots"][key]
            require(versions, "缺少版本记录。")
            history = [self.inspect(key, i, v, framing) for i, v in enumerate(versions, 1)]
            require(all(prev["state"] == "reject" for prev in history[:-1]),
                    "返修前的退回记录或成片不完整，请先找回该版本的原文件。")
            self.history[key] = history
            self.latest[key] = history[-1]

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
            self.scan()
            require(not any(s["state"] in ("recover", "layout", "compose") for s in self.latest.values())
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

    def review(self, args):
        shot = self.latest[args.item]
        require(shot["state"] == "review" and args.expect_image == shot["sha256"],
                "只可审核已核验的当前版本，请核对图片摘要。")
        if args.decision == "approve":
            require(shot["sha256"] not in self.sources, "结果与原始素材完全相同，不能作为新成片选用。")
            require(all(prev.get("sha256") != shot["sha256"] for versions in self.history.values()
                        for prev in versions if prev["state"] == "reject"),
                    "成片与已退回的版本相同，请核对原单。")
            require(all(s.get("sha256") != shot["sha256"] or s["state"] != "approve"
                        for s in self.latest.values()), "不同拍法出现完全相同的成片，请先复核。")
        creative.validate_fields(dict(note=args.note), ("note",))
        output = Path(shot.get("background", shot["image"]))
        receipt = load_state(journal_path(output))
        self.data["shots"][args.item][-1]["review"] = dict(
            decision=args.decision, note=args.note, sha256=shot["sha256"], order=receipt["order"],
            framing=shot["framing"])
        self.save()

    def repair(self, args):
        shot = self.latest[args.item]
        require(shot["state"] == "reject" and shot["sha256"] == args.expect_image,
                "只能返修已退回的当前版本。")
        require(not any(s["state"] in ("recover", "review", "compose") or
                        (s["revision"] > 1 and s["state"] == "new") for s in self.latest.values()),
                "请先核对其他待审、待合成或中断的原单。")
        creative.validate_fields({"instruction": args.instruction}, ("instruction",))
        self.add_version(args.item, args.instruction, args.min_margin)
        self.save()

    def report(self, args):
        self.scan(framing=True)
        packing = args.action == "pack"
        proposal, _ = self.proposal(packing=packing)
        delivery = problem = None
        complete = proposal["phase"] == "done"
        if packing or complete or (args.action == "preview" and any(
                shot["state"] == "approve" for shot in self.latest.values())):
            try:
                delivery = deliver(self.folder, self.latest, self.rows, self.sources,
                                   create=packing or args.action == "review",
                                   partial=not packing or args.selected_only)
            except (OSError, ValueError, RuntimeError) as exc:
                problem = "请检查存储空间和交付目录权限。" if isinstance(exc, OSError) else str(exc)
        banner = ""
        if problem:
            banner = f'<p class="warn">未打包 · {escape(problem)} 保留原单，核对后仅重试打包。</p>'
        elif delivery:
            scope = "部分选图" if delivery["omitted"] else "全部选图"
            url = escape(Path(delivery["path"]).as_uri())
            banner = (f'<p class="download"><a href="{url}" download>下载{scope} · {len(delivery["files"])} 张原图 ↓</a>'
                      '　仅含已选用成片</p>')
        elif proposal["phase"] == "done":
            banner = "<p>已完成选图。可在对话中要求打包原图，无需重新生成。</p>"
        review = safe_path(self.folder, "review.html")
        cards = []
        for versions in self.history.values():
            for shot in reversed(versions):
                detail = ""
                if "image" in shot:
                    check = shot["framing"]
                    url = escape(Path(shot["image"]).as_uri())
                    detail = f'<a href="{url}" target="_blank" rel="noopener"><img alt="候选成片" src="{url}"></a>'
                    detail += (f'<div class="measure {check["status"]}"><b>{escape(check["summary"])}</b>'
                               f'<div>{escape(check["detail"])}</div></div>')
                elif "studio" in shot:
                    detail = f'<a href="{escape(Path(shot["studio"]).as_uri())}">打开本机构图工作台</a>'
                cards.append(f'<article><div><b>{shot["id"]} · {escape(shot["title"])} · 第 {shot["revision"]} 版</b>'
                             f'<span>{STATES[shot["state"]]}</span></div>{detail}'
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
        page = template.substitute(product=escape(self.info["product"]), sku=escape(self.info["sku"]),
                                   photo=escape(self.ref.as_uri()), identity=escape(self.info["identity"]),
                                   focus=escape(self.info.get("focus", commerce.PROFILES[self.info["category"]][-1])),
                                   model=escape(" · ".join(v for v in self.cfg.values() if v)),
                                   delivery=banner, title=title, ids=escape(names), count=proposal["submissions"],
                                   uploads=proposal["photo_uploads"], price=escape(creative.amount(proposal["estimate"])),
                                   note=escape(proposal["estimate"]["note"]), cards="".join(cards))
        write_atomic(review, page.encode("utf-8"))
        return dict(next=proposal, current=list(self.latest.values()), review=str(review),
                    delivery=delivery, delivery_error=problem)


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
    command("preview")
    command("pack").add_argument("--selected-only", action="store_true")
    paid = command("run")
    paid.add_argument("--expect-plan", required=True)
    paid.add_argument("--confirm-submit", action="store_true", required=True)
    paid.add_argument("--allow-upload", action="store_true")
    command("recover").add_argument("item")
    review = command("review")
    review.add_argument("item")
    review.add_argument("decision", choices=("approve", "reject"))
    review.add_argument("--note", required=True)
    review.add_argument("--expect-image", required=True)
    repair = command("repair")
    repair.add_argument("item")
    repair.add_argument("--min-margin", type=int, metavar="PERCENT")
    repair.add_argument("--expect-image", required=True)
    repair.add_argument("--instruction", required=True)
    args = parser.parse_args()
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
                campaign.scan(framing=args.action == "review")
                if hasattr(args, "item"):
                    require(args.item in campaign.latest, "请使用已选择的展示图编号。")
                if args.action == "run":
                    ok = campaign.submit(args)
                elif args.action == "recover":
                    ok = campaign.recover(args.item)
                elif args.action == "review":
                    campaign.review(args)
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
