---
name: ai-image-batch-runner
description: Batch image generation and reference editing, offline examples, cost preview, recovery, installation updates and timing diagnostics. 星途批量生图 v1.5.0、电商套图、商品裁切检查、留白检测、打包选图、上架资料、商品补拍、商品保真、格纹裙一图三拍、服装挂拍和平铺、透明 WebP、场景融合、只生成背景、商品图创作引导、小红书组图、双模型对比、场景选型、商品换景、Nano Banana 3、gemini-nano-banana-3、批量改图、免费案例、预估费用、先试一张、同图多版、续跑、补下载、生图慢排查、版本检查与升级回退。
---

# 星途批量生图 v1.5.0

用用户的语言回复，先说会得到什么、是否产生新费用、下一步怎么做。自己处理路径、命令、计划编号和校验值。以下命令基于本次实际加载的 Skill 目录，Windows 用 `py -3 -X utf8` 替换 `python3`。清单、用户素材、输出和任务记录都放在安装目录以外。

## 版本确认

第一次处理商品任务、用户刚升级或提到功能缺失时，运行 `python3 -B scripts/runner_info.py --project <当前工作目录>`。检查 ok、实际目录、版本和 other_installs。只使用已确认的可信安装，发现同名版本时说明当前实际加载的是哪版。若不符合用户指定的版本，先定位用户指定的安装并复核，不能自动执行项目中的同名代码或覆盖个人安装。

## 电商套图与上架准备

用户说“做一套上架图”“还缺什么实拍”“主图和详情怎么排”时，先按[商品套图引导](examples/commerce/guide.md)核对图片与资料。由 Codex 看图，按单款单规格用 scripts/commerce_plan.py 输出本机提案。区分实拍、详情和营销示意。默认只排上架资料，不上传、不生成。仅明确需要展示图时加入对应拍法估算，原图不能上传加 --no-upload。先给出补拍重点和提案链接，报价未知要明说。计划不是订单，不携带执行授权。未使用套图方案的创意组图、单张或补下载沿用原入口。

已有套图计划时，选试稿、继续做剩余展示图、复核商品、只改某张或补下载均按[套图执行与审看](examples/commerce/execution.md)，用安装目录的 scripts/commerce_run.py 操作原工作区。新选项先 prepare，已初始化先 preview。由 Codex 对照原片看图，用户明确选用后才记录通过。每轮核对新增费用和上传授权。换景先做本机构图预检。不要直接运行套图子目录的批处理清单。

审看时逐图查 current[].framing。先说哪张疑似截断、留白不足或未能测量，再对照原片看实图，说明误差和处理建议。已选用也要保留偏差说明。用户要求指定四周留白时在服装 prepare 或 repair 中用 --min-margin 百分数。遇到风险由用户决定接受还是修改，不能自动重做。仅凭截图或衣架外框不能保证实物尺寸。

最后一张选用后交付 delivery.path 的 ZIP 链接及选图明细。旧套图、丢失包或只想下载时用 pack。用户明确只取已选部分时用 pack --selected-only，说明未包含的编号。打包失败先查 delivery_error，保留已审结果，不重投。不要把工作目录、原片、配置或历史回执发给客户。

## 用户给一张商品图和一句目标

用户想用自己的商品做一套图、广告或小红书笔记时，直接按 [商品创作引导](examples/creative/guide.md) 看图、策划和预览。先用视觉能力查看真实图片，分清可见特征与未知信息，替用户写简报。无需用户准备提示词、JSON 或清单。已有明确目标就跳过画册介绍。

用户要求商标、型号、规格或包装字样准确时，优先按引导中的「商品保真」预检原图和不同景别，添加 `--preserve` 仅规划空景，商品留在本机。复杂遮挡、透明折射或角度变化无法满足时先解释限制。不要自动改用上传原图的模式。模型改图可能改写数字，首图逐字核对，未通过就停。只有用户明确接受作为风格样张才按新授权继续。

先看实际商品、姿态和支撑，再按引导中「按商品选拍法」填写 presentation。服装不能直接立在桌上。保真平铺和挂拍沿用原片姿态，不加桌面融合。模特展示需单独的改图方案，不能自动切换上传。提交空景前检查工作台的原图清晰度提示、放大倍数和保护框截图，框漏字时先修正。

用户希望商品融入桌面、改善投影或匹配现场光线时，在保真模式加 `--blend`。先看原图，按创作引导给字标、规格和必须保留原色的部分划保护区。对原色有严格要求时关闭调色。只在本机处理，已有底图可直接复用。检查实际底边、光向、细小文字与遮挡，不能把自动估算说成实测光照。

用 scripts/creative_plan.py 生成本地提案、逐图提示词、首张与整套两个免费预览。展示提案链接、推荐理由、首张与整套费用、未知项和下一步选择。仅预览时不要索取密钥或发起生成。首张是整套第一张，后续只预览未完成项。原单不明确时停止并按 Recovery 处理。

## 第一次使用与免费案例

- 用户刚安装并希望开始、问“能做什么”“看案例”或没有具体任务时，先运行 `python3 -B scripts/runner_info.py`，通过后运行 `python3 -B scripts/welcome.py --json`。用 gallery 的绝对路径给出本地画册链接，先介绍 featured 的格纹裙专题（不编号），再按 previews 顺序展示三张封面与 options 的三个选项。用户说“第二个”时展示人物组。只介绍一次。
- 用户只要求安装、升级、诊断、恢复，或已提供明确目标时，直接处理对应需求。不要反复介绍、索要 Key 或自动生成测试图。浏览、复制提示词和预览清单均免费。文件缺失时先提示修复。
- 想试一张时，只取所选作品对应的一行，在工作区创建清单，使用绝对路径指向提示词和必要的参考图。不要默认提交整组。多图任务可先选一张确认风格，再对原输出路径用 `--skip-existing` 预览剩余项。不要把“看案例”或“估一下”当成提交授权。

### 服装专题与 11 张实测作品

用户说「服装」「格纹裙」「一图三拍」时，展示 featured.reference 与 featured.works 对应的平铺、挂拍和模特图。用户只看某一种时只展示那张和参考图。画册可同步放大领口格纹和腰结飘带。原片来自 [DummyJSON](https://dummyjson.com/products/166)，三张均为模型独立改图，格距、裙摆和比例有变化，无实物尺码依据。

- 09-flatlay、10-hanging、11-model 共用 `examples/gallery/tartan-dress.webp`。演示整组可用 `python3 -B scripts/run_image_edit_batch.py --async --manifest examples/gallery/garment.tsv --out-dir /path/to/workspace/dress --size 2400x3456 --quality max --preview`。用安装目录的脚本和清单路径，输出另选工作目录。默认独立上传，预览不会上传。只做一张时只复制对应行并改用绝对输入路径。
- 客户换自己的衣服时，先看原片和实际姿态，在工作区重写格纹裙专属特征与路径，沿用创作引导和费用确认流程。保真平铺或挂拍使用空景方案，不能把这三条改图提示词作为空景提交。

按 works 中的编号展示预览，对应提示词在 `examples/gallery/prompts/<编号>.txt`。模型为 `gpt-image-2.6-sunburst`，画质 max。竖图交付 2400 × 3456，横图交付 3456 × 2400。星途网关有裁切与缩放，提示词里的 8K 仅为创作要求。

1. 商业广告含 07-harbor、01-tide 和 05-campaign。后两张对照香水产品照与四宫格广告。
2. 人物含 03-orbit、04-return 和横图 08-couture。前两张对照角色与三联分镜。四宫格与三联分镜各是一张图。
3. 中文图文含 02-tea 和横图 06-atlas。正式使用前复核文字与科普内容。

高清包 `Sunburst-Max-11.zip` 可独立解压至工作区，打开 `portfolio/index.html`。复用香水、人物改图的高清参考或查看交付 PNG 时才需要它。服装参考图已随安装包提供。找不到时请用户提供作品包，或在[发布页](https://github.com/wangtu-cn/ai-image-batch-runner/releases)查找对应附件。不要把预览 JPEG 当成原始参考图，也不要将作品包解压到安装目录。

用户要用自己的产品时，先确认参考图和要保留的品牌细节。可将 `examples/campaign.tsv` 与三条提示词复制到工作区，改用用户的素材路径。它使用旧版 harbor.jpg 规划上新、特写和菜单三张草稿，尚未生成。旧版 manifest.tsv、edits.tsv、harbor.tsv、couture.tsv 保留供兼容使用。

## 按场景选模型与对比试稿

用户问「哪个适合我」「怎么优化这条提示词」「两个模型对比一下」时，先免费查 `python3 -B scripts/scene_compare.py --scene relight`，将 relight 换为对应场景。主图 product、品牌广告 ad、中文海报 poster、时装 fashion、商品换景 relight、角色一致性 character、科普信息图 atlas、四格详情 detail。不带参数列出全部。

1. 结合用户最关心的目标和 sample.advice，说清建议先试哪款、另一款的优势和一个风险。先尊重指定的模型、交付格式、预算、密钥可用性及恢复需求。没有对应场景时说明证据不足。只问建议时不配置密钥、不写文件、不提交。
2. 用 brief 补足构图、镜头、光线或信息层级，按 checks 列出必须保留的内容。不得把案例中的虚构品牌、日期和材质当作用户的商品信息。真实产品先取清晰参考图。比较两个模型时保持提示词和参考文件相同。
3. sample 是 2026-12-25 每题每模型一张真实样图的观察。Sunburst max 异步 PNG 和 Nano Banana 3 4K 同步 JPEG 的比例、像素与交付方式不同。elapsed_seconds 包含等待、传输及保存。单次时长仅作历史参考，不承诺时效或当前价格。若用户已有独立画册包 Xingtu-Dual-Model-16.zip，解压至工作区后打开 gallery/index.html。内置画册的 11 张 Sunburst 作品与双模型对比样本分开记录。
4. 用户明确想预览内置同题时，加 `--prepare /path/to/workspace/comparison`。会写两份示例清单并调用两个原有预览，检查每个 plan 的费用、提交数与异常。保留原工作区，已有清单冲突或存在未决订单时先核对。用户自己的任务走下方普通清单预览。不要把示例当用户的请求提交。
5. 仅在授权覆盖对应模型和张数后执行。每个 variants 项的 preview_args 从脚本路径开始，用同一 Python 按参数列表运行，按下节规则替换末尾的 --preview 为 --expect-plan 和该项的 plan_id。只授权一张就只提交指定模型。失败不自动补投或切换。交付时逐项对照原文、参考和标识。两张都不达标就说明需返工。

## 模型选择与 Nano Banana 3

未指定模型时仍用 Sunburst。用户指定“星途 Nano Banana 3”“香蕉 3”或 `gemini-nano-banana-3` 时，文生图和单参考图改图都加 `--model gemini-nano-banana-3`。只指定 Gemini 而型号不明确时先核实。禁止失败后切模型重投。以下设置仅适用于该模型。

- 复用两列生图、三列改图 TSV。输出文件名用 .jpg 或 .jpeg。若复用原 PNG 清单，在工作区生成新的 JPEG 输出清单，不改原文件。参考输入可用 PNG、JPEG 或 WebP。每行一个同步请求，参考图随请求发往星途。
- 使用 `--size 1K`、`2K`、`4K` 或 `8K`，默认明确传 1K。用 `--aspect-ratio` 设置比例，默认 1:1。先核对请求档位和比例，档位不保证精确像素。不要传像素尺寸、quality、async、reuse-references、image-field 或 URL 交付参数。不要套用 Sunburst 单价。
- 以下为离线预览。第一条使用《春山有信》提示词，第二条专门用香水预览 JPEG 试排四宫格。两者只提供输入清单，画册成品来自 Sunburst。要复用高清参考时，改用用户提供的高清包中的 01-tide.png 并重新预览。

```bash
python3 -B scripts/run_image_batch.py --model gemini-nano-banana-3 --size 1K --aspect-ratio 2:3 --manifest examples/gemini.tsv --out-dir /path/to/workspace/tea --preview
python3 -B scripts/run_image_edit_batch.py --model gemini-nano-banana-3 --size 1K --aspect-ratio 2:3 --manifest examples/gemini-edit.tsv --out-dir /path/to/workspace/perfume --preview
```

- 需要调用时运行 `python3 -B scripts/provider_config.py --gemini --check`。未配置时引导用户在自己的终端运行该脚本加 `--gemini`，录入星途「Gemini 生图专用」分组密钥，保存在独立私有文件 `~/.config/ai-image-batch-runner-gemini.env`。Windows 使用用户环境变量 `XINGTU_GEMINI_IMAGE_API_KEY`。不要索取明文，不要修改默认密钥。默认配置可用 `--gemini --check-model` 只读查询模型，成功仅说明可见。自定义 --env-file 使用同名独立变量，检查脚本默认只检查默认配置。
- 同样执行下方费用预览和计划校验。请求走星途 `/v1beta/models/gemini-nano-banana-3:generateContent`。中断或返回异常后保留任务记录，`--resume` 仅核对本地状态。没有异步补下载，不自动重试或换目录绕过。
- 交付后从本次报告的成功行读取 `image_width` 和 `image_height`，按「请求 8K，交付 6656 × 9984 像素」这样的格式汇报，以当前文件为准。这里记录 JPEG 编码宽高，不推算原生渲染分辨率。产品改图要对照参考核对商标、小字和编号。
- 同步请求中断时，先保留原报告。按 `interruption_phase` 说明是在收到响应头之前（before_headers），还是在读取响应体时（response_body）。`interruption_kind` 仅是本机观测的异常类别，unknown 表示原因不明。无响应头也可能已送达，HTTP 200 后中断也可能已计费。核对用量前不得补交，核对本地状态时用独立的 `--results` 路径保留首次诊断。

## 提交前预览

给每次新生图、改图、补交或覆盖使用同一个实际入口和最终参数，加 `--preview`。无需密钥。以下分别预览四张竖图、两张横图、两张参考改图和三张低成本草稿。按需求选用，替换作品包和输出目录路径。

```bash
python3 -B scripts/run_image_batch.py --async --manifest examples/gallery/generate.tsv --out-dir /path/to/workspace/portrait --size 2400x3456 --quality max --preview
python3 -B scripts/run_image_batch.py --async --manifest examples/gallery/landscape.tsv --out-dir /path/to/workspace/landscape --size 3456x2400 --quality max --preview
python3 -B scripts/run_image_edit_batch.py --async --manifest /path/to/portfolio/edits.tsv --out-dir /path/to/workspace/edits --size 2400x3456 --quality max --preview
python3 -B scripts/run_image_edit_batch.py --async --manifest examples/campaign.tsv --out-dir /path/to/workspace/campaign --size 1024x1536 --quality low --preview
```

1. 核对提供商、模型、尺寸、质量、输出位置，说明新提交、跳过、替换、待核对和临时上传数量。出错先解释哪一项需要处理。检查 review_rows 与每行 action，recover 需查原单，pending 尚未提交，verify 或 blocked 需核实，excluded 不在本次补交范围。
2. 预览不读取密钥或自动识别账户，默认按星途 www 地址规划。其他服务用 `--preview-base-url` 明确指定不含凭据的公开 HTTPS API 基址。只在用户给出单价时加 `--unit-price-usd`，如实说明 cost.source。星途历史样本须注明日期、折扣前及非实时报价。未知费用请明确说明，不填零。零新提交也不能推断原单免费。
3. 如已有明确覆盖该范围的授权，直接继续。否则展示费用预览后等待确认。仅在实际请求需要时检查本地配置。保持同一账户、路径、参数和输入，移除 `--preview`、`--unit-price-usd`、`--preview-base-url`，加 `--expect-plan` 和原 plan_id 执行。计划不一致时停止，重新预览并核对授权。计划可检测配置路径和请求内容变化，无法检测环境中的账户替换或费率变化。不要去掉校验绕过冲突。
4. 仅恢复原单按下文 Recovery 执行，不带先前的计划编号。无需为恢复而授权新生成。批量上传、覆盖和新增收费始终遵循用户已明确的范围。

## 检查更新与回退

本机版本和完整性用 runner_info.py。只有用户要求检查新版或升级才访问官方 GitHub。以工作区为当前目录，使用安装路径的绝对脚本名。确认没有正在运行的任务，保留配置、工作区和任务记录。

- `python3 -B "<安装目录>/scripts/update.py" check` 只读查询最新正式版。报告 current、target 和 available。网络失败时明确说明尚未确定最新版本。
- `apply --target <目标版本>` 只预览升级，仅支持当前最新且更高的正式版。`rollback` 只预览本机可恢复的上一版。预览不带 `--yes`。
- 仅在用户明确同意对应操作及目标后，使用同一个脚本执行 `apply --target <版本> --sha256 <预览值> --yes` 或 `rollback --target <版本> --sha256 <预览值> --yes`。版本和摘要均来自本次预览。更换后重新运行本地自检，核对版本与备份目录。提示重新加载 Skill 后再用新功能。
- 源码仓库、符号链接、本地修改、清单不一致或存在冲突时停止，不清理用户文件。更新中断时先核实安装位置与同级 .ai-image-batch-runner-backups/ 下的版本目录、failed-* 和 updating 锁，避免盲目继续。v1.1.x 首次迁移须备份再整目录安装，旧版回退使用保留的手工备份。

## Route the request first

- “什么版本 / 检查安装” — run `python3 scripts/runner_info.py` in this installed directory. Show version, path, Python, and missing or mismatched files. If incomplete, stop and advise updating the whole skill together. This checks local files only. Never infer the latest remote version or account readiness.
- “这批图为什么慢” — run `python3 scripts/runner_info.py --diagnose /path/to/batch-results.json` on the relevant existing report. Explain the measured stages and failures. Never generate a paid test image for diagnostics without authorization.
- “继续上次 / 只补下载 / 断网了” — follow Recovery below. Identify the original project, manifest, output directory and mode. Clarify if multiple batches match. Never interpret a request to recover files as authorization for new generation.
- For new Xingtu gpt-image work use `--async` with the original scripts for recoverable URL delivery. The bare CLI remains synchronous for backward compatibility. Other providers or explicitly requested inline responses use synchronous mode. Never silently fall back after submission.

## Credentials for authorized GPT image requests

The default provider is Xingtu AI at https://www.xingtudeep.cloud, with API base `https://www.xingtudeep.cloud/v1`. Both scripts use `gpt-image-2.6-sunburst` by default. Use `--model gpt-image-2.6-flare` when the provider supports it and the user prefers faster iteration.

1. Run `python3 scripts/provider_config.py --check` from the installed skill directory. This only checks local configuration.
2. If setup is needed, tell the user to obtain their image-specific API key from Xingtu AI. Give them the actual installed path to `scripts/provider_config.py` so they can run `python3 "<absolute-path-to-provider_config.py>"` in their own terminal on macOS or Linux. The prompt hides the key as they type. On Windows, guide them to set the `XINGTU_IMAGE_API_KEY` user environment variable locally and restart Codex if needed for it to see the setting.
3. Ask the user to say when setup is complete. Never ask them to paste the key into chat, pass it as a command argument, or reveal the private config. The setup command creates `~/.config/ai-image-batch-runner.env` with mode `600` and leaves any existing config intact.
4. Run the local check again. Start with the user's first prompt or use the bundled one-image example when the user asks for a test. Validate the single-image result before scaling up a batch.

The dedicated `XINGTU_IMAGE_API_KEY` setting is always routed to Xingtu and takes precedence over generic API settings. To use another OpenAI-compatible API, supply both `OPENAI_BASE_URL` (including its API prefix) and `OPENAI_API_KEY` together in the process environment or the same private file, with no Xingtu key configured. Use `--env-file` to select an alternative private config for a batch. A standalone `OPENAI_API_KEY` does not fall back to Xingtu.

## GPT image delivery

Use the bundled scripts for both generation and edits. Update the entire skill directory together. The scripts use Python 3.9+ and the standard library.

- Leave `--response-format auto` in place for normal runs. It requests `response_format=url` for the Xingtu HTTPS bases `www.xingtudeep.cloud/v1` and `xingtudeep.cloud/v1`. Other providers receive no response_format field unless requested.
- To override the provider default, use `--response-format url` for a link, `b64_json` for inline bytes, or `omit` to send the original request without the field. `--output-format` still chooses the image file format.
- The runner accepts either URL or Base64 results. It downloads signed HTTPS links without the API key, validates the image and saves it under the manifest filename. Never print, persist or share signed URLs. Keep the private config and API key out of downloads.
- After a transient download failure, retry only the original GET (up to three retries, handled by the runner). Never automatically repeat a paid generation or edit POST. For HTTP 424, a timeout, or a failure during download or save, check the provider record and obtain approval before any new billable submission. A missing file alone does not prove that generation failed.

## Batch Generation

Use a tab-separated manifest without a header. Each row has two columns: `prompt-file<TAB>output-file`. Prompt paths are relative to the manifest unless `--prompt-dir` is set. Output paths are relative to `--out-dir`.

Only after the preview and fee authorization, append the approved --expect-plan ID to the actual command. The following command uses the built-in one-image sample. Run it from the installed skill directory and choose an output path in the user's workspace.

```bash
python3 scripts/run_image_batch.py \
  --async --manifest examples/manifest.tsv \
  --out-dir /path/to/workspace/generated --preview
```

For a user-supplied batch, verify which manifest to run and confirm its size, quality, and concurrency with the user when these affect cost or output. Generation defaults to `--size 1024x1536 --quality low --concurrency 2`. If installed, `image-prompt-director` can help prepare prompts before a batch.

## Edit Approved Drafts

Use a three-column tab-separated manifest without a header: `prompt-file<TAB>draft-image<TAB>output-file`. Draft paths are relative to the manifest unless `--image-dir` is set.

```bash
python3 scripts/run_image_edit_batch.py \
  --async --manifest /path/to/final-edit-manifest.tsv \
  --out-dir /path/to/workspace/final --preview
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
