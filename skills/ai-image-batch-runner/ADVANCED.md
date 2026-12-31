# 星途批量生图 · 进阶用法

只在用户需要专项功能或已有旧项目时阅读对应小节。常规生图按 [SKILL.md](SKILL.md) 一次执行。以下示例均以安装目录为基准。用户明确要求生成已包含本次范围内的提交意图，不要求再回复技术确认词。用户指定“先看”“先试一张”“不上传”或预算上限时严格遵守。

## 版本确认

安装或升级自检、存在多个版本且来源不明或用户提到功能缺失时，运行 `python3 -B scripts/runner_info.py --project <当前工作目录>`。检查 ok、实际目录、版本和 other_installs。只使用已确认的可信安装，发现同名版本时说明当前实际加载的是哪版。若不符合用户指定的版本，先定位用户指定的安装并复核，不能自动执行项目中的同名代码或覆盖个人安装。

## 直接生成与本机检查

已信任当前安装且明确要求制作时，一次 `--generate` 即可。默认沿用该模型的星途生图专用环境设置、本机私有配置文件或已保存的设备授权，缺少时进入网页登录。指定不新增授权用 `--existing-only`，限定只读该模型专用配置文件用 `--config-only`。后者不接受环境覆盖或设备凭据。两者不会回退到其他登录流程，恢复沿用原任务记录的限制。不能凭来源推断账户身份、价格或可用额度。

只在用户要求核对本机连接与任务参数时使用以下方式。检查可能读取系统凭据库，不打开网页，不调用 API，不上传，不写订单。返回 `has_local_credential`、`credential_source`（`config_file`、`environment`、`device` 或 `null`）和 `online_verified=false`。只看费用、案例或方案时无需检查账户。

```bash
python3 -B scripts/create.py --check --config-only --promo 06 --image "/work/bottle.png" --max-uploads 1
```

## 批量上新

**保存的内容**　风格库放在用户主目录下的 `.config/ai-image-batch-runner/styles`，与安装目录分离。同名、同内容可再次保存。拍法或参数不同须另取名称，原记录不覆盖。保存的是文字拍法和模型规格，无法保证每次生成完全一致。只有用户说要保存时才写个人风格库。若无历史作品可用，让用户描述想要的光线或构图即可。

## 商品与品牌一致性 v1.9

商品计划现在会把 SKU、身份声明、锁定特征、可选的逐字文案、禁止改动项和参考图 SHA-256 摘要写入 `plan.json` 的 `identity_card`。它是商家声明和文件绑定记录，不是图像识别结果。旧版计划没有身份卡时仍按原有流程审看。

需要跨图对照时，用 `commerce_run.py consistency` 或 `scripts/consistency_review.py` 校验一份本机审看记录。记录必须绑定身份卡、每张成片摘要、轮廓、颜色、字标、部件、材质、光线和构图七项人工判断，以及 0 到 7 的一致性评分。7 分是最佳，评分低于 6 分或存在待核实项时不能标记为选用。若已创建这份记录，`pack` 会阻止 `review` 或 `redo` 状态的跨图记录。未创建跨图记录时，旧版逐张审看流程继续有效。

严格文案、Logo 和二维码不要交给模型排版。用 `scripts/layout_slots.py` 先固定 0 到 1000 的安全槽位，再把已核验的本机资产或短文案在成片后合成。Logo 和二维码槽位必须带 SHA-256 摘要，槽位不能越界或互相重叠。后合成只保证文件和位置可复核，仍需人工检查清晰度、裁切和平台安全区。

```bash
python3 -B scripts/product_identity.py /work/商品/plan.json
python3 -B scripts/consistency_review.py --card /work/商品/plan.json --create-input /work/商品/review-input.json --output /work/商品/consistency.json
python3 -B scripts/consistency_review.py --card /work/商品/plan.json --review /work/商品/consistency.json
python3 -B scripts/layout_slots.py --slots /work/商品/slots.json --source /work/商品/candidate.png --output /work/商品/final.png --asset logo=/work/商品/logo.png --asset qr=/work/商品/qr.png
```

本版本没有新增 OCR、Logo 识别、商品 embedding 或自动审美判断。模型输出的文字、细小孔位、车线、包装标签和跨图视觉身份仍须人工复核，不能据此宣称与外部生图 Skill 等效。

**全貌拍法**　新项目可用 `catalog.py --preview --whole --input-dir "/work/原图" --look "深灰台面，左侧柔光" --out-dir "/work/整件"`。也可配合已保存的风格，先确认它允许居中远景、保留原朝向和四周留白。未指定保存风格、画幅或比例时，目录会按原片方向自动选择横向、竖向或方形规格，横向鞋、包等商品优先 Sunburst 3456x2400 或 Nano 3:2。混合横竖商品需要拆成多个全貌项目。预览和首次生成使用同样的开关，预览结果的 `catalog.whole`、`catalog.style` 和 `catalog.prompt` 显示实际拍法与规格。目标是四边各留至少 12%，不保证精确像素。成片查看最外沿是否裁切、实际留白及细节变化。本机不自动裁图、不增加订单。全貌项目的索引为版本 2，恢复或扩批使用 v1.9.0 或支持该格式的版本。回退到 v1.7.0 仍可查看已保存图片，不能处理新版全貌项目。旧目录及普通项目保留原拍法和索引，个人风格文件格式不变。

**同一项目**　最初用 `--style` 或 `--look` 指定拍法。已有风格可在新项目明确覆盖模型、尺寸、质量或比例，切模型时按新模型的参数规则设置。扩批时沿用原成品目录和规格。目录中有项目索引 `.catalog/project.json`、每轮清单及结果，商品目录有成片和 `.image-batch` 订单记录。备份、迁移须保留这些隐藏目录及原图。记录里包含本机路径，分享时只交付选中的图片。旧版普通生图目录不会自动并入商品项目。

按用户本轮意图选择下面的一条命令。第一条只预览，其余两条会提交新增图片，按星途账户计费。

```bash
python3 -B scripts/catalog.py --preview --look "浅灰影棚，柔和侧光，正面全景，接触阴影" --input-dir "/work/原图" --out-dir "/work/浅灰系列"
python3 -B scripts/catalog.py --generate --style "黑金奢华" --image "/work/原图/001.png" --out-dir "/work/黑金系列" --max-images 1 --max-uploads 1
python3 -B scripts/catalog.py --generate --input-dir "/work/原图" --out-dir "/work/黑金系列" --max-images 10 --max-uploads 10
```

**判重范围**　以成品目录为界。原片完全相同，即使文件名变化也只处理一次。`catalog.duplicates` 列出本批的重复项，`skipped` 统计已完成的独立商品。`catalog.ignored` 是未纳入的顶层条目数，子目录不会自动展开。重新压缩、裁剪或换角度后文件内容会变化，不能据此推断同款。不同内容占用同一商品名或曾用名时停止。每次新增一张传输一次原片，同一批最多两个任务并行。若商品少于预期，先查重复项和忽略项，不能自动凑数。

**中断后**　保持原片路径与内容不变。用 `--resume` 核对已有订单，Sunburst 可查单补下载，Nano 仅核对本机。仅有准备记录、明确未提交的项目不会被恢复命令发出。用户明确要求继续生成后才能沿用原目录执行 `--generate`；已完成项跳过，状态不明时停止。遇到原片移动先放回原路径，损坏或缺失的订单记录需核对，不能删记录重跑。项目保留此前指定的连接限制，不会因续跑而放宽。

## 宣传片同款与换商品

宣传片 01–12 是文生图编号。其中 10 是《潮汐 03》，与「香水四格」改图独立。片中 12 使用 Windows 录屏中生成的春茶海报，沿用画册的原词，成图与旧画册有差异。使用 `--promo` 加镜头号或名称，脚本不会下载或上传预览图。`--brief` 用完整的新主题和事实替换案例内容，保留独立的构图与光线描述。用户提供原图且允许上传才加 `--image`。不要在同一指令混用 `--promo` 与 `--prompt` 或 `--apparel`。

```bash
python3 -B scripts/welcome.py --promo 第六镜 --json
python3 -B scripts/welcome.py --promo 香水四格 --json
python3 -B scripts/welcome.py --promo 服装三拍 --json
python3 -B scripts/create.py --preview --promo 06 --image "/work/necklace.jpg" --brief "红宝石项链，保留吊坠和链节，不加文字"
python3 -B scripts/create.py --preview --promo 服装三拍 --image "/work/coat.jpg" --max-uploads 1
python3 -B scripts/create.py --preview --promo 香水四格 --image "/work/bottle.jpg"
```

画册查询无需原图。`count` 是交付张数，`scene_count` 是场景数，`requires_image` 表示制作时是否需要原图。香水四格有四个场景，交付一张四宫格。服装三拍交付三张独立图片。

`create.py` 的预览和本机检查用 `reference_transfers` 表示正式执行时原图的计划传输次数，含随请求直接发送的原图。`temporary_uploads` 只统计计划复用的临时上传。有上传限制时使用 `--max-uploads`。

只在用户明确要求实际制作时把 `--preview` 换为 `--generate` 并指定新的 `--out-dir`。若用户明确指定 Nano Banana 3，使用该模型对应的规格，不传 quality，未指定分辨率时沿用 1K，画幅默认按镜头选 9:16 或 2:3。原镜头参数只验证过 Sunburst。中断按原目录 `--resume`，不重发。修改已有版本只做用户要求的张数。

## 一句话做创意图

收到一句创意需求、文生图或改写提示词时，按[选题与参数指南](examples/scenes/guide.md)理解交付目的。先区分创意稿、现有参考图、实物保真和上架资料。改图或保真交给对应流程。印刷终稿要求文字绝对正确时，保留指定原文，建议可控排版并人工校样。缺少必要事实只问缺项，不能套用案例的品牌、价格、日期或步骤。

1. 用户只说自然语言。由你负责语义审校和改写，按指南整理简报。先保留必须出现、绝不能出现的内容和逐字原文。检查视觉重点、构图留边、材质变化、文案顺序和模型参数。一次只讲一个创意。需要连续变形时用 transition 区分固定特征和变化起点。用 composition 覆盖不适合本题的模板。只改自己补的表现手法，不能替用户修改事实、品牌或规格。
2. 用标准输入把 UTF-8 JSON 交给 `python3 -B scripts/scene_compare.py --recommend`，多张独立创意用 `--recommend-batch` 和数组。只问建议时不落盘。出现 clarify 或 review，先自行修正与商家原话不符的创作指令，再离线复核。商家要求互斥或事实缺失时一次问清。检查 duplicates，不能擅自增减张数。再次对照原话读一遍最终稿，脚本无法判断所有语义。
3. 给出一个明确创意、推荐模型及规格、可用的最终稿和两至四项审看要点。只问提示词时仅给提示词。说明必要的改动。新稿未实测。兼顾速度和质量，明确要求试稿才用 draft。赶时间仍保留画质、模型、交付格式和查单要求。timing 只代表同规格历史样本，不能承诺时间或据此自动换模。
4. 明确要求新图预览或准备生成时，可在上述命令附加 `--preview-dir <新目录>` 一次完成审校、分组和免费预览。仅将同一账户、同一授权范围、可同时生成且无需逐张查账的独立任务放一起。先试后选、已有订单、上传或改图走对应流程。按下文核对 previews 各组费用及范围，用户已要求生成时直接按相应范围执行原计划。不得直接提交部分获准的整组。只复现内置原题才用 `--case … --prepare`。

**构图先看画框。** 依照指南用 framing 区分 whole 和 detail。整件写最外侧部件和可见背景，非对称留边分别核算宽、高，创意方向留足变化空间。微距只检查焦点与允许出框的部分。不要把文字边距套到实物上。出图后按 checks 先缩小看主体再放大核对四边和起点。违反硬要求时标记需改稿，保留原图，未授权不重投。

## 电商套图与上架准备

用户只问“还缺什么实拍”“主图和详情怎么排”时，先按[商品套图引导](examples/commerce/guide.md)核对图片与资料。由 Codex 看图，按单款单规格用 scripts/commerce_plan.py 输出本机提案。区分实拍、详情和营销示意。默认只排上架资料，不上传、不生成。仅明确需要展示图时加入对应拍法估算，原图不能上传加 --no-upload。先给出补拍重点和提案链接，报价未知要明说。计划不是订单，不携带执行授权。未使用套图方案的创意组图、单张或补下载沿用原入口。

各品类先看原片，按实物写可见的 features。服装写 source_pose，按实际结构选填 garment_part 和 hanging_support，裤装挂拍先核对腰头承托。已有平铺、挂拍或无人正面立体展示，优先按原姿态只做背景，原片在本机合成。可用 --keep-pose flatlay、hanging 或 display，构图文件可用 layout 为 "auto"。同姿态换景和换姿态改图分开预览、分开核价。改变姿态会上传并重绘商品。若必须保真，缺目标姿态就建议补实拍。别把立体图当作挂拍、平铺或上身照。

已有套图计划时，选试稿、继续做剩余展示图、复核商品、只改某张或补下载均按[套图执行与审看](examples/commerce/execution.md)，用安装目录的 scripts/commerce_run.py 操作原工作区。新选项先 prepare，已初始化先 preview。由 Codex 对照原片看图，用户明确选用后才记录通过。仅限本轮明确的制作和上传范围。换景可用 layout 为 "auto"。先看 layout_advice 并做本机构图预检。合成后看 contact_note，非服装商品有明确承托台面时，审看前先运行本机 contact，对照原稿和候选的接触面、阴影、遮挡。地板、俯拍或台面不明确时人工检查，不凭阴影判断落点。不要直接运行套图子目录的批处理清单。

审看时逐图查 current[].framing。先说哪张疑似截断、留白不足或未能测量，再对照原片看实图，说明误差和处理建议。已选用也要保留偏差说明。用户要求指定四周留白时在服装 prepare 或 repair 中用 --min-margin 百分数。遇到风险由用户决定接受还是修改，不能自动重做。仅凭截图或衣架外框不能保证实物尺寸。

服装套图先读 grade。ready 仅代表构图估算达标。adjust 时先放大核实商品完整、背景简单，确认后主动用 reframe 免费生成校正版供对照，保留原稿。redo 提示疑似截断，尤其看头顶、鞋底和挂钩，优先退回。manual 须人工看图，不自动重投。新方案按本款 features 原顺序核对。旧服装方案按领口、格纹、腰带和下摆。

用 preview --regions 标出各图对应局部，给用户可点击的审看页。优先看 detail_hints 中的 focus 区域，也要逐一检查其余位置。像素变化受取景、光线和标注影响，quiet 或无提示都不能替代核对。请逐字看 Logo，逐个数纽扣，检查领口和格线交点。按 preview 的 check_names 顺序记录 review --checks。未列专属特征也须逐项核对通用清单。疑似裁切、细节有差异或无法核实时先说明，商家明确仅作示意时加 --sample-only，退回时带上具体不符项。用户明确选校正版才用 --corrected 和候选摘要，不能把原稿选用沿用到校正版。说明 delivery_warnings 中的差异和待核实项。

最后一张选用后交付 delivery.path 的 ZIP 链接及选图明细。旧套图、丢失包或只想下载时用 pack。用户明确只取已选部分时用 pack --selected-only，说明未包含的编号。打包失败先查 delivery_error，保留已审结果，不重投。不要把工作目录、原片、配置或历史回执发给客户。

## 用户给一张商品图和一句目标

商业摄影的取景、材质和逐镜保留项见[拍法与例子](examples/creative/photography.md)。直接制作按主指引执行。以下本地提案适用于明确需要保存或比较方案的场景。

按 [商品创作引导](examples/creative/guide.md) 看图、策划和预览。先用视觉能力查看真实图片，分清可见特征与未知信息，替用户写简报。无需用户准备提示词、JSON 或清单。已有明确目标就跳过画册介绍。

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
- 客户换自己的衣服时，先看原片和实际姿态，在工作区重写格纹裙专属特征与路径，按本次明确要求执行。保真平铺或挂拍使用空景方案，不能把这三条改图提示词作为空景提交。

按 works 中的编号展示预览，对应提示词在 `examples/gallery/prompts/<编号>.txt`。模型为 `gpt-image-2.6-sunburst`，画质 max。竖图交付 2400 × 3456，横图交付 3456 × 2400。星途网关有裁切与缩放，提示词里的 8K 仅为创作要求。

1. 商业广告含 07-harbor、01-tide 和 05-campaign。后两张对照香水产品照与四宫格广告。
2. 人物含 03-orbit、04-return 和横图 08-couture。前两张对照角色与三联分镜。四宫格与三联分镜各是一张图。
3. 中文图文含 02-tea 和横图 06-atlas。正式使用前复核文字与科普内容。

高清包 `Sunburst-Max-11.zip` 可独立解压至工作区，打开 `portfolio/index.html`。复用香水、人物改图的高清参考或查看交付 PNG 时才需要它。服装参考图已随安装包提供。找不到时请用户提供作品包，或在[发布页](https://github.com/wangtu-cn/ai-image-batch-runner/releases)查找对应附件。不要把预览 JPEG 当成原始参考图，也不要将作品包解压到安装目录。

用户要用自己的产品时，先确认参考图和要保留的品牌细节。可将 `examples/campaign.tsv` 与三条提示词复制到工作区，改用用户的素材路径。它使用旧版 harbor.jpg 规划上新、特写和菜单三张草稿，尚未生成。旧版 manifest.tsv、edits.tsv、harbor.tsv、couture.tsv 保留供兼容使用。

## 按场景选模型与对比试稿

用户需要对比含参考图的场景，或查询原有八题时，先免费查 `python3 -B scripts/scene_compare.py --scene relight`，将 relight 换为对应场景。主图 product、品牌广告 ad、中文海报 poster、时装 fashion、商品换景 relight、角色一致性 character、科普信息图 atlas、四格详情 detail。不带参数列出全部。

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

- 用 `scripts/image_login.py login --model gemini-nano-banana-3` 连接。避免复用 Sunburst 或 dyops 的凭据。
- 已有清单按下文使用计划校验。请求走星途 `/v1beta/models/gemini-nano-banana-3:generateContent`。中断或返回异常后保留任务记录，`--resume` 仅核对本地状态。没有异步补下载，不自动重试或换目录绕过。
- 交付后从本次报告的成功行读取 `image_width` 和 `image_height`，按「请求 8K，交付 6656 × 9984 像素」这样的格式汇报，以当前文件为准。这里记录 JPEG 编码宽高，不推算原生渲染分辨率。产品改图要对照参考核对商标、小字和编号。
- 同步请求中断时，先保留原报告。按 `interruption_phase` 说明是在收到响应头之前（before_headers），还是在读取响应体时（response_body）。`interruption_kind` 仅是本机观测的异常类别，unknown 表示原因不明。无响应头也可能已送达，HTTP 200 后中断也可能已计费。核对用量前不得补交，核对本地状态时用独立的 `--results` 路径保留首次诊断。

## 提交前预览

已有 TSV 清单、用户要求报价或原工作区需要绑定计划时，可用以下入口离线预览。普通新图直接用 create.py。

```bash
python3 -B scripts/run_image_batch.py --async --manifest examples/gallery/generate.tsv --out-dir /path/to/workspace/portrait --size 2400x3456 --quality max --preview
python3 -B scripts/run_image_batch.py --async --manifest examples/gallery/landscape.tsv --out-dir /path/to/workspace/landscape --size 3456x2400 --quality max --preview
python3 -B scripts/run_image_edit_batch.py --async --manifest /path/to/portfolio/edits.tsv --out-dir /path/to/workspace/edits --size 2400x3456 --quality max --preview
python3 -B scripts/run_image_edit_batch.py --async --manifest examples/campaign.tsv --out-dir /path/to/workspace/campaign --size 1024x1536 --quality low --preview
```

1. 核对提供商、模型、尺寸、质量、输出位置，说明新提交、跳过、替换、待核对和临时上传数量。出错先解释哪一项需要处理。检查 review_rows 与每行 action，recover 需查原单，pending 尚未提交，verify 或 blocked 需核实，excluded 不在本次补交范围。
2. 预览不读取密钥或自动识别账户，默认按星途 www 地址规划。其他服务用 `--preview-base-url` 明确指定不含凭据的公开 HTTPS API 基址。只在用户给出单价时加 `--unit-price-usd`，如实说明 cost.source。星途历史样本须注明日期、折扣前及非实时报价。未知费用请明确说明，不填零。零新提交也不能推断原单免费。
3. 如已有明确覆盖该范围的授权，直接继续。只问影响执行的缺项。仅在实际请求需要时检查本地配置。保持同一账户、路径、参数和输入，移除 `--preview`、`--unit-price-usd`、`--preview-base-url`，加 `--expect-plan` 和原 plan_id 执行。计划不一致时停止，重新预览并核对授权。计划可检测配置路径和请求内容变化，无法检测环境中的账户替换或费率变化。不要去掉校验绕过冲突。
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

## 星途连接和兼容配置

星途官方地址为 `https://www.xingtudeep.cloud`。旧工作区需要登录时，在受信任的安装目录使用 `scripts/image_login.py login --model 模型全名`。给用户看短码和星途页面，等待同一命令结束。用户不需要执行终端命令。网页连接限对应生图模型。旧版已有的独立生图配置优先，无需迁移。

The dedicated `XINGTU_IMAGE_API_KEY` setting is always routed to Xingtu and takes precedence over generic API settings. To use another OpenAI-compatible API, supply both `OPENAI_BASE_URL` (including its API prefix) and `OPENAI_API_KEY` together in the process environment or the same private file, with no Xingtu key configured. Use `--env-file` to select an alternative private config for a batch. A standalone `OPENAI_API_KEY` does not fall back to Xingtu.

## GPT image delivery

Use the bundled scripts for both generation and edits. Update the entire skill directory together. The scripts use Python 3.9+ and the standard library.

- Leave `--response-format auto` in place for normal runs. It requests `response_format=url` for the Xingtu HTTPS bases `www.xingtudeep.cloud/v1` and `xingtudeep.cloud/v1`. Other providers receive no response_format field unless requested.
- To override the provider default, use `--response-format url` for a link, `b64_json` for inline bytes, or `omit` to send the original request without the field. `--output-format` still chooses the image file format.
- The runner accepts either URL or Base64 results. It downloads signed HTTPS links without the API key, validates the image and saves it under the manifest filename. Never print, persist or share signed URLs. Keep the private config and API key out of downloads.
- After a transient download failure, retry only the original GET (up to three retries, handled by the runner). Never automatically repeat a paid generation or edit POST. For HTTP 424, a timeout, or a failure during download or save, check the provider record and obtain approval before any new billable submission. A missing file alone does not prove that generation failed.

## Batch Generation

Use a tab-separated manifest without a header. Each row has two columns: `prompt-file<TAB>output-file`. Prompt paths are relative to the manifest unless `--prompt-dir` is set. Output paths are relative to `--out-dir`.

For a manifest with a preview, use the matching --expect-plan ID. Keep the same workspace and exact input files. This example is offline.

```bash
python3 scripts/run_image_batch.py \
  --async --manifest examples/manifest.tsv \
  --out-dir /path/to/workspace/generated --preview
```

For a manifest, verify the correct file and use the requested parameters. Ask only about material ambiguities. Generation defaults to `--size 1024x1536 --quality low --concurrency 2`.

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

- 同组多张独立图用 `--progress-page`，批量推荐已为多行组附加该选项。普通 TSV 预览和执行时可手动加。免费预览不写进度页。实际运行时持续读取 stderr，看到 `[progress-page]` 后直接给用户本地链接，出现 `[complete]` 时按本批清单及时展示已保存的原图，不必等全批结束。仅分享本机审看链接，不对外发送工作目录。
- 本地页约每两秒刷新，按结果到达次序排列，结束后停止。若十分钟没有写入，手动刷新或查终端。每次运行新建页面，图片链接指向当前输出文件，不作永久存档。跳过表示本地已有，未提交、任务失败、待核对原单各自说明。若进度页不可用，以逐行结果和回执为准，禁止为刷新页面重新下单。
- `first_ready_seconds` 是本次执行首张新保存的用时，`ready_seconds` 是从本次批处理开始到该行保存完成的累计秒数。跳过不计。异步已受理任务出现连接中断、超时、读取不完整或无 Retry-After 的 502/503/504 时，每次运行每个任务仅按原编号额外查询最多两次，退避 1、2 秒，不延长超时预算。不会自动重发生成、改图或按订单号查找请求。其他错误按 Recovery 处理。
- `polls` 包含查找、常规进度查询和重查。`poll_retries` 只计额外查询，`poll_retry_reasons` 标明触发原因，`poll_retry_wait_seconds` 已计入查询用时。查单恢复成功不等于节省了确定秒数。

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
