# 星途 AI 批量生图 Skill · Codex 安装指南

当前正式版为 **v1.6.1**。安装和升级只做文件检查与替换。不要读取密钥、发起授权、上传图片或提交生图。请在用户指定的电脑上操作。只查询使用方法时无需安装。

## 安装前

- 先确认没有正在运行的生图、安装或升级任务。原来从 GitHub 安装卡住时，先让用户停止旧任务并核实已退出。不要同时写入一个目录。
- 目标是 Codex 当前技能目录中的 `ai-image-batch-runner`。优先使用用户指定的位置或 `$CODEX_HOME/skills`，未设置时使用用户主目录下的 `.codex/skills`。发现多份安装、符号链接、目录联接、源码检出或目标不明确时先核对，不要盲目替换。
- 使用本机 Python 3.9 或更高版本。找不到可用的 Python 时告知用户，未经同意不安装系统依赖，不修改安全策略。
- 可信的现有安装可先按文末方法自检。版本是 1.6.1 且完整时直接复用。不要降级。用户明确要求安装或升级时直接执行，保留原配置、素材、作品和任务记录。若发现用户自定义修改，保留并说明，不要覆盖。

## 整包下载

[下载 v1.6.1 安装包](https://image.xingtudeep.cloud/skill/ai-image-batch-runner-v1.6.1.zip)（6,608,730 字节）。该地址通过 HTTPS 跳转到星途的上海腾讯云 COS 静态资源域名 `xt-web-sh-59bc75ec-1300704296.cos.ap-shanghai.myqcloud.com`。无需登录、Cookie 或鉴权头。只下载这一个 ZIP，不要逐文件获取，不需要 GitHub、高清作品包或旧版更新器。

预期 ZIP 的 SHA-256

```text
aa9cd0aec2383f8a6b5d8b7fff577a87b2f9d40d76630da838a634fc75fd8c36
```

1. 使用新建的临时目录。可以用 `curl -fL --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 90 -o skill.zip https://image.xingtudeep.cloud/skill/ai-image-batch-runner-v1.6.1.zip`。Windows 使用 `curl.exe`。如用户已提供相同 ZIP，可直接校验本地包。
2. 解压或运行任何包内脚本前，用 PowerShell 的 `Get-FileHash -Algorithm SHA256`、macOS 的 `shasum -a 256` 或 Linux 的 `sha256sum` 校验 ZIP。下载失败或摘要不一致就停止，说明原因，保留原安装。不要跳过校验或反复尝试。
3. 解压到一个空的暂存目录，进入其中的 `ai-image-batch-runner`，确认能看到 `SKILL.md`。按下方命令自检，未通过不能安装，不能跳过画册预览文件。
4. 若要替换，先把原目录完整备份到同一文件系统中、技能搜索路径之外的唯一位置，不覆盖备份。确认备份成功后将验证通过的目录整体放到目标位置。避免嵌套或合并文件。不要删除用户数据。
5. 从目标目录重新自检。换入或复检失败时，保留失败副本并安全还原原目录。遇到文件占用、状态不明或还原失败，保留现状，报告路径和错误，不继续覆盖。

## 本地自检

在待检查目录内运行。Windows 使用 `py -3 -X utf8 -B scripts/runner_info.py --project .`，没有 py 启动器时改用已核对版本的 Python。macOS 和 Linux 使用 `python3 -B scripts/runner_info.py --project .`。若从用户项目发起安装，可将点号换为该项目的绝对路径以识别项目内的同名安装。

确认退出码为 0，`ok` 为 true、`version` 为 `1.6.1`、`mismatched` 为空数组，且 `scripts` 指向正在检查的目录。暂存检查可能发现待替换的旧版，安装后 `other_installs` 应为空。若仍发现多份安装，保留文件并报告具体位置。

安装成功后告知用户版本、安装路径及备份位置，提示重启 Codex 并新开对话。安装到此结束。

## 首次使用

- 对 Codex 说「打开星途宣传片画册」即可离线查看 12 个镜头、复制原提示词或换商品指令。查看和复制不会提交订单。
- 只看方案可以说「用星途 AI 批量生图设计两张春茶海报，先预览，不生成」。预览和授权免费。明确要求生图会按星途账户用量计费，改图会上传指定的参考图。
- 未连接时，首次请求生图会打开星途授权页。用户本人登录 `www.xingtudeep.cloud`，核对账号、设备、短码和模型后点击「确认授权」。同台设备后续使用同一模型会复用有效授权。已有手动配置会优先使用。不要让用户在聊天中提供密钥或运行录入密钥的命令。
- Sunburst 与 Nano Banana 3 分别授权。设备连接有效期为 90 天，用户可在[星途密钥管理](https://www.xingtudeep.cloud/keys)设置额度、停用或删除。Linux 桌面需系统密钥环和 `secret-tool` 才能保存网页授权。
