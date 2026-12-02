# AI Image Batch Runner

一个用于 Codex 的 Skill。支持按清单批量生图，也支持把已确认的草稿作为参考图批量精修。

默认使用[星途 AI](https://www.xingtudeep.cloud)的生图接口，API 地址是 `https://www.xingtudeep.cloud/v1`，模型是 `gpt-image-2.6-sunburst`。

## 安装

打开 [Skill 目录](skills/ai-image-batch-runner)，复制该页面的 GitHub 地址，在本机的 Codex 中发送下面这条消息。

> 帮我安装这个 Skill（粘贴 GitHub 地址）。安装后引导我配置星途 AI 的生图专属 Key，并用示例生成一张图。

如果 Codex 提示 Skill 从下一条消息起可用，在当前聊天继续发送：

> 用 $ai-image-batch-runner 帮我配置星途生图 Key，再跑一张示例图。

## 首次使用

- 准备 Python 3.9 或更新版本，以及星途 AI 的**生图专属 Key**。Python 脚本只使用标准库。
- macOS 和 Linux 用户按 Codex 给出的命令在自己的终端录入 Key。输入会隐藏，Key 保存在本机私有配置中。Windows 用户可在本机设置 `XINGTU_IMAGE_API_KEY` 用户环境变量。
- 示例只生成一张橙子插画。生图和改图请求按你的 API 账户计费。提示词和改图素材会发送给所配置的 API 服务。

批量清单格式、改图方法和其他兼容服务的配置请看 [SKILL.md](skills/ai-image-batch-runner/SKILL.md)。
