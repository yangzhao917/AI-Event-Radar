# AI 活动雷达

[Made by Yang Zhao](https://bonjour.bio/yangzhao)

[打开活动雷达](https://radar.yangzhao.tech/) · [安装 Agent Skill](https://radar.yangzhao.tech/skill/) · [管理后台](https://radar.yangzhao.tech/admin) · [部署与维护](deploy/README.md)

AI 活动雷达把多个平台的公开活动整理到一张列表里。你可以用自然语言找活动，按城市、日期和报名条件缩小范围，再从同一张活动卡片查看各平台原文和报名入口。

**前台无需登录。** 网站优先展示中国活动，覆盖大陆及香港、澳门、台湾，也收录线上和海外活动。默认保留近 30 天已结束的活动、正在进行的活动和未来已公布的活动。时间按北京时间显示。

![发现活动首页，包含 AI 对话搜索、城市筛选、全站活动数量和活动列表](docs/screenshots/discovery.jpg)

*截图使用当前版本界面和 2026 年 12 月 29 日的线上数据。活动数量和报名状态会随采集更新。*

## 找一场适合你的活动

1. 打开[发现活动](https://radar.yangzhao.tech/)，输入「本周进行中的线上活动」。
2. 追问「改成线下活动」，保留本周和进行中的条件。再问「只看湖北」，可以查全省的活动。
3. 在「城市」下拉框搜索并多选城市。点击「取消地区限制」可以移除湖北范围，保留已选城市。想看其他日期，可追问「取消日期限制」。
4. 点击「复制链接」分享当前查询。链接保存筛选条件，活动数量会随采集更新。书签保存在[当前浏览器的收藏](https://radar.yangzhao.tech/#saved)，清除站点数据会移除收藏。

也可以按来源搜索。「Kaggle 进行中的竞赛」会展示普通竞赛和黑客松。追问「换成魔搭社区」会保留进行中状态，展示魔搭社区进行中的各类活动。若只想看一类，可以明确说「只看黑客松」或「只看普通竞赛」，再切换来源时会保留这项限制。

例如，打开[湖北活动](https://radar.yangzhao.tech/?area=湖北)，城市下拉框只列出当前有匹配活动的城市。下图中可选武汉和鄂州。

![湖北活动的城市多选下拉框，包含城市搜索、武汉、襄阳、鄂州和列表上方的取消地区限制按钮](docs/screenshots/city-filter.jpg)

### 筛选条件怎么组合

同组多选时满足任一项即可，跨组需要同时满足。例如，选中武汉、襄阳和免费，就能看到这两个城市中有免费票的活动。城市和来源按其他条件下匹配的活动数量排序，统计覆盖所有结果。

| 筛选项 | 使用说明 |
|---|---|
| 活动状态 | 默认展示全部。[进行中](https://radar.yangzhao.tech/?status=进行中)包含尚未开场和已经开场但未结束的活动。「已结束」展示近 30 天内结束的活动 |
| 活动形式 | 线上、线下通过活动形式筛选。混合活动在两种形式下都能查到 |
| 地区与城市 | 城市下拉框只列具体城市。省份、中国大陆、港澳台和海外通过 AI 搜索指定。「全国」覆盖中国大陆和港澳台 |
| 费用与报名要求 | 同时提供免费票和收费票的活动可从两种费用条件查到，卡片合并显示「有免费和收费票」。报名是否需要审核或邀请可单独筛选 |
| 开场日期 | 默认不限日期，按开场时间从新到旧排列。「本周」从今天到周日，「下周」从下周一到周日，「本月」从今天到月末。也可自选起止日期，再按工作日、周末或开场时段筛选 |
| 活动内容与来源 | 可组合活动类型、技术方向、商业方向和来源。勾选「隐藏疑似商业推广的活动」可排除带有推广信号的活动 |

「其他」表示信息未明确或无法归类，不能据此判断活动免费或免审核。只有「其他」可选且尚未选中的标签组会自动隐藏。按日期筛选时，开场日期不明的活动不计入结果。

网页提供「日期优先」「近期交流优先」「最新收录」三种排序。旧链接中的其他排序会切换到「日期优先」。通过旧链接或 AI 搜索选中的活动特点和评级仍会生效，可在活动列表上方单独取消。

**未结束的活动也可能已经截止报名或满员。** 展开「全部来源」核对不同平台的介绍，点击报名入口查看主办方最新安排。

下图中的上海工作坊由 AIEventNow 和联谱同时收录。展开「全部来源」可以分别查看两篇原文，点击「活动行报名」可进入同一个报名页。

![上海工作坊合并后的活动卡片，保留两条来源原文和活动行报名入口](docs/screenshots/sources.jpg)

## 数据来源与更新

腾讯云上的采集任务每 5 分钟运行一次。不同来源有各自的更新周期，手动刷新时也可能复用缓存。个人电脑关机不影响采集。

| 来源 | 线上采集方式 |
| --- | --- |
| [AIEventNow](https://aieventnow.com/) | 活动索引、公开日历和详情页中的报名链接 |
| [魔搭社区 ModelScope](https://modelscope.cn/events) | 每小时同步公开竞赛和开发者活动，保留活动详情、报名截止时间和可用的报名链接 |
| [Kaggle](https://www.kaggle.com/competitions) | 每小时同步公开竞赛、入门练习赛和社区赛，含黑客松 |
| [联谱](https://lianpu.com/) | 分批更新公开列表，补查报名区的链接和二维码 |
| [WaytoAGI](https://events.waytoagi.com/) | 公开活动数据 |
| [AI Builder Lab](https://ai.builderlab.cn/) | 公开活动数据 |
| [去探索](https://qutansuo.cn/discover) | 在服务器的浏览器沙箱中加载并翻页 |
| [活动行](https://radar.yangzhao.tech/?site=活动行) | 从公开来源提取活动行报名入口，已停用受限的搜索页 |
| [Luma](https://radar.yangzhao.tech/?site=Luma) | 订阅指定主办方的公开日历，已停用 Discover 入口 |

[查看 Kaggle 竞赛](https://radar.yangzhao.tech/?site=Kaggle)。按线上活动收录，点击标题进入官方竞赛页。日期筛选按开赛时间计算，提交截止与报名截止分开显示。长期开放的练习赛可在「不限日期」下查找。

[查看魔搭社区活动](https://radar.yangzhao.tech/?site=魔搭社区)。报名截止与开场时间分开显示。没有明确日程时，开场日期显示「待核实」，不会用报名截止日代替。仅提供小程序或站内报名的活动，请从活动标题进入魔搭原文。

活动行和 Luma 的覆盖范围取决于公开链接和订阅日历，可能遗漏平台上的其他活动。具体更新策略见[云端采集范围](deploy/README.md#云端采集范围)。

### 为什么首页和渠道数量不同？

- **发现活动**按场次展示。系统先匹配相同报名链接，再结合日期、城市、标题、时间、地点和主办方识别重复活动。相似记录由 DeepSeek 复核，证据不足时分开展示。合并后保留各来源及不同报名入口。
- **[活动来源](https://radar.yangzhao.tech/#health)** 展示各列表的采集情况。同一场活动可出现在多个渠道，渠道数量直接相加会重复计算。某页刷新失败时，首页会标明沿用的上次成功记录。
- **[更新记录](https://radar.yangzhao.tech/#history)** 保留每轮采集快照，方便回看新增和变更。单独刷新某个渠道时，该次快照只包含这个渠道的数据。

<details>
<summary>查看活动来源截图 · 各渠道的采集状态、成功率和最近更新时间</summary>

![活动来源中的公开列表、成功率和最近采集时间](docs/screenshots/channels.jpg)

</details>

<details>
<summary>查看更新记录截图 · 展开一轮定时采集，核对各来源的匹配数量</summary>

![更新记录中展开的定时任务，显示各来源的匹配数量和查看该批活动的入口](docs/screenshots/history.jpg)

</details>

## 管理后台与访问统计

从页面底部进入[管理后台](https://radar.yangzhao.tech/admin)。使用授权手机号获取短信验证码，收到后直接填写并点击「登录后台」。验证码 5 分钟内有效，60 秒后可重发，登录会话有效期为 12 小时。

活动雷达与 Botlas 共用短信通道，**手机号授权、管理权限和登录会话各自独立**。旧的密钥链接已停用。登录后可查看统计、修改自动更新频率或关闭定时任务。

后台支持今日、昨日、近 7 天和近 30 天四个时段。

| 统计项 | 如何解读 |
| --- | --- |
| 浏览量与独立访客 | PV 统计首页加载次数，UV 按所选时段内的匿名浏览器标识去重。切换统计方式前的访客由旧日志估算，跨越切换时间时显示区间 |
| 活动与搜索 | 查看活动曝光、点击率、收藏与取消、搜索方式、无结果搜索标签和热门城市 |
| 报名转化 | 访问后点击报名入口即计入转化，无需先搜索、查看原文或收藏。展开明细可以比较直接报名与完整路径。点击不代表第三方报名成功 |
| 来源与参与度 | 比较微信、搜索引擎、GitHub 等来源，查看活跃停留时间、滚动深度和常见访问路径 |
| 访客留存 | 按回访日期统计次日、第 7 天和第 30 天的回访比例，仅计算已经结束的自然日 |
| Skill | 统计安装页访问、指令复制、打开 Codex 和下载点击。文件请求包含自动工具，不能据此确认安装完成 |
| 地域与设备 | 地域由服务器离线估算，浏览器的防跟踪设置可能影响统计 |
| AI 用量 | 分列对话搜索和去重复核调用次数，按返回的 Token 用量估算费用，实际费用以账单为准 |
| 服务运行 | 查看请求量、错误率、限流次数、响应耗时和近期异常。自动轮询会增加请求量，不计入首页浏览量 |

活动首页与 Skill 安装页共用一个 90 天轮换的匿名浏览器标识，不关联管理账号。清除站点数据或更换设备会产生新的标识。开启浏览器的“请勿跟踪”或全局隐私控制可关闭行为上报。旧日志无法还原个人行为路径。

访问明细保留 30 天，匿名行为和模型用量保留 90 天，每日汇总长期保留。搜索统计仅保存匹配到的词表标签和筛选项。AI 搜索会将问题及简短上下文发送给模型服务，请避免输入个人敏感信息。

## 在 AI 助手中查询

通过[安装页](https://radar.yangzhao.tech/skill/)复制安装指令，或下载 ZIP。在线版 [Agent Skill](skill-install/public/SKILL.md) 使用网页的只读筛选接口查询活动，支持多主题、连续追问及分享链接。统计时读取[公开快照](https://radar.yangzhao.tech/api/state)，无需配置模型密钥或在本地采集。

Skill 1.0.4 支持 9 个活动来源及常用别名。试试「Kaggle 进行中的竞赛」→「换成 ModelScope」→「只看黑客松」。第二轮会查魔搭社区所有进行中的活动，第三轮再限定黑客松。明确指定的普通竞赛或黑客松条件会随来源切换保留。

使用 Codex 且已安装 Node.js 时，也可以运行以下命令。执行前请确认没有需要保留的同名技能。

```sh
npx -y skills@1.10.1 add https://radar.yangzhao.tech/skill/SKILL.md -g -a codex -y
```

安装后新建对话。若未识别技能，重启 Codex 后再试。

从 1.0.1 开始，独立安装的 Skill 每次使用先检查[签名版本清单](https://radar.yangzhao.tech/skill/version.json)。无版本号的旧版需先手动更新一次。宿主需允许联网、运行 Python 3 与 OpenSSL 并写入技能目录。检查器只替换已知官方版本的单个文件，保留本地修改，不提权。只读时可使用已验签的本次会话版本，检查失败时继续使用本地规则。仓库版只检查线上查询规则，代码仍通过 Git 更新。

> 用 $ai-event-radar 查未来两周香港、澳门和台北的 AI 技术活动。按日期排序，列出费用、报名要求和所有报名入口。

## 前端组件与构建

活动页、管理后台和 Skill 安装页使用 [daisyUI](https://daisyui.com/)、Tailwind CSS 和 [Lucide](https://lucide.dev/)。样式和图标随项目发布，运行时无需访问外部 CDN。

修改页面、组件类名或 `ui/` 中的主题与图标配置后，在仓库根目录执行 `npm ci` 和 `npm run build`。将生成的 `web/style.css`、`web/admin.css`、`web/radar.svg` 和 `skill-install/public/install.css` 随对应页面一起更新。直接使用已构建的文件运行网站无需安装 Node.js。

## 本地运行 Web 应用

使用 Python 3.12，在仓库根目录运行以下命令。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-web.txt
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m scripts.webapp --data local/web
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。首次启动时本地库为空，可点击「立即刷新」。新安装默认关闭自动更新。本地开发使用 SQLite，未配置模型密钥时对话搜索回退到规则匹配。短信登录和统计后台需要 PostgreSQL 及相应的服务器配置。

生产环境使用 Nginx、Gunicorn、systemd、PostgreSQL 和 Redis，直接部署在 Ubuntu 上，无需 Docker。原子引擎提供 `deepseek-v4.1-flash-1017`，用于对话搜索和疑似重复活动复核。详见[部署与维护手册](deploy/README.md)。

## 离线筛选与群公告

完整仓库中的 [本地 Skill](SKILL.md) 和 Python 脚本支持核对报名页、对比上期清单、勾选场次和生成群公告。以下命令使用[虚构的示例活动](examples/events.json)，指定演示日期可复现跨年筛选。

```sh
python3 scripts/search.py examples/events.json > search.html
python3 scripts/search.py examples/events.json --fee 免费 --access 审核制 --period 晚上 --format json
python3 scripts/events.py examples/events.json --now 2030-12-21
python3 scripts/events.py examples/events.json --now 2030-12-21 --mode pick > pick.html
python3 scripts/events.py examples/events.json --now 2030-12-21 --mode notice --ids '["demo-sh","demo-hz"]'
```

打开 `search.html` 体验组合筛选。打开 `pick.html` 勾选场次，复制页底的 ID 数组替换最后一行的示例数组。关闭页面后勾选不会保留。

把私人清单放在仓库外，用 `python3 scripts/events.py current.json --previous previous.json` 比对新增和变更。每个场次使用稳定的 ID，核实原页后再设置 `verified`。勾选页仅展示已核实且状态为 `open` 或 `waitlist` 的活动。公告默认按 1,800 个 UTF-16 单元分段，可通过 `--limit` 调整。脚本只生成草稿，不自动发送消息。

[运行与筛选手册](references/usage.md) · [核验清单](references/verify.md) · [早报模板](references/daily.md)
