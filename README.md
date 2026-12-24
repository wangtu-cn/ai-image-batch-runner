# AI Image Batch Runner

一个用于 Codex 的 Skill。支持按清单批量生图，也支持把已确认的草稿作为参考图批量精修。

默认使用[星途 AI](https://www.xingtudeep.cloud)的生图接口，API 地址是 `https://www.xingtudeep.cloud/v1`，模型是 `gpt-image-2.6-sunburst`。

## 安装

打开 [Skill 目录](skills/ai-image-batch-runner)，复制该页面的 GitHub 地址，在本机的 Codex 中发送下面这条消息。

> 帮我安装这个 Skill（粘贴 GitHub 地址）。安装后引导我配置星途 AI 的生图专属 Key，并用示例生成一张图。

如果 Codex 提示 Skill 从下一条消息起可用，在当前聊天继续发送：

> 用 $ai-image-batch-runner 帮我配置星途生图 Key，再跑一张示例图。

## 图片交付与升级

星途 AI 的文生图和改图默认通过 COS 下载图片。脚本会自动保存到清单指定的位置，不需要手动打开链接。使用其他兼容服务时，默认沿用服务本身的返回方式。

已安装用户请备份原 Skill 目录，再更新整个 `skills/ai-image-batch-runner`，保留工作区的清单、图片和私有配置。不要只替换两个入口脚本。分别运行两个脚本的 `--help`，看到 `--response-format` 即可确认新参数已安装。查看帮助不调用生图接口。

- 默认参数 `--response-format auto` 适用于星途。需要内嵌图片时用 `--response-format b64_json`。需要恢复旧版请求时用 `--response-format omit`。
- 下载遇到临时错误时，脚本只重试原链接，最多重试 3 次。下载失败、HTTP 424 或请求超时后，先核对任务和计费记录。重新运行未保存的条目可能再次扣费。
- 查看输出目录中的 `batch-results.json`，用 `api_seconds`、`download_seconds` 和 `elapsed_seconds` 分别核对接口往返、图片下载和单张总耗时。接口耗时包含收到完整响应所需的时间。

## 首次使用

- 准备 Python 3.9 或更新版本，以及星途 AI 的**生图专属 Key**。Python 脚本只使用标准库。
- macOS 和 Linux 用户按 Codex 给出的命令在自己的终端录入 Key。输入会隐藏，Key 保存在本机私有配置中。Windows 用户可在本机设置 `XINGTU_IMAGE_API_KEY` 用户环境变量。
- 示例只生成一张橙子插画。生图和改图请求按你的 API 账户计费。提示词和改图素材会发送给所配置的 API 服务。

批量清单格式、改图方法和其他兼容服务的配置请看 [SKILL.md](skills/ai-image-batch-runner/SKILL.md)。
