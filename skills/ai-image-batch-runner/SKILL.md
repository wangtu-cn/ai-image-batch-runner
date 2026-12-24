---
name: ai-image-batch-runner
description: Generate and edit images in batches from prompt manifests. Defaults to the Xingtu AI image API and gpt-image-2.6-sunburst. Use for a first sample, low-quality drafts, or high-quality edits of approved drafts.
---

# AI Image Batch Runner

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
  --manifest examples/manifest.tsv \
  --out-dir /path/to/workspace/generated
```

For a user-supplied batch, verify which manifest to run and confirm its size, quality, and concurrency with the user when these affect cost or output. Generation defaults to `--size 1024x1536 --quality low --concurrency 2`. If installed, `image-prompt-director` can help prepare prompts before a batch.

## Edit Approved Drafts

Use a three-column tab-separated manifest without a header: `prompt-file<TAB>draft-image<TAB>output-file`. Draft paths are relative to the manifest unless `--image-dir` is set.

```bash
python3 scripts/run_image_edit_batch.py \
  --manifest /path/to/final-edit-manifest.tsv \
  --out-dir /path/to/workspace/final
```

Editing defaults to `--size 2048x3072 --quality high --concurrency 2` and submits the approved draft as the reference image. When refining an approved draft, specify which composition, subjects, palette, and text-safe areas to preserve.

## After a Run

- Check `batch-results.json` and confirm the expected images exist and open. For approved reruns, use `--skip-existing` to preserve saved images. Use `--force` only for intentional overwrites.
- Report each item's actual `delivery` (`url` or `b64_json`) and the stage of any failure. `api_seconds` measures the POST through the full API response. `download_seconds` includes download retries and image validation. `elapsed_seconds` covers the whole item. `download_attempts` includes the first GET. `cos_delivery` is recorded only when the gateway confirms COS. Missing timing for skipped or unsubmitted items is expected.
- If the API rejects authentication or the model, report the error without exposing credentials. Confirm the key is for image generation and check access to the selected model before retrying.
- Use `visual-continuity-qa` if installed and relevant. Keep private config, prompts, and request logs out of deliverables.
