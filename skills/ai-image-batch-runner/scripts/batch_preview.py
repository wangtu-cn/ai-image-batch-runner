"""A read-only view of exactly the jobs selected by the runner."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import json
import re
from urllib.parse import urlsplit

from batch_state import digest
from image_delivery import XINGTU_BASES
from provider_config import XINGTU_BASE_URL
from runner_info import VERSION


def add_preview(parser):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", action="store_true", help="Plan locally without credentials, writes or API calls")
    mode.add_argument("--expect-plan", help="Stop before submission if the preview ID no longer matches")
    parser.add_argument("--unit-price-usd", help="Preview only, estimated USD per new image")
    parser.add_argument("--preview-base-url", help="Preview only, public provider API base (defaults to Xingtu)")


def validate_preview(parser, args):
    if args.expect_plan is not None and not re.fullmatch("[a-f0-9]{64}", args.expect_plan):
        parser.error("Invalid --expect-plan, run --preview again")
    if not args.preview and (args.unit_price_usd is not None or args.preview_base_url is not None):
        parser.error("--unit-price-usd and --preview-base-url require --preview")
    if args.unit_price_usd is not None and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", args.unit_price_usd):
        parser.error("Expected a non-negative USD unit price with up to 8 decimal places")
    if args.preview_base_url is not None:
        url = urlsplit(args.preview_base_url)
        if (url.scheme != "https" or not url.hostname or url.username is not None or url.query
                or url.fragment or "\\" in args.preview_base_url or any(c.isspace() for c in args.preview_base_url)):
            parser.error("Use a public HTTPS API base without credentials or parameters")
    else:
        args.preview_base_url = XINGTU_BASE_URL


def plan_id(args, items, report):
    # Bind the approval to input bytes, endpoint, output locations, overwrite and upload decisions.
    snapshot = [VERSION, str(report), str(args.env_file.resolve()), args.asynchronous, args.resume, args.submit_pending, args.force,
                args.skip_existing, getattr(args, "reuse_references", False),
                [[i.signature, str(i.output), i.action, i.replace_digest,
                  i.state.get("order") if i.state else None] for i in items]]
    return digest(json.dumps(snapshot, sort_keys=True).encode())


def estimate(args, base, count):
    if not count:
        return dict(source="no_new_submissions", estimated_total_usd="0", unit_price_usd=None,
                    note="不会新提交图片。原有订单是否扣费请核对账单。")
    if args.unit_price_usd is not None:
        unit = args.unit_price_usd
        source = "user"
        note = "按提供的每张单价估算，实际以账户账单为准。"
    elif (base.lower() in XINGTU_BASES and args.asynchronous and args.model == "gpt-image-2.6-sunburst"
          and args.size == "1024x1536" and args.quality == "low" and args.output_format == "png"):
        unit = "0.201"
        source = "xingtu_sample_2026-12-24"
        note = "按星途 2026-12-24 同规格历史样本折扣前金额估算。未查询账户价格，实际以账单为准。"
    else:
        return dict(source="unknown", estimated_total_usd=None, unit_price_usd=None,
                    note="单价未知，可提供每张美元单价再估算。")
    return dict(source=source, estimated_total_usd=format(Decimal(unit) * count, "f"),
                unit_price_usd=unit, note=note)


def preview(args, base, items, report, shared):
    actions = Counter(i.action for i in items)
    count = actions["submit"]
    cost = estimate(args, base, count)
    total = cost["estimated_total_usd"]
    label = "费用待确认" if total is None else f"预计 {total} 美元"
    review = [i.index for i in items if i.action in ("blocked", "verify", "pending", "recover")]
    reminder = f"另有 {len(review)} 项待核对或恢复，见逐行状态。" if review else ""
    extra = dict(aspect_ratio=args.aspect_ratio, protocol="generateContent") if args.gemini else {}
    return dict(**extra, version=VERSION, preview=True, review_rows=review, submitted=0, plan_id=plan_id(args, items, report),
                operation="edit" if args.edit else "generate", model=args.model, size=args.size,
                quality=args.quality, output_format=args.output_format, asynchronous=args.asynchronous,
                provider="xingtu" if base.lower() in XINGTU_BASES else "custom",
                count=len(items), new_submissions=count, skipped=actions["skip"], actions=dict(actions),
                replacements=sum(bool(i.replace_digest) for i in items if i.action == "submit"),
                temporary_uploads=len(shared), cost=cost,
                message=f"仅预览，已提交 0 张。计划新提交 {count} 张，跳过 {actions['skip']} 张，{label}。{reminder}{cost['note']}",
                items=[dict(row=i.index, output=str(i.output.relative_to(args.out_dir)), action=i.action, signature=i.signature)
                       for i in items])
