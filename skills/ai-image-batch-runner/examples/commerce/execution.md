# 从套图方案到逐张选用

商家只要说明想要的拍法和先后顺序。例如「先看挂拍，格子和腰带别变。满意再做平铺和上身」。由 Codex 接手以下命令、编号、核价和文件核对。只确认风格、查看案例、继续核价或恢复原单，都不能当作新增付费授权。

## 先在原目录排试稿

找到[套图方案](guide.md)的 plan.json、原片和已有执行记录。核对同款、用途和本机路径。已存在 execution 时优先用 preview，禁止复制清单另跑、手动改记录或重建旧单。策划页的勾选只作临时估算，执行顺序来自用户实际选择。仅允许状态为 planned 的 C 项，不能生成缺失的实拍、参数或详情证据。

每次在可信 Skill 目录运行，替换 WORK 和 PHOTO 为绝对路径。以下以策划时按平铺、挂拍、上身排列的格纹裙为例，C2 挂拍先试，C1 和 C3 稍后。prepare 仅初始化一次。两条命令都不上传。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO prepare --select C2 C1 C3
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO preview
```

将 execution/review.html 作为本机链接交给用户。每次操作后刷新。按 next.selected 说明本轮图名、模型、尺寸、画质、原片上传次数和费用来源。首张已算在整套内。报价未知须说明，0 次新增不代表原单免费。确认提示词没有混入其他款式或敏感信息。不要分享含原片路径、提示词或商家信息的工作目录。

## 留白与裁边检查

服装平铺默认每边参考 10%，挂拍和成年模特全身图默认 5%。这是构图建议，不代表平台规定。商家另有要求时，在 prepare 或 repair 末尾加 `--min-margin 12` 表示上下左右各至少 12%，接受 0 至 40 的整数。prepare 用于本次选中的服装图，repair 只影响返修的新版，省略时沿用上版。0 仍提示疑似裁切。每次新预览的提示词会写入留白目标。历史图片沿用原订单，旧记录没有指定比例时按默认参考值检查。换景按本机构图显示主体占宽、水平中心及落点。

服装构图检测使用当前 Python 环境中可选的 Pillow 9.1 或以上版本。可用 `python3 -B -c "import PIL; print(PIL.__version__)"` 检查。缺少组件时不自动安装，订单、人工审看与打包仍可用。此时按原尺寸查看图片并说明无法自动测量，不要把未知报为零。

- 成片落盘后查看 current 中的 framing 和审看页。简洁背景下，按背景反差估算轮廓占宽、占高与四边留白。左右以画幅宽度为基数，上下以高度为基数。距边不超过约 0.5% 提示可能裁切。宽和高都不足 45% 时提示核对主体是否太小。数字为估算，靠近阈值要人工确认。
- warning 提示具体方向，manual 表示缺组件、背景复杂、低对比或无法稳定测量，estimated 仍需目视确认，layout 为合成摆位。人物、衣架、挂钩、阴影或印花可能影响轮廓，不能把检测值当作衣物实测尺寸。检查领口、肩部、飘带与下摆，全身图还看头顶和鞋底。换景核对文字、边缘与接触面。
- 先说偏差和建议，再按用户选择记录具体意见。举例「裙摆完整，左右约 5%，没有达到 10%。可以保留作示意，或只退回平铺，改成更远的机位。」不要自行重投。结果与原始素材或已退回图逐字节相同时不能作为新成片选用。

## 只生成空景时

非服装的 scene 在 prepare 后加 `--select C1 --composition FILE.json`，替换服装示例的整组选项。按[商品保真](../creative/guide.md)核对原片，准备四个字段。background 仅描述空景，layout 是水平中心、底边、宽度的百分数。cutout 为透明原片的 "alpha" 或手工描出的 0–1000 坐标轮廓数组。protect 是同坐标系下的矩形列表，可为空。商品在本机合成，沿用原色。禁止把商家资料或原图链接写入空景描述和返修指令。

套图换景需本机 Node、Playwright 和 Chrome。SHOT 是 current 内该项版本的 workspace。付费前先运行第一条，查看预检截图，核实轮廓、清晰度、摆放、原色与关键字标，再运行 preview。若主体超出画幅，先确认该方案没有在途或已提交订单，保留旧稿，在新工作区重新策划并用修正后的构图执行 prepare。已有订单时先核对原单，不得换目录重投。缺少依赖或原片不适合时停下，不能改为上传商品。第二条只在已取得背景、状态为 compose 后运行。

```bash
node scripts/compose.cjs SHOT PHOTO --proofs
node scripts/compose.cjs SHOT PHOTO 1
```

单图版本内编号固定为 1。合成后重新 preview。只接收对应原片、背景订单和构图的 product-01.png 与合成记录，不能用空背景、截图或随意改名文件代替。

## 按本轮计划执行

仅在用户已明确授权本轮费用、范围和所需的原片上传时执行。核实当前账户与配置，同一账户继续。PLAN 替换为最新 next.plan_id。改图加 --allow-upload，空景必须去掉。不得从子目录直接运行原批处理命令。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO run --expect-plan PLAN --confirm-submit --allow-upload
```

- trial 只做首张。返回 review 后对照原片看图。文件下载成功不等于通过。
- remaining 只列剩余新图，按顺序逐张请求。重新核对本轮范围、原片上传与费用，已有明确覆盖的授权可沿用。中途出错立即停。
- hold 暂无可提交项。按 current 处理预检、原单、合成、审看或退回项。done 表示所选展示图均已人工选用，上架资料仍需另核。
- repair 仅为一张退回图另建新版本。另核费用与上传授权。不能自动循环重做。

## 逐图对照与返修

打开原片和成片，逐一核对商品身份、颜色、形状、结构、配件、图案、字标、数字与单位。服装放大腰结、飘带与格线，数码逐字看焦距、刻度与接口。检查系列的风格、比例及视角是否重复。只陈述看得清的细节，疑点明确写出。由用户决定选用或退回，不自动判定可商用。只认可风格时说明限制，保留退回意见。

把 IMAGE_SHA 换成 current 对应图的 sha256。只按用户实际选择记录 approve 或 reject，并写具体原因。示例为两张不同图在各自待审阶段的操作，不能连续照抄。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C2 approve --expect-image IMAGE_SHA --note "商家对照挂拍确认腰结方向和两条飘带，用作营销示意"
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C1 reject --expect-image IMAGE_SHA --note "平铺少一条飘带"
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO repair C1 --expect-image IMAGE_SHA --instruction "腰结右侧须保留两条尖尾飘带"
```

先处理同批待审和中断项。repair 只做新预览，沿用原片、拍法与规格。返修指令写齐仍需保留的修正。旧版本及审看记录保留。换景返修只改空景描述，需重新预检。用户不想返修时直接交付已选图片并列出未完成项。

## 中断后先核对原单

先运行 preview。仅对状态 recover 的原编号运行下例。Sunburst 可查原单并尝试补下载，不提交新图。Nano 同步请求无法远程补下载，结果不明时先核对原记录与账单。订单号、文件、回执或计划不符时保留现场，禁止重投。若初始化失败且尚未形成订单，可修正后重试 prepare，未完成的本地草稿会单独保留。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO recover C2
```


## 交付已选原图

最后一张选用后自动在本工作区 execution/delivery 下写入 ZIP。交付本机审看页与 delivery.path 两个链接，说明最终选用的版本、用途、风险和待补实拍。每个单款工作区独立打包，按选图顺序命名，如 02-C2-flatlay-v2.png。保留原文件字节和原有图片元数据，外发前由商家确认披露范围。仅含最新已选成片，换景只收本机合成的 PNG。不会加入参考图、退回稿、空背景、提示词、账单、审核备注和配置。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO pack
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO pack --selected-only
```

- 第一条用于全部选用后的旧项目、补包或复验。第二条仅在用户明确要先交付已选部分时使用，核对 delivery.omitted，告知未收录项。待审、退回及未提交图仍保留原状态。没有已选项时不出包。打包不读取密钥、不向模型发请求，继续制作须重新 preview。
- delivery.sha256 可核对交付包，delivery.files 为文件清单。重复打包复用内容相同的 ZIP。若 delivery_error 有值，先保留当前审核结果，核查磁盘、目录权限或文件冲突。由用户处理同名冲突后再执行 pack。不要为重新取包而重做图片、修改旧单或发送整个工作区。
