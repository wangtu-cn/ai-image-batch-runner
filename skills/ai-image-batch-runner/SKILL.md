---
name: ai-image-batch-runner
description: Generate and edit images in batches from prompt manifests. Defaults to the Xingtu AI image API and gpt-image-2.6-sunburst. Use for first samples, batch drafts, approved edits, version checks, interrupted batch recovery and image speed diagnostics. 支持批量生图、批量改图、继续上次任务、只补下载、查版本和排查生图慢、同图多版和参考图复用。
---

# AI Image Batch Runner v1.1.1

## Route the request first

- “什么版本 / 检查安装” — run `python3 scripts/runner_info.py` in this installed directory. Show version, path, Python, and missing or mismatched files. If incomplete, stop and advise updating the whole skill together. This checks local files only. Never infer the latest remote version or account readiness.
- “这批图为什么慢” — run `python3 scripts/runner_info.py --diagnose /path/to/batch-results.json` on the relevant existing report. Explain the measured stages and failures. Never generate a paid test image for diagnostics without authorization.
- “继续上次 / 只补下载 / 断网了” — follow Recovery below. Identify the original project, manifest, output directory and mode. Clarify if multiple batches match. Never interpret a request to recover files as authorization for new generation.
- For new Xingtu work use `--async` with the original scripts for recoverable URL delivery. The bare CLI remains synchronous for backward compatibility. Other providers or explicitly requested inline responses use synchronous mode. Never silently fall back after submission.

## First Use

The default provider is Xingtu AI at https://www.xingtudeep.cloud, with API base `https://www.xingtudeep.cloud/v1`. Both scripts use `gpt-image-2.6-sunburst` by default. Use `--model gpt-image-2.6-flare` when the provider supports it and the user prefers faster iteration.

1. Run `python3 scripts/provider_config.py --check` from the installed skill directory. This only checks local configuration.
2. If setup is needed, tell the user to obtain their image-specific API key from Xingtu AI. Give them the actual installed path to `scripts/provider_config.py` so they can run `python3 "<absolute-path-to-provider_config.py>"` in their own terminal on macOS or Linux. The prompt hides the key as they type. On Windows, guide them to set the `XINGTU_IMAGE_API_KEY` user environment variable locally and restart Codex if needed for it to see the setting.
3. Ask the user to say when setup is complete. Never ask them to paste the key into chat, pass it as a command argument, or reveal the private config. The setup command creates `~/.config/ai-image-batch-runner.env` with mode `600` and leaves any existing config intact.
4. Run the local check again. Start with the user's first prompt or use the bundled one-image example when the user asks for a test. Validate the single-image result before scaling up a batch.

The dedicated `XINGTU_IMAGE_API_KEY` setting is always routed to Xingtu and takes precedence over generic API settings. To use another OpenAI-compatible API, supply both `OPENAI_BASE_URL` (including its API prefix) and `OPENAI_API_KEY` together in the process environment or the same private file, with no Xingtu key configured. Use `--env-file` to select an alternative private config for a batch. A standalone `OPENAI_API_KEY` does not fall back to Xingtu.

## Image delivery

Use the bundled scripts for both generation and edits. Update the entire skill directory together. The scripts use Python 3.9+ and the standard library.

- Leave `--response-format auto` in place for normal runs. It requests `response_format=url` for the Xingtu HTTPS bases `www.xingtudeep.cloud/v1` and `xingtudeep.cloud/v1`. Other providers receive no response_format field unless requested.
- To override the provider default, use `--response-format url` for a link, `b64_json` for inline bytes, or `omit` to send the original request without the field. `--output-format` still chooses the image file format.
- The runner accepts either URL or Base64 results. It downloads signed HTTPS links without the API key, validates the image and saves it under the manifest filename. Never print, persist or share signed URLs. Keep the private config and API key out of downloads.
- After a transient download failure, retry only the original GET (up to three retries, handled by the runner). Never automatically repeat a paid generation or edit POST. For HTTP 424, a timeout, or a failure during download or save, check the provider record and obtain approval before any new billable submission. A missing file alone does not prove that generation failed.

## Batch Generation

Use a tab-separated manifest without a header. Each row has two columns: `prompt-file<TAB>output-file`. Prompt paths are relative to the manifest unless `--prompt-dir` is set. Output paths are relative to `--out-dir`.

The following command uses the built-in one-image sample. Run it from the installed skill directory and choose an output path in the user's workspace.

```bash
python3 scripts/run_image_batch.py \
  --async --manifest examples/manifest.tsv \
  --out-dir /path/to/workspace/generated
```

For a user-supplied batch, verify which manifest to run and confirm its size, quality, and concurrency with the user when these affect cost or output. Generation defaults to `--size 1024x1536 --quality low --concurrency 2`. If installed, `image-prompt-director` can help prepare prompts before a batch.

## Edit Approved Drafts

Use a three-column tab-separated manifest without a header: `prompt-file<TAB>draft-image<TAB>output-file`. Draft paths are relative to the manifest unless `--image-dir` is set.

```bash
python3 scripts/run_image_edit_batch.py \
  --async --manifest /path/to/final-edit-manifest.tsv \
  --out-dir /path/to/workspace/final
```

Editing defaults to `--size 2048x3072 --quality high --concurrency 2` and submits the approved draft as the reference image. When refining an approved draft, specify which composition, subjects, palette, and text-safe areas to preserve.

## Optional reference reuse

When several edits in the same batch use the same reference, offer `--async --reuse-references` for Xingtu gpt-image models. Use it only when temporary reference storage is authorized. Explain that Xingtu stores the uploaded asset privately, normalizes it (JPEG re-encoding, WebP to PNG), and charges each edit separately. The handle lasts about 30 minutes. Object retention follows service policy. Do not claim file deletion at expiry. Single-use references and default runs use multipart.

The runner groups identical reference bytes among new submissions only, uploads serially and keeps handles in memory within one run. Upload limit 8 MiB, 8192 px per edge, 12 megapixels. If a reference fails or expires, keep the journal, respect the reported retry delay and review remaining items. Never expose handles or silently switch modes. Recovery does not upload, even with this flag.

## Recovery

1. Reuse the original command, inputs, model, size, quality, account, output directory and submission mode. Remove any overwrite or skip flags and add `--resume`. Example for a batch originally run with the example above:

   ```bash
   python3 scripts/run_image_batch.py --async --manifest examples/manifest.tsv --out-dir /path/to/workspace/generated --resume
   ```

2. This operation never submits a generation or edit. For Xingtu async it looks up the original job by ID or by the locally recorded order UUID and retrieves the full-size image. Keep the private `.image-batch/` directories beside outputs. Never delete records to retry. A prior approved replacement can finish only if the old file is unchanged. Do not change the output path to bypass a blocked job.
3. Report verified local files, recovered images, planned but unsent items, and unresolved orders separately. Inspect each row even when exit status is 1. A missing receipt, HTTP 404, expired result, timeout, unknown charge or failed job needs reconciliation. Never treat these as free. Synchronous jobs and pre-v1.1 jobs without receipts cannot be retrieved by this runner. Do not promise recovery based on idempotency retention alone.
4. Only within explicit authorization to generate the remaining items, use the original command with `--submit-pending` instead of `--resume`. This can incur fees. It selects matching recorded plans that never reached submission and writes `pending-results.json`. Its count covers only that selection. Reconcile the whole manifest again with `--resume`. If the task or output changed, stop and review.
5. Use `--skip-existing` only for separately approved runs, as untracked missing files can trigger paid generation. Use `--force` only for an explicitly requested new paid replacement. Neither can resubmit a known unresolved item. After 401 or 403 check access and review in-flight results before continuing.

## Progress and speed diagnosis

- Use stderr item numbers and elapsed time to report stages in the user's language. Tell the user when uploading, accepted, queued, running, downloading or saving. Never guess a percentage or describe submission time as model time.
- Use `dominant_stage_counts` and `possible_slow_transfers` to prioritize investigation. The latter flags at least 64 KiB in at least 5 seconds at less than 256 KiB/s. This heuristic includes waits and cannot prove network fault.
- `reference_bytes` is the original image size. When sharing a reference, distinguish local `reference_wait_seconds` from the uploader's `reference_upload_seconds` and `reference_upload_bytes`. `request_bytes` measures the separate job body.
- `submit_seconds` is the original async POST through receipt, including connection, transfer and gateway acceptance. `submit_attempt_seconds` is observed time without a valid receipt. `lookup_seconds` measures lookup by order. `poll_seconds` includes polling intervals for this invocation. Server timing can overlap these waits.
- Compare `elapsed_seconds` for this invocation with `order_elapsed_seconds` including offline gaps. Use `previous_attempts` for earlier checkpoints. Prior runs can be partial. Never add copied submission timings twice or infer zero for unavailable fields.

## After a Run

- Verify that the requested outputs actually open. Use the report path printed by the runner. Keep private config, prompts, task journals, signed URLs and logs out of deliverables.
- Report the actual delivery and failure stage. `api_seconds` includes the sync response or the current async wait and polling. On resume it measures the new retrieval attempt only. `download_seconds` includes GET retries and validation. `save_seconds` covers local publication. `wall_seconds` measures this batch invocation. Never sum concurrent items as wall time.
- Diagnostics summarize successful non-skipped items only. Include sample size, failures and stage medians. Server timing is optional and overlaps API waiting. Compare like-for-like sizes, quality, model, operation and concurrency. Prefer the original report for speed analysis. Use a separate `--results` path if an earlier report must be retained.
- Use `visual-continuity-qa` if installed and relevant.
