# AI活动雷达

[打开 AI 活动雷达](https://radar.yangzhao.tech/) · [服务器部署与维护](deploy/README.md)

网页支持匿名访问、对话搜索、组合筛选、浏览器收藏、一键刷新、[渠道监控](https://radar.yangzhao.tech/#health)和[历史回看](https://radar.yangzhao.tech/#history)。定时任务由专属管理入口配置。采集结果为公开线索，核实后再用于群公告。

## 本地 Skill

福秀的 AI 活动雷达

从「这周去哪儿」到一条能直接贴进微信群的活动公告。覆盖各地，优先展示中国活动（含香港、澳门、台湾），保留近 30 天已结束、正在进行和未来已公布的活动。

**查新 → 核对报名页 → 对比上次清单 → 自己勾选 → 生成群公告**

## 安装

打开 [安装 Agent Skill](https://radar.yangzhao.tech/skill/)，复制安装指令发给支持 Skill 的 Agent。线上版只读平台公开数据，无需平台密钥。已安装 Node.js 的 Codex 用户也可以直接执行以下命令，执行前请确认没有需要保留的同名技能。

```sh
npx -y skills@1.10.1 add https://radar.yangzhao.tech/skill/SKILL.md -g -a codex -y
```

在新对话中输入以下请求。若未识别技能，重启 Codex。下文的离线脚本和勾选页需要完整仓库、Python 3.10+ 和系统时区数据。

> 用 $ai-event-radar 查沪杭最近两周的 AI 线下活动，再看看两个月内有哪些大活动。对照我给的上期清单，新增放前面，满员或改期的单列，给我一个可以打钩的页面。

> 用 $ai-event-radar 只整理我勾选的场次。保留时间、地点、报名要求和完整链接，加上我给的群介绍和 Bonjour。控制在 1800 字内，再写一条适合 @所有人 的亮点摘要。

## 离线体验

在仓库根目录运行。示例活动和网址均为虚构，指定演示时间可复现跨年筛选。打开 pick.html，勾选后复制页底数组，替换最后一行的示例数组。

```sh
python3 scripts/events.py examples/events.json --now 2030-12-21
python3 scripts/events.py examples/events.json --now 2030-12-21 --mode pick > pick.html
python3 scripts/events.py examples/events.json --now 2030-12-21 --mode notice --ids '["demo-sh","demo-hz"]'
```

## 多维筛选

在私人工作目录将采集结果或已整理的清单传给 `scripts/search.py`。页面支持城市、来源、关键词，以及技术方向、商业方向、活动属性、参与门槛、时间偏好和活动价值。可组合多选、排除推广和查看标签依据。详见[筛选手册](references/usage.md#多维组合筛选)。

```sh
python3 scripts/search.py examples/events.json > search.html
python3 scripts/search.py examples/events.json --fee 免费 --access 审核制 --period 晚上 --format json
```

## 真实数据怎么用

- 按 [SKILL.md](SKILL.md) 查七个渠道。运行 `python3 scripts/discover.py > candidates.json` 提取 AIEventNow、联谱、WaytoAGI、AI Builder Lab、活动行、Luma 和去探索的公开列表线索。去探索由服务器端沙箱浏览器加载，本地未配置浏览器时需补查，Luma 推荐受地区影响。由联网助手补查未覆盖的列表，遇权限限制停止该渠道。候选链接须逐一核实，详见 [核验清单](references/verify.md)、[运行手册](references/usage.md) 和 [早报模板](references/daily.md)。安装不会自动创建定时任务，不会打开微信或发消息。
- 参考 [示例清单](examples/events.json)。每个场次用稳定的 id，start 和 end 使用上海时间或带时区的 ISO 时间。terms 写票价、截止、审核、限额、入场要求等，source 记录证据。verified 仅在核实原页后设为 true，major 标记远期大会，selected 用于默认勾选。intro 可放群介绍和小程序路径。
- 把私人清单放在仓库外。用 `python3 scripts/events.py current.json --previous previous.json` 比对新增、时间、城市、场地、报名条件和链接。跨平台同场由助手先归并，冲突 id 会报错。勾选页只展示已核实且可申请或可候补的场次，需设置 status 为 open 或 waitlist。
- 公告按 UTF-16 单元预留换行长度，默认 1800，可用 --limit 调整。超过预算按完整场次拆分，分隔线不需复制。页面仅在本地运行，关闭后不保留勾选。
- 回归测试用 `python3 -m unittest discover -s tests`。
