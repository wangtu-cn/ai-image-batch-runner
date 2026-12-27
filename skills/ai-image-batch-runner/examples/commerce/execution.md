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

拍摄时主动多留空间。新提示词把平铺衣物、含挂钩的挂拍、全身模特分别放在中央约 70%、78%、72% 的宽高范围内。商家要求更大的留白时从严取值。上次退回记录含贴边或留白不足时，返修预览会指出方向并再多留空间。模型可能忽略取景要求，不能据此承诺成片一定达标。

服装构图检测使用当前 Python 环境中可选的 Pillow 9.1 或以上版本。可用 `python3 -B -c "import PIL; print(PIL.__version__)"` 检查。缺少组件时不自动安装，订单、人工审看与打包仍可用。此时按原尺寸查看图片并说明无法自动测量，不要把未知报为零。

- 成片落盘后查看 current 中的 framing 和审看页。简洁背景下，按背景反差估算轮廓占宽、占高与四边留白。左右以画幅宽度为基数，上下以高度为基数。距边不超过约 0.5% 提示可能裁切。宽和高都不足 45% 时提示核对主体是否太小。数字为估算，靠近阈值要人工确认。
- warning 提示具体方向，manual 表示缺组件、背景复杂、低对比或无法稳定测量，estimated 仍需目视确认，layout 为合成摆位。人物、衣架、挂钩、阴影或印花可能影响轮廓，不能把检测值当作衣物实测尺寸。检查领口、肩部、飘带与下摆，全身图还看头顶和鞋底。换景核对文字、边缘与接触面。
- 先说偏差和建议，再按用户选择记录具体意见。举例「裙摆完整，左右约 5%，没有达到 10%。可以保留作示意，或只退回平铺，改成更远的机位。」不要自行重投。结果与原始素材或已退回图逐字节相同时不能作为新成片选用。
- 新审看时，redo 不能直接普通选用。优先退回，商家明确仅作示意时才用 --sample-only。在本机发现待审稿疑似裁切会保留订单、成片摘要和测量记录，缺组件时也沿用。若此前无法自动测量，后续复测发现疑似截断，crop_recheck 会暂停该张选用。停止使用旧包，用当前图片摘要退回或限示意选用，旧包不会被删除。升级前已完成的审看保留原决定，交付前仍要核对裁切警告。

## 本地补留白和商品核对

先看 current 中的 grade 和成片原尺寸。ready 只表示估算构图达到目标。adjust 表示留白不足，先确认挂钩、肩部、发梢、鞋底、裙摆和细带没有被裁掉，画面四周只有干净背景。满足时对当前原稿运行下例，IMAGE_SHA 是原稿的 sha256。redo 表示疑似贴边，核实确有截断再建议重拍。manual 表示结果不稳定或需手工看图。复杂背景、道具、透明图和换景均不自动补边。不能为改善构图自动提交付费订单。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO reframe C2 --expect-image IMAGE_SHA
```

这一步无需密钥、上传或新订单。支持待审或已选用的服装原稿，使用 Pillow ≥ 9.1 等比缩小整幅图，从边缘向外平滑补背景，原画布尺寸不变。留出约一个百分点余量并复测，通过才会写入独立的 reframed.png。小细节可能因缩放变软，检查边缘、接缝和色差。校正不能恢复已裁掉的区域或修正衣服款式。未通过时保留原稿。重复执行复用同一候选，不要在成片上反复缩放。

打开审看页，对照原片、原稿和 candidate.image。按 preview 返回的 check_names 顺序把每项判断传给 --checks。下例按旧服装四项清单核对领口与肩部、格纹与图案、腰带与飘带、下摆与版型。match 为可见细节相符，diff 为有差异，unknown 为待核实，na 仅用于款式不涉及此项。写明具体差异与使用限制，不可仅凭构图结果填写。旧记录缺项显示待核实。下例仅在用户明确选择校正版后执行，用 candidate.sha256 替换 CANDIDATE_SHA，按实际图片替换判断与备注。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C2 approve --corrected --sample-only --expect-image CANDIDATE_SHA --checks diff diff match unknown --note "选用校正版作示意。领口较深，局部格距有变化，腰结和双飘带保留，裙摆实宽待核。"
```

保留原稿时不加 --corrected，待审原稿用原稿摘要审看，已选原稿无需重复选用。退回待审整张时同样使用原稿摘要。仅校正不改变选图，交付包仍使用之前选定的版本。由已选原稿切换到校正版会保留原选用记录和旧包。核对最新 delivery.files 中的 -reframed.png 文件名，交付时主动说明 delivery_warnings 和审看意见，校正版不代表商品细节一致。

## 放大对照和商品保真

先 preview，打开原片和 current 中实际要核对的成片。按 features 原顺序放大对照。旧服装方案没有 features 时使用默认四项。审看页可切换成片和部位、分别缩放两侧、拖动或用方向键平移。左右比例独立，不能从画面推算实际尺寸。核对标识和数量时逐字逐个看，不用背景相似度或构图指标判断同款。

由 Codex 在工作区准备可选的本机标注文件，不必让商家画框。以下为两个核对项的格式示例。请换成 preview 返回的 reference_sha256、当前图的 id 和 sha256。每个列表按本款顺序各写一个框，分别基于各自整张图片，用 0–1000 的左、上、右、下整数定位。不可见用 null。核对 candidate 或 original 时使用该版本自己的摘要和坐标，不能套用原稿位置。

```json
{
  "reference_sha256": "REFERENCE_SHA",
  "reference": [[345,170,660,308],[360,354,695,733]],
  "images": [
    {"id":"C1","sha256":"IMAGE_SHA","boxes":[[285,160,705,302],[316,352,771,706]]},
    {"id":"C2","sha256":"OTHER_SHA","boxes":[[288,131,690,250],null]}
  ]
}
```

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO preview --regions REGIONS.json
```

刷新审看页确认定位准确。标注仅存本机，对应文件是该单张目录的 areas-图片摘要.json。标注用于放大和自动提示，不改订单、判断和交付包。异常标注退回全图，先保留并移走损坏的标注文件，再重新导入。不要移动成片或回执。

**标出变化位置**。每对框选同一部件，尽量贴合相同边界。例如胸前格纹和裙摆格纹分别框选，标志、纽扣与领口各自单列。脚本用 Pillow 对齐框内尺寸，排除大部分透明像素、补偿少量整体亮度差，将局部分成 4×4 格。像素变化集中时，两侧可同步标出同一相对位置。每张图自己的 detail_hints 只为当次审看提供线索。

- focus 可优先放大检查。褶皱、转角或定位偏差也可能引起提示，先对照实物结构再做判断。
- quiet 只表示未检出集中的变化。细线、型号和小字可能漏检，必须逐字看、逐个数，不能自动填 match。
- 无标注、局部不足 24 像素、角度信息异常、透明遮挡过多或缺组件时，可能没有对应项，需手动核对。旧图与校正版分别计算，审看记录优先。

选用前一律按 check_names 的数量与顺序填写 --checks。有 features 时不允许 na。新方案未列特征时核对主体外形、色彩与图案、部件与位置、边缘与完整性，不可全部填 na。旧方案沿用预览列出的顺序。旧稿已记录差异或未核实却普通选用时，会暂停交付并要求重新审看。请停用原有旧包。退回也要逐项记录，改图返修会把差异项和已确认项分别写入新版提示词，私有审看备注不进入提示词。原稿差异不靠缩放消除。若有 diff 或 unknown，只能退回，或在商家明确同意仅用作示意后加 --sample-only。示意图文件名带 -sample，切换校正版保留限制。选用试稿后只会列出剩余估算，不自动提交。以下仅适用于两项特征且已获此项同意的例子。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C1 approve --expect-image IMAGE_SHA --checks diff match --sample-only --note "领口偏深，结带完整，仅作风格示意"
```

## 只生成空景时

非服装的 scene 或服装 --keep-pose 计划在 prepare 后加 `--select C1 --composition FILE.json`，替换服装示例的整组选项。按[商品保真](../creative/guide.md)核对原片，准备四个字段。background 仅描述空景，layout 是水平中心、底边、宽度的百分数。cutout 为透明原片的 "alpha" 或手工描出的 0–1000 坐标轮廓数组。protect 是同坐标系下的矩形列表，可为空。商品在本机合成，沿用原色。禁止把商家资料或原图链接写入空景描述和返修指令。

六类商品换景均可把 layout 写成 "auto"。例如已有透明背景的无人立体展示图，可按下例试排。protect 请根据实际原片单独定位。自动摆位按透明轮廓或描边外框等比缩放。保留姿态的服装居中，其他商品默认底边在画面高度的 80%。已知像素尺寸时自动摆位将预估放大控制在约 1.5 倍内。只有宽高比时待成图再核实。留意 layout_advice 中的放大、占比偏小和半透明底边提示。优先换更清晰的原片，手动坐标不会自动缩小。缺 Pillow 时可用手动数组，例如 [50,82,58]。仍须预检，细小杂点、透明投影会影响实际占比。新套图的保护框若完全没覆盖商品，预检会停止。部分覆盖不能证明框住全部细节。

```json
{"background":"暖白无缝影棚，左上柔和漫射光","layout":"auto","cutout":"alpha","protect":[]}
```

对照原片检查领口弧线、细带、镂空和衣架是否被抠图吃掉。透明、缩放和投影均可能影响边缘。挂拍空景仅描写竖直背景，平铺仅描写俯拍底面，立体展示使用正面无缝背景。新保真方案会拦截部分商品资料原文误填，不能识别所有转述。背景描述和 repair 的 --instruction 会发送给模型，必须人工核对最终提示词，只写空景要求。商品本身有误时先核对原图或抠图，不要用重做背景来修款式。

套图换景需本机 Node、Playwright 与 Chrome。SHOT 是 current 内该项版本的 workspace。付费前先运行第一条，查看预检截图，核实轮廓、清晰度、摆放、原色与关键字标，再运行 preview。若主体超出画幅，先确认该方案没有在途或已提交订单，保留旧稿，在新工作区重新策划并用修正后的构图执行 prepare。已有订单时先核对原单，不得换目录重投。缺少依赖或原片不适合时停下，不能改为上传商品。第二条只在已取得背景、状态为 compose 后运行。

```bash
node scripts/compose.cjs SHOT PHOTO --proofs
node scripts/compose.cjs SHOT PHOTO 1
```

单图版本内编号固定为 1。合成后重新 preview。只接收对应原片、背景订单和构图的 product-01.png 与合成记录，不能用空背景、截图或随意改名文件代替。

### 商品有没有悬空

非服装换景合成后，在待审原稿上看 contact_note。画面有明确的水平承托台面时，选图前用当前原稿的 sha256 运行以下本机检查。不上传、不重新生图。俯拍、地板、无缝背景及不清晰的分界线由人确认，不把墙线视为桌沿。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO contact C1 --expect-image IMAGE_SHA
```

若实体底边明显高于检测到的台面，会保留原稿并另存向下平移的 contact-01.png。校正版以 candidate.sha256 重新核对。无法可靠判断时保留原位。打开审看页，检查底边、阴影、台面透视、完整性及商品细节。原稿疑似悬空时退回，或经商家明确同意仅作示意。商家选用校正版后才用 --corrected。以下为通用四项均已确认的例子，按实际编号、清单与判断替换。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C1 approve --corrected --expect-image CANDIDATE_SHA --checks match match match match --note "商家选用校正版，已核对底部接触、投影和商品细节"
```

打包只收选中版本。落点校正版文件名含 -contact。检查不会改变原订单、原片或背景，也不会代替商家选图。

## 按本轮计划执行

用户明确要制作本轮图片时按原范围执行。审核和计划校验由 Codex 内部完成，不要求用户重复确认费用或抄写编号。核实当前账户与配置，同一账户继续。PLAN 替换为最新 next.plan_id。改图加 --allow-upload，空景必须去掉。不得从子目录直接运行原批处理命令。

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
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C2 approve --sample-only --expect-image IMAGE_SHA --checks unknown unknown match unknown --note "商家对照挂拍确认腰结方向和两条飘带，用作营销示意"
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO review C1 reject --expect-image IMAGE_SHA --checks unknown unknown diff unknown --note "平铺少一条飘带"
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO repair C1 --expect-image IMAGE_SHA --instruction "腰结右侧须保留两条尖尾飘带"
```

先处理同批待审和中断项。repair 只做新预览，沿用原片、拍法与规格。返修指令写齐仍需保留的修正。旧版本及审看记录保留。换景返修只改空景描述，需重新预检。用户不想返修时直接交付已选图片并列出未完成项。

## 中断后先核对原单

先运行 preview。仅对状态 recover 的原编号运行下例。Sunburst 可查原单并尝试补下载，不提交新图。Nano 同步请求无法远程补下载，结果不明时先核对原记录与账单。订单号、文件、回执或计划不符时保留现场，禁止重投。若初始化失败且尚未形成订单，可修正后重试 prepare，未完成的本地草稿会单独保留。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO recover C2
```


## 交付已选成片

最后一张选用后自动在本工作区 execution/delivery 下写入 ZIP。交付本机审看页与 delivery.path 两个链接，说明最终选用的版本、用途、风险和待补实拍。每个单款工作区独立打包，按选图顺序命名，如 02-C2-flatlay-v2.png。原稿保留原文件字节和原有图片元数据，选用校正版时仅打包对应的本地 PNG，外发前由商家确认披露范围。仅含最新已选成片，换景只收本机合成的 PNG。不会加入参考图、退回稿、空背景、提示词、账单、审核备注和配置。

```bash
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO pack
python3 -B scripts/commerce_run.py --workspace WORK --reference PHOTO pack --selected-only
```

- 第一条用于全部选用后的旧项目、补包或复验。第二条仅在用户明确要先交付已选部分时使用，核对 delivery.omitted，告知未收录项。待审、退回及未提交图仍保留原状态。没有已选项时不出包。打包不读取密钥、不向模型发请求，继续制作须重新 preview。
- delivery.sha256 可核对交付包，delivery.files 为文件清单。重复打包复用内容相同的 ZIP。若 delivery_error 有值，先保留当前审核结果，核查磁盘、目录权限或文件冲突。由用户处理同名冲突后再执行 pack。不要为重新取包而重做图片、修改旧单或发送整个工作区。
