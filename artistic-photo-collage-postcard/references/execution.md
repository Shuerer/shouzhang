# 本地合成与参数

在 skill 根目录调用 Python/Pillow；源路径相对方案 JSON 目录解析，
可用用户指定绝对路径，包内引用保持相对路径。脚本不执行输入代码、不联网、不改源文件。

## 方案与计数

对话中先说明背景、保留景物、中心环绕式或交错式及选择理由、选图编号、
保护区、裁切形状、中心、路径、遮挡、准确文字及像素尺寸。
背景理由应先说明与本轮情绪目标的适配，再包含风景或其他候选的优先级、实际裁区的层次和排版空间；
默认温馨自然，不以更高清、几何结构明显或易排字为由牺牲氛围。
人物主图说明其可辨特征和表现力，不只说明文件尺寸。
中心环绕式标明一张前景主图与其余附图；交错式说明照片组与阅读顺序、
组间背景和可选文字空间，以及哪些安全边角重叠、谁在上层，无需强制标注唯一主图。
布局类型与理由属于方案说明，脚本不是自动构图器，
不向渲染 JSON 添加未支持的 layout、role 等说明字段。
顶层支持 canvas/background/photos/marks/text/elements。
默认总选图 5—10 张，有背景为一张背景加 4—9 张前景，文件及解码内容均不重复。
计数按原始素材，原图和增强副本仍视为同一张照片，不分别用于背景和前景。
背景不重复贴到前景。旧纸底方案支持 5—10 张前景；新默认不能用纸底绕过背景选择。
不足五图先补充或商议特殊任务，渲染器不凑图、不放宽计数。

以下只演示单项字段结构，**不是完整可执行方案**，需补齐实际选图与安全位置，
不能照搬坐标：

```json
{
  "canvas": {"width": 1000, "height": 1400, "seed": 7},
  "background": {
    "source": "photos/scene.jpg",
    "subject": "天空与右侧树枝",
    "crop": [0, 0, 1, 1],
    "protected": [[0.82, 0.04, 0.98, 0.3]],
    "brightness": 0.88,
    "overlay": 0.04
  },
  "photos": [{
    "id": "01", "source": "photos/01.jpg",
    "subject": "面部与手部动作",
    "protected": [[0.3, 0.2, 0.7, 0.8]], "coverable": [],
    "crop": [0.1, 0, 0.9, 1], "width": 280,
    "center": [240, 380], "angle": -3, "border": "torn",
    "shape": {"kind": "rectangle"}
  }],
  "marks": [], "text": [], "elements": []
}
```

## 画布与背景

canvas.width/height 为整数，竖版宽小于高，最大边 8192、总像素 <=2000 万，
超限报告；尺寸逐次确认。seed 整数控制可重现笔触。
有 background 只需宽高和 seed；paper/texture/finish 可省略，
照片背景不应用纸纹、旧化或暗角。

background 六字段全部必填：

- source：用户 JPEG/PNG；subject：景物说明。
- crop：源图归一化裁切矩形 `[左,上,右,下]`，裁后比例匹配画布，
  允许像素取整误差，无隐式二次裁切；裁后像素不得小于输出。
- protected：至少一个源图矩形，保护需露出的辨识景物，
  裁切、前景、文字、纸质元素不能挡住，不要框整个背景。
- brightness：0.65..1；overlay：黑蒙版不透明度 0..0.2；
  有效乘数 `brightness*(1-overlay)` >=0.6。只作用背景副本，
  无模糊参数，数值限制不是暗原片可辨性的保证，仍需视觉检查。

背景层次、安静区和语义可用性由 Agent 判断，脚本不自动识别天空或道路。
检查实际 crop 后的区域，拒绝平淡或失去层次的边角；不能把数值校验通过当作视觉合格。

### 低清素材增强与合成衔接

分辨率不足是画质处理问题，不是自动淘汰合适背景的理由。Agent 先报告原图尺寸、
实际裁区像素、目标尺寸及所需放大倍率，说明可用增强方法和局限，取得用户同意后处理。
本包不内置清晰度增强命令或超分模型，不声称已有自动修复能力。
可用本地非生成式工具时，仅对新副本做明确说明的插值放大、适度去噪或锐化；
不承诺找回未记录的真实细节，不用补脸、补字、扩图或生成式重绘弥补不足。
工具不可用或效果仍不合格时，说明限制，再商议缩小输出或补充高清原图，
不自动换背景、不静默改变画布尺寸，也不绕过 `LOW_RESOLUTION`。

原图保持不变；在任务说明中记录原图与副本路径、哈希、尺寸、处理工具和参数。
副本保留应用 EXIF 后的完整画幅、方向与主体位置，转换为单帧 JPEG/PNG；
不在增强阶段偷偷裁图，以便归一化 crop/protected 坐标仍与同一画幅对应。
展示原图与增强版在相同目标尺寸下的对照，以及实际裁区细节，检查人物特征、
景物、重要文字、涂抹、锐化白边和伪纹理，由用户确认是否采用。

采用后将副本的实际路径写入 `background.source` 或对应的 `photos[].source`，
不向方案添加未支持的 enhancement 等字段。裁后副本像素仍须满足背景或前景的现有尺寸检查，
通过只证明像素尺寸够用，不证明真实细节增加或画质合格。
使用新任务目录重新预览并确认；已有任务按“历史兼容与确认”的源集和版本规则处理，
不覆盖旧方案、候选或 session，不复用旧批准。最终成品预览仍须单独确认。

## 照片、形状与保护

每项必填 id/source/subject/protected/coverable/crop/width/center/angle/border。
id 为 1..24 位字母、数字、连字符，唯一，photos 数组从底到顶。
JPEG/PNG 单帧，先应用 EXIF 方向、ICC 转 sRGB，再定义框。
protected/coverable/crop 均相对应用方向后源图，矩形在 0..1 内且面积 >0。
每图至少一个保护框和非空主体说明。保护框不能裁掉、遮挡，
也不能在形状透明/半透明处。只允许遮 coverable 非关键区或附加纸边，
保护优先，不能为绕过检查漏框人物重要部分。

width 是照片本体宽度，不能大于源裁切宽，按比例定高。
center:[x,y] 为旋转后整体中心，angle 为 -12..12 度、正值逆时针。
照片及边框均在画布内。照片背景方案中，照片短边在手机预览至少 48px，
只是防碎片下限，需视觉检查实际内容。

可选 shape，省略为完整矩形，不补写到旧方案：

| 参数 | 能力 |
|---|---|
| `{"kind":"rectangle"}` | 矩形主体 |
| `{"kind":"circle"}` | 圆，须方裁切 |
| `{"kind":"ellipse"}` | 随裁后比例的椭圆 |
| `{"kind":"polygon","points":[[0.05,0.1],[0.9,0],[1,0.9],[0.1,1]]}` | 归一化多边形，3..256 点，需安全自然 |
| `{"kind":"cutout","mask":"masks/01.png"}` | 本地非生成式或用户提供的主体蒙版 |
| `{"kind":"heart"}` / `{"kind":"star"}` | 仅主题适合时，仍保护主体 |

cutout 要求单帧灰度或带 alpha 的 PNG，尺寸等于应用 EXIF 后源图。
白/不透明保留、黑/透明去除；与照片同坐标裁切变换。
保护区须完全不透明，空蒙版拒绝，蒙版纳入版本指纹。
不自动分割、下载或生成蒙版，无法安全裁切就换形状或布局。

border 为 none/thin/instant/torn/handdrawn/dashed：
无框、细白边、拍立得底边、可选撕边、笔线实边、虚线边。
instant/torn 只用于矩形，其他形状可 none/thin/handdrawn/dashed。
当前默认每张前景照片加框，torn/dashed/handdrawn 数量大致均衡且位置分散，
例如五张前景可为 2/2/1，不强制某种样式固定落位。torn_options 仅 torn 可用：
width_ratio 为 0.015..0.08，depth_ratio 为 0.2..0.8，
省略为 0.045/0.58。撕边仅作用附加纸层，保留历史行为。
照片阴影统一右下，避开照片像素及文字，不整体调暗前景。

矩形 handdrawn/dashed 支持 `frame_options`，不切照片本体：

```json
{"border":"dashed","frame_options":{"stroke_width":7,"dash_length":24,"gap_length":15}}
```

stroke_width 为整数 2..24，dash_length 为 8..100，gap_length 为 6..80；
handdrawn 仅支持 stroke_width，轮廓有轻微自然起伏。
新方案按输出尺寸选手机可辨线宽，1000px 宽画布可从 6—8px 试起。
线条只在照片外侧，附加留边随线宽增大。目前只支持矩形。
不传 frame_options 保留历史像素行为，none 仍为旧方案/用户明确无框需求保留。
自然撕边仍走既有 torn/torn_options，不受本次线框实现影响。

## 文字与装饰

无文字用 text:[]，默认不加整张作品的标题；本风格已获自动配文授权，
Agent 可按可见动作生成注释，也可为较空背景写通用正能量小段落，
允许可爱的明显比喻，不编造日期和事件，随候选一并展示。有文案时每项：

```json
{"value":"随候选确认的短句\n第二行","font":"C:/Windows/Fonts/FZSTK.TTF","size":40,
 "position":[80,90],"color":"#fffbed","spacing":10,"align":"left",
 "embolden":2,"stroke_width":1,"stroke_color":"#424c31"}
```

value 非空，最多 500 字符，支持换行 `\n`，不接受回车。
font 为已有本地字体，不下载；size 正整数，
照片背景方案在 390px 宽预览中名义字号至少 10px，这是渲染器的兼容性硬下限，
不是当前方正舒体的设计推荐值。
当前默认以 1000px 宽画布为基准：普通配文 `size:40`、重点短句 `size:44`、
紧凑注释 `size:36` 至 `size:38`，默认最低不低于 36px；
多行间距 `spacing:10` 至 `spacing:12`。其他画布宽度按比例换算字号和行距并取整。
字号放大后重新安排文字位置、换行与留白，不能挤压照片或盖住保护区。
默认 font 指向用户选定的方正舒体（FZShuTi），本机为
`C:/Windows/Fonts/FZSTK.TTF`，JSON 可直接使用此绝对路径。
其他环境查找相同字体；不可用或缺字时报告并提供替代样张供选择，
不静默改用其他字体。此默认由 Agent 写入方案，渲染器仍要求显式 font 参数。
新方案默认显式写入 `embolden:2`、`stroke_width:1` 与深色 `stroke_color`，
普通配文优先从 40px 加粗 2px 开始；按局部背景选择描边色，上例色值只是起点。
检查手写笔画、行距与背景对比，避免过重加粗或描边。
position 为左上起点，spacing 为整数 0..100（默认 4），
align 为 left/center/right（默认 left）。
可选 stroke_width（整数 0..4，默认 0）及 stroke_color（#RRGGBB），
给文字加细描边提升局部可读性；省略描边色时与文字同色。
描边也纳入文字边界与遮挡检查，显式 stroke_color 需正描边宽度。
可选 embolden 为整数 0..3（合成器省略时仍为 0，当前新方案由 Agent 显式设置为 2），轻微加粗笔画；
加粗后再向外加 stroke_width 描边，整体外缘纳入边界检查。
检查所有行整体边界、照片/元素/注释重叠和背景景物保护。
不自动换行或缩字；不证明字体覆盖、手写感和局部对比，
Agent 须逐字检查、手机检读；内容须由用户提供或按已授权的自动配文范围生成，
包括与可见内容相符的注释及通用正能量文案，不编造日期、关系或经历。

marks 在背景之上、照片之下，无投影：

```json
{"points":[[80,200],[110,210],[150,190]],"color":"#fffbed","width":2,"kind":"line"}
```

点均在画布内，width 为 1..20；kind 支持 line（默认）、
pencil（颗粒）、block（至少三点浅填色）和 ink（至少三点不透明笔迹填色）。
曲线用平滑有序点，箭头、虚线、星芒可用多条点线实现，无自动符号库。
可少量点缀较空背景，兼顾连接与视觉平衡，不要求每处留白都有装饰。

elements 为最多 16 个纸质多边形，不是外部贴纸导入：

```json
{"id":"paper-1","points":[[70,300],[120,290],[130,350],[80,355]],
 "color":"#dbe5cf","layer":"over",
 "shadow":{"offset":[4,6],"blur":4,"opacity":18}}
```

points 为 3..256 画布内点，非零面积；layer 为 under/over，同层按数组顺序。
shadow.offset 两分量数值 0..40，blur 为整数 0..30，opacity 为整数百分比 0..100。
统一右下光向，over 本体不能遮保护/未许可照片区，
投影避开这些区域及文字；笔迹不加投影。实际结果仍需检查。

## 历史兼容与确认

无 background 的旧方案须保留 canvas.paper/texture/seed；
paper 为 #RRGGBB，texture 为整数 0..4，finish 为 plain/journal/kraft，
省略保持旧 plain。它们是重现能力，不是新默认。
不改旧 session、预览或方案，不补入 shape/background/spacing 等字段。
旧文字若受阴影避让修复影响，需重新预览，不能跳过指纹校验。

```powershell
python -B scripts/collage.py preview --plan <方案.json> --work <新目录>
python -B scripts/collage.py render --work <目录> --approval-token <本轮令牌>
```

work 必须不存在，写 plan、candidate、编号 preview、390px phone-preview 和 session。
先展示背景、编号、保护区、形状、文字及实际预览，再取得用户确认。
令牌仅绑定版本；render 检查方案、候选、源图、背景、字体和蒙版，
变化即拒绝，成品复制确切候选字节。

首轮后两轮自动修正，新目录加 `--previous-work <上一轮>`，
不得换照片或背景；用户换图后另起确认任务。
只有明确新设计要求才可 `--user-change-request <原话摘要>` 记录并重置预算，
不得用自动修错规避限制，每轮变化均重新确认。

用户接受成品后 `cleanup --work <目录> --accepted`，
只删登记白名单中哈希未变的中间文件，不递归删除；
源图、背景、蒙版、字体、未知或用户改动文件均保留。
保留状态中移除源绝对路径，失败保留排错资料。

所有命令 stdout 一行 JSON，成功退出 0，失败非 0。
常见错误：INPUT_COUNT、DUPLICATE_PHOTO、LOW_RESOLUTION、BACKGROUND_RATIO、
BACKGROUND_TOO_DARK、CROP_PROTECTED、SHAPE_PROTECTED、SHAPE_RATIO、INVALID_MASK、
OVERLAP_BACKGROUND、OVERLAP_PROTECTED、OVERLAP_UNCONFIRMED、PHOTO_TOO_SMALL、
TEXT_TOO_SMALL、TEXT_OVERLAP、OUT_OF_BOUNDS、STALE_APPROVAL、REVISION_LIMIT、
SOURCE_SET_CHANGED、OUTPUT_EXISTS。失败不输出标作合格的成品。
