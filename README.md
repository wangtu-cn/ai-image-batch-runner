# AI Image Batch Runner v1.1.1

一个用于 Codex 的 Skill。支持按清单批量生图，也支持把已确认的草稿作为参考图批量精修。

默认使用[星途 AI](https://www.xingtudeep.cloud)的生图接口，API 地址是 `https://www.xingtudeep.cloud/v1`，模型是 `gpt-image-2.6-sunburst`。

## 安装

打开 [Skill 目录](skills/ai-image-batch-runner)，复制该页面的 GitHub 地址，在本机的 Codex 中发送下面这条消息。

> 帮我安装这个 Skill（粘贴 GitHub 地址）。安装后引导我配置星途 AI 的生图专属 Key，先检查版本和安装完整性，暂不生成图片。

如果 Codex 提示 Skill 从下一条消息起可用，在当前聊天继续发送：

> 用 $ai-image-batch-runner 帮我配置星途生图 Key，先检查本地配置，暂不生成图片。

## v1.1.1 如何查看进度和排查耗时

运行中会显示清单序号、已用时间和当前阶段。长时间等待时会定期更新。异步任务有回执后才能知道是否排队或运行中。进度以网关实际返回为准。

| 报告字段 | 如何理解 |
|---|---|
| `reference_bytes` / `request_bytes` | 参考图原始字节数、提交任务的请求体字节数 |
| `reference_wait_seconds` / `reference_upload_seconds` | 启用复用时，本机等待上传通道和实际请求上传接口的耗时 |
| `submit_seconds` | 异步提交到收到有效回执，包含连接、发送和网关受理。只有失败等待记录时看 `submit_attempt_seconds` |
| `lookup_seconds` / `poll_seconds` | 按原订单查单耗时、按任务编号等待结果的耗时，后者包含轮询间隔 |
| `elapsed_seconds` / `order_elapsed_seconds` | 本次处理单项用时、从首次处理到当前检查点的时长。后者包含中断、离线期间 |
| `previous_attempts` | 同一订单各次运行最后保存的计时。突然退出时，最后一段可能只有部分数据 |
| `dominant_stage` / `possible_slow_transfers` | 已测阶段中用时最长的一项、值得检查的传输阶段 |

用 `runner_info.py --diagnose` 查看汇总。优先看 `dominant_stage_counts` 和各阶段的中位数、P95。旧字段 `largest_median_stage` 仅比较本次接口、下载、保存三个阶段。首次回执的计时可以跨进程恢复，旧版和未收到有效回执的项缺少的数据留空。不要把接口总用时与各个分段相加。当前传输提示的经验条件为至少 64 KiB、至少 5 秒且折算低于 256 KiB/s。它只用于筛选线索，需结合服务端日志判断原因。

### 同一张参考图做多个版本

星途异步改图可选择 `--reuse-references`。默认仍随每张改图提交原图。如果同一批需要多次使用相同内容的素材，可在同意将素材上传至星途私有存储后启用。

```bash
python3 scripts/run_image_edit_batch.py --async --reuse-references --manifest edits.tsv --out-dir ./generated
```

- 按实际待提交项的图片内容判断。重复图片在同一进程内上传一次，各行单独提交、按各自订单计费。单次使用的图片沿用原流程。仅支持星途 `gpt-image-` 系列异步改图。
- 上传上限 8 MiB，单边最多 8192 像素，总像素不超过 1200 万。服务端会重新编码，JPEG 画质可能变化，WebP 会转为 PNG。临时引用约 30 分钟有效，仅保存在内存中。对象留存时间取决于服务端存储策略。
- 上传失败、被限流或引用即将过期时，相关项停止。脚本不自动切换提交方式。先用 `--resume` 核实原单，确认剩余生成费用后再使用 `--submit-pending`。新的运行可能需要重新上传素材。仅复用参考图不会减少生成张数或费用。

## 安装检查与任务恢复

升级时备份原 Skill 目录，整目录更新。保留工作区、原始素材、私有配置以及输出目录下的隐藏文件夹 `.image-batch/`。请勿将这些文件夹发给客户。下列命令均从已安装的 Skill 目录运行，Windows 可将 `python3` 换成 `py -3`。

**免费自检和速度诊断**。第一条显示本机加载路径、版本、Python 和脚本校验结果。第二条只分析已有报告，不联网、不读取密钥、不生图。

```bash
python3 scripts/runner_info.py
python3 scripts/runner_info.py --diagnose /path/to/generated/batch-results.json
```

**星途异步生图**。确认费用后才运行。下面的示例会提交一张图。改图入口 `run_image_edit_batch.py` 使用相同的恢复参数。原始 CLI 不加 `--async` 仍用同步方式，其他兼容服务和内嵌返回也用同步方式。

```bash
python3 scripts/run_image_batch.py --async --manifest examples/manifest.tsv --out-dir /path/to/generated
```

**中断后先查原单**。保留同一账户、清单、素材、模型、规格、输出位置和提交模式。下面的恢复命令只查单和补下载，不发起生图。需要保留原始耗时报告时，用 `--results` 另存本次报告。

```bash
python3 scripts/run_image_batch.py --async --manifest examples/manifest.tsv --out-dir /path/to/generated --resume --results recovery.json
```

| 情况 | 处理方式 |
|---|---|
| 已保存且核对通过 | 跳过，不重新生成 |
| 收到任务号或仅保留原订单编号 | 查原任务，成功后重新获取下载链接，链接不写入记录 |
| 明确记录为尚未发送 | 经费用授权，可将原命令的 `--resume` 替换为 `--submit-pending`，只提交匹配的待发送项。默认报告为 `pending-results.json` |
| 404、已过期、状态不明、旧版本无记录或同步请求中断 | 先核对原任务和账单。不能据此判断未扣费。同步模式不能按任务号取回 |
| 401 或 403 | 停止派发新任务，保留在途结果，核对账户权限 |

恢复命令有任何未完成项会返回退出码 1，仍需查看逐项结果。只在原目录和记录完整的前提下提供跨进程保护。删除记录、更换输出位置或换机器不会自动去重。旧任务在网关到期后可能无法取回。不要用 `--force`、改文件名或换目录绕过未决任务。不要同时用旧版脚本操作同一批次。

## 图片交付与升级

星途 AI 的文生图和改图默认通过 COS 下载图片。脚本会自动保存到清单指定的位置，不需要手动打开链接。使用其他兼容服务时，默认沿用服务本身的返回方式。

- 默认参数 `--response-format auto` 适用于星途。需要内嵌图片时用 `--response-format b64_json`。需要恢复旧版请求时用 `--response-format omit`。
- 下载遇到临时错误时，脚本只重试原链接，最多重试 3 次。下载失败、HTTP 424 或请求超时后，先核对任务和计费记录。重新运行未保存的条目可能再次扣费。
- 查看输出目录中的 `batch-results.json`，用 `api_seconds`、`download_seconds` 和 `elapsed_seconds` 分别核对接口往返、图片下载和单张总耗时。异步接口耗时包含本次轮询等待。下载耗时包含重试与校验。报告另有保存耗时、整批实际用时、样本量、中位数和 P95。成功且未跳过的项参与统计，服务端分段时间包含在接口等待中。

## 首次使用

- 准备 Python 3.9 或更新版本，以及星途 AI 的**生图专属 Key**。Python 脚本只使用标准库。
- macOS 和 Linux 用户按 Codex 给出的命令在自己的终端录入 Key。输入会隐藏，Key 保存在本机私有配置中。Windows 用户可在本机设置 `XINGTU_IMAGE_API_KEY` 用户环境变量。
- 示例只生成一张橙子插画。生图和改图请求按你的 API 账户计费。提示词和改图素材会发送给所配置的 API 服务。

批量清单格式、改图方法和其他兼容服务的配置请看 [SKILL.md](skills/ai-image-batch-runner/SKILL.md)。
