# 星途批量生图 · AI Image Batch Runner v1.8.0

[官网安装与升级](https://image.xingtudeep.cloud/skill/) · [安装指南与文件校验](https://image.xingtudeep.cloud/install.md)

附上商品照片，告诉 Codex 想要什么图。首次使用某个模型时，星途网页会显示账号、模型和本机短码。核对一致后点一次「确认授权」，回到对话等待成图。以后在同一台电脑上用这个模型，明确要求生成就直接执行。无需自己运行 PowerShell 或复制密钥。

| 你说的话 | Codex 会做什么 |
|---|---|
| 「做一套服装电商图」并附一张原图 | 直接做平铺、挂拍、成年模特上身、生活场景各一张，默认 Sunburst，2048×3072、high、PNG |
| 「先试一张挂拍」 | 只做这一张 |
| 「按刚才的方案做一张，只用已有连接，原图最多传一次」 | 直接按限定范围执行。缺少对应模型的连接就停止，不弹出新的授权页 |
| 「帮我查本机能不能用这个模型，做这套要传几次原图，先不生成」 | 只核对本机凭据来源、出图张数和传图次数，不联网验证账户或额度 |
| 「做一张 Nano Banana 3 的 4K 竖版春茶海报，2:3」 | 用指定模型和画幅做一张 JPEG |
| 「先看提示词和价格」「先不上传」 | 只提供建议或本机预览，不启动网页登录或生成 |
| 「刚才断了，帮我找回来」 | 先查原单和本地记录，不重新生成 |

**计费与管理**　授权本身免费。实际生图、改图按星途账户价格结算，改图会上传指定参考图。同模型的设备连接有效期为 90 天。在[星途密钥管理](https://www.xingtudeep.cloud/keys)按设备和短码可调整额度、停用或删除。额度用完后暂停新单，单笔和在途任务可能超额。授权不会复用 dyops 的凭据。撤销可阻止新的模型调用，已受理的订单仍需核对结果和账单。

[Skill 使用方法](skills/ai-image-batch-runner/SKILL.md) · [进阶指南和旧任务恢复](skills/ai-image-batch-runner/ADVANCED.md) · [GitHub 历史版本](https://github.com/wangtu-cn/ai-image-batch-runner/releases)

## AI 商业摄影师

把原片交给 Codex，说明想让人看清什么。比如「用同一束晨光拍两张，第一张拍整只包，第二张只看提手左端的缝线，先给方案」。第一张需要看清轮廓、颜色和标识，第二张会保留针脚与提手的连接关系，画外的标识无需再画。可以只要一张，也可以逐张指定不同要求。

[拍法示例](skills/ai-image-batch-runner/examples/creative/photography.md)说明怎样借用样片灯光、按可见表面安排反光和留白。参考图改图仍需核对原片，尤其是商标、结构、文字和真实色差。拍摄示意不能代替实物证明。

「这批新品每款做一张，居中拍全，四周留背景」可以在新批次启用全貌拍法。后续补新品保持同一构图。留白是拍摄目标，实际比例以成片为准。原有批次不切换拍法，全貌批次需要支持该格式的 v1.8.0 或后续版本才能继续处理。

## 把满意的拍法用到下一批新品

可以从一张满意的广告开始，也可以直接描述拍法。只想看看效果方案时，说「先预览，不上传」。

| 对 Codex 说 | 得到什么 |
| --- | --- |
| 刚才这张的黑底和金色轮廓光很好，存为「黑金奢华」 | 本机保存布光、构图和出图规格。保存本身不上传、不生成。 |
| 用「黑金奢华」给「新品原图」里的 20 款商品各做一张，放进「黑金成品」 | 每张原片对应一张图，按商品名分目录保存，可边出图边看。 |
| 原图目录又加了 10 款，沿用「黑金成品」，只做新品，最多 10 张 | 核对原项目，跳过已完成的商品，只提交新增项。超出上限会停下。 |

每款放一张原图。只读取指定文件夹第一层，原图和成品分开放。相同文件改名仍可识别。不同角度或重新压缩的图片可能被视为另一款。风格用文字和模型规格复用，成片的商标、颜色和商品细节仍需核实。[批量上新与中断恢复](skills/ai-image-batch-runner/ADVANCED.md#批量上新)

## 把宣传片里的镜头换成你的创意

先对 Codex 说「打开星途宣传片画册」。也可在安装目录打开 `examples/promo/index.html`。点一张图就能看大图、复制同款指令、换商品指令或原提示词。离线查看和复制免费。将生成指令发给 Codex 后按账户计费，使用自己的商品图时会上传这张原图。

| 想看到的效果 | 可以直接说 |
|---|---|
| 免费看改图案例 | 香水四格和服装三拍各出几张？先给我看案例 |
| 先看汽车广告 | 只看宣传片第 03 镜的提示词和规格，不生成 |
| 珠宝同款 | 按宣传片《一束祖母绿》原提示词做一张同款 |
| 换成我的产品 | 参考宣传片第 06 镜的布光，给我附的红宝石项链做一张，别加字 |
| 换主题 | 用宣传片《柠檬海港》的微缩手法，做一张云南咖啡庄园广告，画面不要文字 |
| 三张独立商品照 | 按宣传片服装三拍，给这件风衣做平铺、挂拍、模特上身各一张 |
| 一张四宫格 | 按宣传片香水四格，保留我附的瓶子，换四个场景排成一张图 |

| 03 · 潮线追光 | 06 · 一束祖母绿 | 08 · 天光之庭 | 11 · 纸鹤入云 |
|---|---|---|---|
| ![汽车](skills/ai-image-batch-runner/examples/promo/previews/03.webp) | ![珠宝](skills/ai-image-batch-runner/examples/promo/previews/06.webp) | ![建筑](skills/ai-image-batch-runner/examples/promo/previews/08.webp) | ![纸雕](skills/ai-image-batch-runner/examples/promo/previews/11.webp) |

宣传片 12 镜按片中顺序独立编号，与原画册文件名分开。明确做同款时沿用 Sunburst max，以上四镜 2160×3840，其余 2400×3456。未指定其他要求时，开场每个镜头只出一张。画册以预览图展示实测作品，相同的提示词不能保证每次得到相同的图。普通文生图和四张服装套图仍沿用原有默认设置。

## 说一句需求，先看创意稿

> 给黑樱桃苏打做一张菜单横图，杯里要冒泡，不要文字和吸管。只给方案。

Codex 会建议一个构图、一款模型和一份可复制的提示词。换成单瓶主图，就优先表现字标和透明材质。需要门店上新海报，会优先安排标题与日期。指定了 PNG、断网查单或模型时先核对兼容性，冲突时先说明。

**先审稿，兼顾出图速度。** 例如「折扇边缘变成海浪」，可以靠扇钉和扇骨保持辨识度，让折痕自然延伸到浪尖。Codex 会先查文案、留边、创意和模型要求有无冲突，再给出一份定稿。

多张独立需求可一起审校，重复稿会提示核对。明确要求生成时，同规格的独立图片可两张并行。赶时间也保留指定画质。历史同规格耗时只作参考。先试一张再选的任务仍按顺序走。

**先看画框，再看创意。** 例如“整台相机在左，肩带向右变成河流”。整机需要看见机顶和底部外的背景，肩带展开的方向也要有空间。微距图则保留局部取景。指定左右各留 10% 又要求占宽 85% 时，会先确认取舍。

多张同组创意图生成时，打开本地进度页就能先看已经保存的图。普通清单可在预览与执行时加 `--progress-page`。星途异步任务拿到编号后，短暂查单中断最多额外查询两次原任务。没有自动重投。

[查看一句话推荐示例与参数规则](skills/ai-image-batch-runner/examples/scenes/guide.md)。建议来自相近的历史样片，新稿尚未实测。生成之前仍要核对清单与费用。

在 Skill 目录运行 `python3 -B scripts/scene_compare.py --library` 浏览，或用 `--category food` 只看食品饮料。当前收录 13 组星途双模型实测，每题每款模型各一张。[查看六个新题的选型和局限](skills/ai-image-batch-runner/examples/scenes/guide.md#六个新题的实测观察)。浏览免费。要求生成时直接按所选模型提交。原有八题仍可通过 `--scene` 查看。

## 一张商品图，先看上架还缺什么

发一张商品图给 Codex，说「准备上抖音商城，帮我排主图和详情，列出最该补拍的照片。另算一张挂拍的费用，先不上传。」

先看本机方案。正面实拍、其他角度、局部近照、款式说明和规格页分别列出依据。近照可以复用，参数不明会留空。另选展示图才估算生成次数，首张已经包含在整套里。按商家提供的资料和 Codex 看图结果整理，实际发布前仍需商家复核。支持服装、美妆、食品、鞋包、数码和家居六类策划。

在安装目录[免费试用套图策划](skills/ai-image-batch-runner/examples/commerce/guide.md)，以下示例使用内置格纹裙。将输出目录替换为新的工作区，打开生成的 `proposal.html`。仅整理本机资料，无需密钥。

```bash
python3 -B scripts/commerce_plan.py --brief examples/commerce/dress.json --reference examples/gallery/tartan-dress.webp --workspace /path/to/new-workspace --marketing flatlay hanging model --size 2400x3456 --quality max
```

## 先看挂拍，满意再做另外两张

对 Codex 说「先看挂拍，确认腰带和格纹后，再做平铺和上身」。[套图审看页](skills/ai-image-batch-runner/examples/commerce/execution.md)把原片与各版本放在一起。首张选用后，下一轮只列剩下两张。平铺少了一条飘带，可以只退回这一张，保留挂拍和上身图。用户指定先审看时按要求分步执行，订单中断先查原单。

服装改图会上传原片，格纹与版型仍需逐张核对。数码等商品换景只发送空景描述，使用本机 Node、Playwright 与 Chrome 预检并合成。脚本校验订单和文件，商家决定选用哪些图片。

## 保留这件商品的细节

- **换款也能用**　「这次是牛仔裤，挂拍别遮住腰头，平铺要看清裤脚。」按商品结构选择承托方式，逐项核对本款细节。没列专属特征也会检查外形、颜色图案、部件位置和边缘。
- **换景先看落点**　「把手提包放到桌上，先看会不会悬空。」六类商品都可自动摆位。已知输出像素时，自动摆位将预计放大控制在约 1.5 倍以内。画面有明确台面时可在本机检查落点，疑似悬空就并排看原稿和下移方案。分界不清时保留原位，人工确认接触面。
- **姿态不变**　「这件衣服已有挂拍，换成浅色墙面，别重画衣服。」只生成背景，商品原片在本机合成。平铺和无人正面立体展示也可保留原姿态。可按轮廓自动摆位，先核对保护区和清晰度。
- **需要换姿态**　「这条裙子要做模特图。领口要浅，结在画面右边，保留两条尖尾飘带。」每张改图沿用本款特征。返修时指出偏差，同时提醒模型保留已确认的部分。参考图改图会上传商品，仍可能改变款式。
- **看局部再选**　「把领口、格距和腰带分别放大给我看。」本机审看页可标出局部像素变化较大的位置。光线或姿态变化也会触发提示，仍需逐项看图。疑似截头、商品有差异或未核实的图片应先退回，商家明确只作示意时交付包标记为 `-sample`。

[查看保真拍法与商品简报](skills/ai-image-batch-runner/examples/commerce/guide.md) · [查看局部对照与返修步骤](skills/ai-image-batch-runner/examples/commerce/execution.md)

## 检查画面，打包已选成片

可以说「平铺四边各留一成，帮我看看裙摆有没有出框。选完把原图打包给我」。审看页会列出疑似裁切方向、轮廓占比和留白估算。浅色衣物、阴影和复杂背景可能影响判断，仍需对照原图确认。服装自动测量可选用 Pillow 9.1 及以上版本，无法测量会提示人工检查。换景显示本机合成位置。

已经拍全但太贴边？可以说「别重新生图，帮我给这三张补留白，再对照原片看看领口、格纹、腰带和裙摆」。背景简单时，Skill 在本机等比缩小整张成片并延展边缘，复测达标后另存 PNG，保留原稿和原订单。原稿与校正版可并排比较。裁掉的内容无法靠补边恢复，商品细节仍需逐项审看。

全部选用后自动生成该款的 ZIP。平铺返修后只收选用的新版，旧稿保留在工作区。也可以说「先打包已选的两张」，其余图片留待以后决定。[查看构图检查与交付步骤](skills/ai-image-batch-runner/examples/commerce/execution.md)。

## 同一条格纹裙，三种拍法

| 一张参考图 | 平铺 | 挂拍 | 模特上身 |
|---|---|---|---|
| [![格纹裙参考图](skills/ai-image-batch-runner/examples/gallery/tartan-dress.webp)](skills/ai-image-batch-runner/examples/gallery/tartan-dress.webp) | [![平铺](skills/ai-image-batch-runner/examples/gallery/previews/09-flatlay.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/09-flatlay.jpg) | [![挂拍](skills/ai-image-batch-runner/examples/gallery/previews/10-hanging.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/10-hanging.jpg) | [![成年模特上身](skills/ai-image-batch-runner/examples/gallery/previews/11-model.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/11-model.jpg) |
| [参考图来源](https://dummyjson.com/products/166) | [平铺提示词](skills/ai-image-batch-runner/examples/gallery/prompts/09-flatlay.txt) | [挂拍提示词](skills/ai-image-batch-runner/examples/gallery/prompts/10-hanging.txt) | [模特提示词](skills/ai-image-batch-runner/examples/gallery/prompts/11-model.txt) |

看腰间偏右的黑色蝴蝶结和两条飘带，再比较三张图的裙摆。2026 年 12 月 25 日，星途 Sunburst max 用同一张公开参考图独立改图三次，分别用时 40.5、45.3、35.8 秒，含传输与保存。每张交付 2400 × 3456 PNG。格线间距、褶皱和比例经过重绘，实际版型仍需核对实物。

参考图来自 [DummyJSON 的 Tartan Dress](https://dummyjson.com/products/166)。项目代码许可不涵盖这张第三方图片，公开分发或商用前请先确认授权。

**免费查看**　对 Codex 说「打开格纹裙案例，放大看领口和腰结」。安装后也能直接打开 `examples/gallery/index.html`。查看对照、复制提示词都无需密钥。[三张改图清单](skills/ai-image-batch-runner/examples/gallery/garment.tsv) 用于复现实测，重新生成会上传参考图并可能收费。

> 换成我的服装图，先判断哪种拍法适合。保留原来的花纹、颜色和配件，先给我看方案和费用，不上传、不生图。

## 给一张商品图，先看一套方案

把商品图发给 Codex，说「用这款香水做 5 张小红书图片，清晨海边的感觉。保持瓶型和编号，先看方案与费用，不提交。」

Codex 会根据照片整理要保留的细节、说明哪些信息还无法确认，规划不同镜头并推荐模型。打开本地提案就能看首张与整套的预估费用、逐张提示词和验收要求。试稿属于整套，第一张通过后再预览其余 4 张。

**免费体验**　从安装目录运行下面的命令，将工作目录改为尚不存在的本机路径。用内置虚构香水示例即可生成提案，不会提交生图或读取密钥。

```bash
python3 -B scripts/creative_plan.py --brief examples/creative/brief.json --reference examples/gallery/previews/01-tide.jpg --workspace /path/to/workspace/first-plan --size 2400x3456 --quality max
```

打开输出目录的 `proposal.html`，图片来自原始参考路径。命令行工具将已整理的简报编排成提案，照片识别与创意撰写由 Codex 完成。请保留原图与目录，避免把私有路径或客户素材对外分享。真实改图会上传参考图并产生费用。[了解试稿与整套流程](skills/ai-image-batch-runner/examples/creative/guide.md)

### 商品上的数字必须准确怎么办

可以说「相机镜头上的 35mm 必须保留。用原图做三张不同景别的海边商品图，只生成空背景，先看轮廓和费用。」

**商品保真模式** 使用透明 PNG、静态透明 WebP 或按实物描出的轮廓。付费前可在本地查看摆放效果。确认后只将空景提示词发给星途，再在本机按原比例放回商品。需要原始商品照片和支持本地画布、Web Crypto 的现代浏览器。可选 Node、Playwright 和 Chrome 自动批量导出。常规改图和免费提案仍只需 Python。

仅适合同机位、无遮挡的构图。保真模式 Nano 最高支持 4K，常规改图仍可使用 8K。透明折射、手握和复杂反光需要另行处理。合成后仍应逐字核对，特别是缩小后的小字。详见[保真预检与交付](skills/ai-image-batch-runner/examples/creative/guide.md#商品保真)。

### 服装、鞋包和瓶罐怎么拍

Codex 先看照片再选拍法。瓶罐、音箱、能站稳的手袋可用桌拍，平铺衣物用垂直俯拍，带衣架和挂点的原片可用挂拍。明确要上身效果时，用指定参考图生成模特图。原片姿态不合适时会说明需要补拍的角度。

打开本机工作台，先看保护框是否完整罩住字标，再检查每张的放大倍数和原片细节提示。框线只在预览中显示。原片带软阴影时，工作台会估算实体底边，请特别检查球形商品和透明包装。

### 让商品自然落在桌面上

对 Codex 说「相机放在海边的木桌上，镜头铭文和品牌别变，帮我匹配环境光和投影，先看方案」。打开本地保真工作台，选择原片和生成好的背景，在「场景融合」里检查桌沿、投影和商品底边。可以手动调整，也能随时关掉对照。

- 使用 `--preserve --blend` 规划，命令行成片另存为 `blend-01.png` 等。旧订单有背景和回执即可[复用底图](skills/ai-image-batch-runner/examples/creative/guide.md#让商品融入桌面)，本地重合成不产生生图费用。
- 先为字标、颜色和规格指定保护区，再对其他区域轻度匹配环境色。未指定保护区时不调整商品色彩。
- 适合水平桌面。桌沿、光向和阴影都是图像估计，仍需核对。复杂遮挡、透明折射和大面积白边需另行处理。

## 八个场景怎么选模型

问 Codex「要保留香水瓶上的型号，背景换成夜景。两个模型先试哪个？只说建议，不提交。」它会从对应实测里指出具体差异，并给出交付检查项。场景涵盖产品主图、品牌广告、中文海报、时装、产品换景、角色一致性、科普信息图和多宫格详情。

2026 年 12 月 25 日，星途两个测试账户各跑了 8 张新图。Sunburst max 的单张端到端耗时中位数为 57.6 秒，Nano Banana 3 4K 为 40.3 秒。每题各一张，图片规格和交付方式不同。商品换景这组 Sunburst 用时 41.1 秒，Nano Banana 3 用时 65.8 秒。选型时应结合具体场景。

在安装目录可先查场景建议，或在工作区准备同一示例的两个计划。后者会写两份 TSV 并分别运行原有的离线预览，不读取密钥或提交图片。

```bash
python3 -B scripts/scene_compare.py --scene relight
python3 -B scripts/scene_compare.py --scene poster --prepare /path/to/workspace/comparison
```

不带参数列出八个场景。示例用仓库中的提示词和参考图。改成自己的任务时请重新准备清单与预览。两边实际提交分别计费，未知价格不估作零。需要异步补下载请优先考虑 Sunburst。

## Sunburst 实测画册 · 其余 8 张作品

走进柠檬里的海港，看看工程师瞳孔中的火光，再沿着金色茶溪读一幅中文海报。点图看大图，点标题看实际提示词。

| 饮品广告 | 电影剧照 | 中文海报 |
| :---: | :---: | :---: |
| [![柠檬海港](skills/ai-image-batch-runner/examples/gallery/previews/07-harbor.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/07-harbor.jpg) | [![最后一班飞船](skills/ai-image-batch-runner/examples/gallery/previews/03-orbit.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/03-orbit.jpg) | [![春山有信](skills/ai-image-batch-runner/examples/gallery/previews/02-tea.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/02-tea.jpg) |
| [柠檬海港 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/07-harbor.txt) | [最后一班飞船 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/03-orbit.txt) | [春山有信 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/02-tea.txt) |

**一张参考图能延展出什么？** 对照《潮汐 03》和四格广告，看看不同布光下的瓶盖、金色颈环与字标。再对照《最后一班飞船》和《归途》，观察同一角色在三个镜头中的眉疤和雀斑。四格广告与三联分镜各是一张图。

| 商品摄影 | 系列广告 | 人物分镜 |
| :---: | :---: | :---: |
| [![潮汐 03](skills/ai-image-batch-runner/examples/gallery/previews/01-tide.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/01-tide.jpg) | [![一瓶香水，四种光](skills/ai-image-batch-runner/examples/gallery/previews/05-campaign.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/05-campaign.jpg) | [![归途](skills/ai-image-batch-runner/examples/gallery/previews/04-return.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/04-return.jpg) |
| [潮汐 03 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/01-tide.txt) | [一瓶香水，四种光 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/05-campaign.txt) | [归途 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/04-return.txt) |

**横向大画面**　从一页可可工艺图鉴到一张礼服设定稿，放大查看文字、材质和多视角细节。

| 知识图解 | 角色设定 |
| :---: | :---: |
| [![可可的一生](skills/ai-image-batch-runner/examples/gallery/previews/06-atlas.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/06-atlas.jpg) | [![花与薄纱](skills/ai-image-batch-runner/examples/gallery/previews/08-couture.jpg)](skills/ai-image-batch-runner/examples/gallery/previews/08-couture.jpg) |
| [可可的一生 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/06-atlas.txt) | [花与薄纱 · 提示词](skills/ai-image-batch-runner/examples/gallery/prompts/08-couture.txt) |

### 如何使用画册

- **离线看图**　安装后打开 `examples/gallery/index.html`，可以筛选作品、复制提示词、切换参考图。浏览与复制无需密钥，不会提交生图请求。
- **查看高清原图**　独立作品包 `Sunburst-Max-11.zip` 可在对应版本的[发布页](https://github.com/wangtu-cn/ai-image-batch-runner/releases)查找。解压到工作区，打开 `portfolio/index.html`。原图包无需安装，请放在 Skill 目录之外。
- **复用案例**　对 Codex 说“用《春山有信》的构图，换成桂花乌龙，只做一张，先看提示词和费用”。内置 `examples/gallery/generate.tsv` 和 `landscape.tsv` 分别对应四张竖图与两张横图。高清包内的 `portfolio/edits.tsv` 配有香水和人物改图所需的原始参考。服装专题的三次改图另用 `portfolio/garment.tsv` 与 `portfolio/tartan-dress.webp`。
- **画质与来源**　共 11 张，均使用 `gpt-image-2.6-sunburst` 和 `max`。交付 PNG 为 2400 × 3456 或 3456 × 2400，经过网关裁切与缩放。提示词中的 8K 仅为创作要求。各图创意来源见画册详情。《潮汐 03》改编自 [API Models 商品摄影提示结构](https://github.com/apimodels/gpt-image-2-prompts)，调整了商品、场景和布光，原资料采用 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。

## 第一次使用

把这句话发给 Codex。安装时只需从星途官网获取一个完整的 ZIP 文件。

> 请按 https://image.xingtudeep.cloud/install.md 安装或升级星途 AI 批量生图 Skill 至官网正式版，保留原配置和作品，装好后自检，先不生图。

安装后重新加载 Skill。若新版功能没有出现，请让 Codex 从当前加载的目录运行 `python3 -B scripts/runner_info.py --project .`，核对实际版本和其他同名安装。优先明确指定可信目录，保留旧版直至确认无误。要试试自己的商品，附上原图后直接说。

> 请保留产品外形、包装和品牌字标，按上新海报、微距特写和菜单配图分别设计一张。先给我看三条提示词和费用预览，不上传、不提交。

## 使用星途 Nano Banana 3

对 Codex 说「用星途 Nano Banana 3 做一张 1K、2:3 的春茶海报，先预览提示词和费用，不提交」。也可以附上一张产品图做参考。未指定模型时继续使用 Sunburst。

| 选项 | Sunburst | Nano Banana 3 |
|---|---|---|
| 模型 | `gpt-image-2.6-sunburst` | `gemini-nano-banana-3` |
| 尺寸 | 像素宽高与质量 | 1K、2K、4K、8K 档位及宽高比，默认 1K、1:1 |
| 交付 | 支持星途异步订单 | 原生同步 JPEG，清单输出用 .jpg 或 .jpeg |
| 中断处理 | 异步订单可查询并补下载 | 先查用量，禁止自动重发 |
| 已有手动配置（可选） | `XINGTU_IMAGE_API_KEY` | `XINGTU_GEMINI_IMAGE_API_KEY` |

下面两条命令只预览。分别借用画册的春茶提示词和香水预览图，供比较模型使用。画册展示的是 Sunburst 成品。实际分辨率与费用以星途交付和账单为准。

```bash
python3 -B scripts/run_image_batch.py --model gemini-nano-banana-3 --size 1K --aspect-ratio 2:3 --manifest examples/gemini.tsv --out-dir /path/to/workspace/tea --preview
python3 -B scripts/run_image_edit_batch.py --model gemini-nano-banana-3 --size 1K --aspect-ratio 2:3 --manifest examples/gemini-edit.tsv --out-dir /path/to/workspace/perfume --preview
```

首次使用 Nano Banana 3 会独立连接。已有手动生图配置优先，不会被网页连接覆盖。两种模型各自使用独立凭据，勿将密钥发到聊天里。

### 如何看交付结果

在 `batch-results.json` 中，`size` 是请求档位，成功行的 `image_width`、`image_height` 是收到的 JPEG 像素宽高。2026 年 12 月 24 至 25 日星途 2:3 春茶海报实测中，1K、4K、8K 分别交付了 832 × 1248、3328 × 4992、6656 × 9984 像素。每档仅一张，其他比例和请求以实际结果为准。商品改图请对照原图检查每一处商标和型号。

同步请求中断时，请先保存报告、核对用量。`interruption_phase` 区分尚未收到响应头（`before_headers`）和读取响应体中断（`response_body`）。`interruption_kind` 记录 DNS、TLS、超时、连接异常、读取不完整或未知原因。仅凭这些信息无法判定收费状态。不要直接重跑。

## 预览费用

从安装目录运行。需要 Python 3.9 或更新版本，Windows 可用 `py -3 -X utf8`。下面的命令不读取 Key、不联网、不创建输出目录。

```bash
python3 -B scripts/welcome.py
python3 -B scripts/run_image_edit_batch.py --async --manifest examples/campaign.tsv --out-dir /path/to/workspace/campaign --size 1024x1536 --quality low --preview
```

- 这三张延展方案以旧版海港广告预览图为参考，尚未生成。在空输出目录中计划新提交 3 张，预览实际提交 0 张。按 2026-12-24 星途同规格历史样本折扣前每张 0.201 美元估算，合计约 0.603 美元。此参考值仅用于星途异步 `gpt-image-2.6-sunburst`、1024×1536、low、PNG 的生图或改图。账户费率、折扣与服务价格可能变化，以账单为准。
- 其他规格单价未知时不显示金额。提供每张美元单价可加 `--unit-price-usd 0.15`，这时 3 张预计 0.45 美元。预览默认按星途 www 地址规划，其他兼容服务请用 `--preview-base-url` 指定公开 HTTPS API 基址。
- 两个入口均支持预览。使用与正式执行相同的选项，包含跳过、覆盖、补交或参考图复用。已明确要求执行该清单时，移除预览专用参数，加 `--expect-plan <本次 plan_id>`。清单内容、目标、请求方式或新提交范围变化时会停止。预览不锁定费率或账户。为兼容旧脚本，直接运行原命令仍可收费提交。
- 原单恢复 `--resume` 不新提交。需要核实的旧订单和未发出的行单独列出。没有新费用估算不能说明历史订单免费。

## 更新与回退

**从 v1.1.x 升级**需要先停止相关任务，备份旧版，再安装整个新版目录并自检。保留私人配置、素材和输出目录。若需退回 v1.1.x，使用这份手工备份。

**官网升级**请使用[星途安装指南](https://image.xingtudeep.cloud/install.md)。下面的旧版更新命令仅对照 GitHub Release，可能晚于官网版本。回退预览只读本地。确认目标与校验值后才换目录。升级前版本保留在同级 `.ai-image-batch-runner-backups/`。不要修改运行中的安装，也不要将工作资料放进 Skill 目录。源码仓库请使用 Git 管理。

```bash
python3 -B "/path/to/ai-image-batch-runner/scripts/update.py" check
python3 -B "/path/to/ai-image-batch-runner/scripts/update.py" rollback
```

更多操作见 [Skill 使用说明](skills/ai-image-batch-runner/SKILL.md)。开发维护时，在仓库根目录先暂存准备随包交付的新文件，运行 `python3 tools/refresh_manifest.py` 更新两份校验清单，再执行 `python3 -B -m unittest discover -s tests`。

发布时将安装 ZIP、独立作品包与 `SHA256SUMS` 分为三个附件。发布说明正文只列安装 ZIP 的 SHA-256，两个包的完整校验值放在 `SHA256SUMS`。升级器只下载安装 ZIP，正文存在不同摘要时会停止更新。

## 进度和耗时排查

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
python3 scripts/run_image_edit_batch.py --async --reuse-references --manifest edits.tsv --out-dir /path/to/workspace/generated --preview
```

- 按实际待提交项的图片内容判断。重复图片在同一进程内上传一次，各行单独提交、按各自订单计费。单次使用的图片沿用原流程。仅支持星途 `gpt-image-` 系列异步改图。
- 上传上限 8 MiB，单边最多 8192 像素，总像素不超过 1200 万。服务端会重新编码，JPEG 画质可能变化，WebP 会转为 PNG。临时引用约 30 分钟有效，仅保存在内存中。对象留存时间取决于服务端存储策略。
- 上传失败、被限流或引用即将过期时，相关项停止。脚本不自动切换提交方式。先用 `--resume` 核实原单。用户明确要求继续生成尚未提交的项目时才使用 `--submit-pending`。新的运行可能需要重新上传素材。仅复用参考图不会减少生成张数或费用。

## 安装检查与任务恢复

升级时备份原 Skill 目录，整目录更新。保留工作区、原始素材、私有配置以及输出目录下的隐藏文件夹 `.image-batch/`。请勿将这些文件夹发给客户。下列命令均从已安装的 Skill 目录运行，Windows 可将 `python3` 换成 `py -3`。

**免费自检和速度诊断**。第一条显示本机加载路径、版本、Python 和整包校验结果。第二条只分析已有报告，不联网、不读取密钥、不生图。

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

## 本机配置和兼容性

- 新入口 `scripts/create.py` 需要 Python 3.9 或以上版本。Windows 使用系统凭据管理器，macOS 使用钥匙串，Linux 桌面需要 Secret Service 和 `secret-tool`。没有可用的系统凭据库时不会将网页凭据写入普通文件。
- 旧版独立生图环境变量和私有配置继续生效。旧清单仍可使用指定的兼容服务。新入口仅连接星途。原有手动配置的访问范围、限额及有效期由原配置决定。
- 只有同时满足 8 MiB 以内、单边不超过 8192 像素、总像素不超过 1200 万等条件时，多张 Sunburst 改图才尝试共享临时参考图。超限在首次提交前选择逐张发送。限制上传次数时使用 `--max-uploads`，超出即停止。传输或订单中断时不会自动改用另一种方式重发。
- 新任务保留 `batch-results.json`。`preflight_seconds` 为本地准备，`connection_seconds` 包括首次网页授权等待。`first_submit_seconds` 和 `first_ready_seconds` 分别是从开始到首笔提交和首张保存的累计时间。恢复命令另存 `resume-results.json`。以上不包含 Codex 在调用脚本前的对话思考时间。
