# 运行手册

## 线上查询与统计

- 用户指定平台时用 `site`，多个来源取并集。切换只替换来源，追加或移除时基于上轮来源列表操作，取消来源用 `site=[]`。保留其他明确条件。仅当用户要求标题或关键词匹配平台名时才按原词检索。不要从平台推断线上、地点、费用或活动属性，也不要给「进行中」追加今天的日期。
- 「普通竞赛」「黑客松」分别用 `kind=["普通竞赛"]`、`kind=["黑客松"]`，切换来源时保留。泛指竞赛时取两类并集。单独指定 Kaggle 查竞赛时该来源已覆盖全部竞赛，无需附加属性，若有旧属性则清除。追问「换成魔搭社区」时展示该来源下满足其余条件的各类活动。按最终生效的条件和实际结果回答。

普通查询使用[在线版 Skill 的查询示例](../skill-install/public/SKILL.md#查询)。从雷达取 `GET /api/state?view=discover` 的 `today`、`labels`、`options`、`citiesByArea` 和 `topicGroups`。筛选用只读 `POST /api/events`，按 JSON 提交。示例查询湖北人工智能安全或灵巧手活动。

```json
{"filters":{"area":["湖北"]},"dates":["",""],"period":"全部","sort":"relevance","topics":["人工智能安全","灵巧手"],"expandTopics":true,"limit":30}
```

- 主题或关键词检索默认用 `sort="relevance"`，明确日期优先时用 `sort="date"`。同一开场日跨页比对优先看 `eventId` 和 `previousEventId`，旧数据回退到 URL。
- 顶层 `period` 对应活动状态，取「全部」「进行中」「已结束」。进行中包括尚未开场的活动。开场时段用 `filters.period`，例如 `["晚上"]`。活动形式用 `filters.format`，例如 `["线上"]`。混合活动含两个标签，选择两种形式表示并集。
- 城市下拉只列具体城市。省份及大范围用 `filters.area`。「中国」和「全国」用 `["中国大陆","港澳台"]`，单独指定中国大陆、港澳台或海外只传对应项。切换地区清空旧城市，同时指定省市则保留两者。只取消地区不清空城市。不要把线上当作城市或省份。
- 本周从今天到周日，下周从周一到周日，本月从今天到月底，日期闭区间。取消日期清空两端。原始条件按组维护，取消城市保留地区，明确切换到外省城市时移除冲突省份。零结果只建议放宽，不擅自改条件。
- 不把“AI 活动”转为全选技术方向。技术分类用 `filters.tech`，同组满足任一项，不重复添加关键词。主题按首次出现顺序去重，最多 12 个，服务端每个最多扩展 4 个词。精确原词用 `expandTopics=false`。普通搜索词 `keyword` 按空白分词，需全部命中。
- 展示用户主题、`total` 和已排序的 `items`，参考 `facets` 和 `alternatives` 做联动和放宽建议。分享链接在查询串里重复同组参数，用 `from`、`to` 保留日期，主题在片段里重复 `subject`，不扩展时用 `topic`，搜索框用 `q`。收藏和历史进度不写入链接。

优先打开[活动雷达](https://radar.yangzhao.tech/)。做统计时只读一次公开接口，从同一批数据计算各项数字。以下命令输出未结束场次、各渠道覆盖场数和复核进度，不触发采集。

```sh
curl -fsS --compressed https://radar.yangzhao.tech/api/state | python3 -c '
import json, sys
from collections import Counter
data = json.load(sys.stdin)
live = [item for item in data["items"] if not item["ended"]]
print(data["activeChecked"], "采集中" if data["busy"] else "空闲")
print("未结束", len(live), "场")
print(Counter(site for item in live for site in set(item["tags"]["site"])))
print(data.get("dedup", "本次响应未提供智能去重统计"))
'
```

- 默认 `items` 含近期已结束场次。未结束看 `liveCount` 或筛选 `ended=false`，报名资格另核。统计城市或日期子集时，先筛选再计数。
- 每场对其 `tags.site` 中的每个渠道各计一次。各渠道合计可能超过独立场次，差值表示多计的渠道次数。统计多来源活动数时，逐场判断不同渠道数是否大于一。
- 如有 `dedup`，`before → after` 表示同一批未结束记录在智能合并前后的数量，`removed` 是减少的记录数。此前已经按网址和共同报名入口归并。`totalBefore → totalAfter` 包含近期已结束活动。`pending` 是整个窗口待复核的记录对数，不能直接从场数中扣除。
- 用 `health` 查看各页最近成功时间、错误和缓存沿用情况。采集进行中或复核未完成时标明状态。[历史快照](https://radar.yangzhao.tech/#history)按当次采集记录展示，不能直接用历史条数减去首页场数估算去重效果。

## 离线清单与公告

在私人工作目录运行，R 指向实际技能目录。首次执行省略 --previous 和紧随其后的文件名。每轮另存新文件。

```sh
R="${CODEX_HOME:-$HOME/.codex}/skills/ai-event-radar"
# 按 verify.md 逐项核对后，参照 examples/events.json 另存 current.json
python3 "$R/scripts/events.py" current.json --previous previous.json > report.txt
python3 "$R/scripts/events.py" current.json --mode pick > pick.html
python3 "$R/scripts/events.py" current.json --mode notice --limit 1800 --ids '["demo-sh"]' > notice.txt
```

离线筛选使用已有快照。候选文件中的 coverage 记录渠道覆盖，candidates 为按网址归并的线索。未匹配到指定地区不能推断为零场，候选不能直接传给 events.py。

清单格式参见 [示例](../examples/events.json)。start、end 及可选 deadline 用 ISO 8601，如 2030-12-24T23:00+08:00。source 填主办方和核验来源。url 用完整 HTTPS 入口。status 可填 open、waitlist、full、closed、cancelled、unknown。仅 verified 为 true 且状态为 open 或 waitlist 的有效场次可选，截止时自动关闭。缺失关键字段的线索另存调查稿。

用户在本地网页勾选后复制数组，用该数组替换演示 ID。公告保留报名要求、群介绍和完整网址，亮点由助手另写。分条标记不复制。不要提交私人清单或生成文件。

## 多维组合筛选

线上接口的 `items` 不能直接传给离线筛选脚本。用 `python3 "$R/scripts/search.py" candidates.json > search.html` 生成可离线打开的筛选页面。也可传入 current.json，使用已补齐的时间和报名条件。按输入快照全量检索，日期窗口、是否仍在报名和是否可进公告沿用原核验流程。页面含输入中的活动信息，请保存在私人目录。

同组多选取并集，不同组取交集。多个关键词按空格分隔，正文需全部包含。命令行选项可重复，先过滤再生成页面，重置仅恢复该页面内的数据。加 `--format json` 输出带标签和依据的结果数组，仅用于检索。

```sh
python3 "$R/scripts/search.py" candidates.json --city 上海 --tech Agent --tech 大模型 --day 周末 --period 白天 --fee 免费 --exclude-promo --format json
python3 "$R/scripts/search.py" current.json --business 企业落地 --kind 工作坊 --access 审核制 --value 技术深度 --query "实战" > workshop.html
```

| 筛选组 | 参数 | 匹配规则 |
|---|---|---|
| 基本信息 | --city / --site / --query | 城市、来源精确匹配，关键词忽略英文大小写 |
| 技术方向 | --tech | 大模型、Agent、AI 编程、多模态、具身智能、AI Infra |
| 商业方向 | --business | AI 创业、融资、出海、企业落地、商业化 |
| 活动属性 | --kind | 技术交流、资源对接、产品发布、投资路演、黑客松、沙龙、工作坊、峰会 |
| 参与门槛 | --fee / --access | 免费、收费可同时命中。审核制、邀请制、免审核单独筛选 |
| 时间偏好 | --day / --period | 按上海开场时间，周一至五算工作日，周六日算周末，不校正调休。06:00 至 18:00 前为白天，其余为晚上 |
| 活动价值线索 | --value / --exclude-promo | 技术深度、嘉宾资历、人脉价值、商业推广。页面支持优先显示命中项。排除推广会去掉有推广信号或推广程度评为高的记录 |
| 活动价值人工评级 | --depth / --speakers / --networking / --promotion | 技术深度、嘉宾质量、人脉价值、商业推广程度分别按高、中、低筛选 |

展开「标签依据与缺失信息」查看原词。标签来自关键词匹配，可能误判，不能替代报名页核验。候选仅从开头的月日、星期和可选时刻识别时间偏好。缺失项可选「未标明」，不会默认免费或免审核。人工评级仅使用有依据的标注，不从嘉宾职称自动推断质量。

可在单条记录的 `facets` 中按参数名覆盖自动标签，未填写的组保留自动识别，空数组清除该组。每个人工评级只可选一个等级。例如：

```json
{"facets":{"tech":["Agent","大模型"],"access":["审核制"],"depth":["高"],"speakers":["中"],"networking":["高"],"promotion":["低"]}}
```

## 报名网站访问

查找、推荐和整理清单只使用雷达结果与缓存。未选定活动时不访问报名方，也不并行抓详情或另写脚本探测。仅在用户选定单场并明确要求核验或报名后，按目的调用内置工具，不自动重试。

- 同一平台串行处理，上个任务结束后至少等 60 秒。遇 HTTP 403、429、503 或风控页时，暂停该平台至少 24 小时。若 `Retry-After` 要求更久，则延长暂停。
- 用户指定暂时停用某网站时，用 `pause --url "$url"` 在本机持久暂停，不影响其他用户。只有用户再次明确要求恢复才能用 `resume --url "$url"` 解除。平台冷却仍然有效，禁止切换工具、入口或清除记录绕过限制。

## 单场报名

[公开 Skill](../skill-install/public/SKILL.md#单场报名) 列出报名规则和命令用法。仓库版可在独立 Python 环境安装 `python3 -m pip install playwright keyring`，已有 Chrome 可直接使用，也可运行 `python3 -m playwright install chromium`。仅查询无需这些依赖。

| 平台 | 助手可完成的步骤 |
| --- | --- |
| 活动行 | 核对唯一可用免费票和单张零元合计，识别票种区外的「下一步」按钮 |
| Luma | 打开报名弹窗，核验零价票及可报名状态 |
| 魔搭社区 | 识别报名入口，登录、扫码和外链由本人处理 |
| 腾讯问卷、问卷星、飞书表单及标准网页 | 识别常用字段，经授权填写兼容的空白项 |

仅处理明确免费的单场报名。每场先核对网站与资料，授权后才填表。仍缺必填项时保留窗口，方便本人补答、完成验证和审阅协议。提交前请再次核对场次与费用。待审核、候补或结果不明时不要重复报名。

活动行跳转到同源结果页或另开回执标签时，按活动编号核对原场次，读取明确状态并沿用原报名记录。结果页不作为新的表单入口。仅有成功页地址、编号缺失或冲突时，不确认报名成功。

### 资料与隐私

- 已填或已保存的资料不重复问。按「第 1/3 项」显示本场缺项进度，每次只问一项。可以一次答多项，也可跳过。跳过的必填项仍需在网页补齐。
- 报名理由和参会目的只用于本场，不保存到系统凭据库。聊天记录可能保留回答，敏感信息请在本机面板填写。不要发送密码、验证码或证件。
- 可通过 `keyring` 将常用资料保存到系统凭据库，之后复用。资料检查只在控制台显示字段名，不输出值。凭据库不可用时仅本次填写。

### 跨平台报名记录

默认按本机记录排除已报名、待审核、候补及结果待核实的场次。用 `registration="mine"` 查看所查范围内有本机提交记录的活动及 `registrationStatus`，用 `registration="all"` 包含已报名，恢复排除用 `registration="available"`。按 `total` 报个人筛选后数量，`publicTotal`（如有）、联动选项和分享链接为公开口径。记录只在本机使用，未匹配不表示从未报名。

同一场从聚合页跳到正式报名页时，register 必须同时传正式网址 `--url` 和已核实的原始活动页 `--source-url`（可重复），两者相同则省略后者。不使用列表页、私人链接或未经核实的同名活动。历史补关联用 `link --url "$url" --source-url "$source" --date "$date"`，只操作本机已有记录，不联网、不提交。旧记录无法反推未知入口，不靠标题猜测。

本机索引 `~/.local/state/ai-event-radar/aliases.json` 仅保存按开场日计算的网址摘要，沿用原始 .status 文件。报名助手源码位于 `skill-install/registration/`，仓库 CLI 直接调用模块，运行 `python3 skill-install/package.py` 时将查询和报名所用的同一套记录逻辑嵌入单文件安装包。

### 仓库版命令

- `python3 -I skill-install/signup.py inspect --selected --url "$url"` 用于单场核验。仅复用最近 15 分钟的匿名检查摘要，不代表报名时的实时状态。
- `python3 -I skill-install/signup.py register --selected --chat --url "$url" --event "$event" --date "$date"` 实时核验，在交互终端启动对话。去掉 `--chat` 可改用本机面板。日期为开场日 YYYY-MM-DD。请在活动页和确认页间切换，确认前可以取消。直接使用 register，不要先做匿名核验。
- 登录默认使用临时窗口。用户同意在本机保留该网站登录和浏览数据后，首次报名加 `--remember-login`，由本人登录。以后同源报名或核验回执优先复用该专用浏览器配置，过期由本人重新登录。不会读取日常浏览器。共享设备使用 `--private` 临时会话。用户明确要求清除时用 `forget-login --url "$url"` 删除该站专用配置，不删除报名资料和提交记录。
- 中断或排除已报活动时先用 `status --url "$url" --date "$date"` 离线查看本机场次记录，无记录不代表未报。已有记录不重复报名。仅当用户要求核对该场回执时，用 `verify --selected --url "$url" --date "$date"` 只读打开原页，不进表、不重提。没有明确结果则保留原记录，提示本人核对官方通知。
- 姓名等通用资料按授权复用。主营类目、主营跨境平台只在活动标题明确涉及跨境业务时复用和保存，场景不符仅本次填写。报名理由、参会目的和现场提问只用于本场。
- `profile` 编辑系统凭据库中的报名资料，`forget` 删除这些资料，不撤销第三方报名。仅填写识别出的空白字段。
- 提交前在 `~/.local/state/ai-event-radar/` 按域名、路径、日期的摘要记录状态，不存表单内容。同一路径同一天只尝试一次，可能拦截共用入口的其他活动。不同入口或设备无法共享记录，请先查平台。结果不明时不要重试。
