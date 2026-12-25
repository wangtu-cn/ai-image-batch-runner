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
