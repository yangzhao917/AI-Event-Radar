# 活动雷达 Web 服务

网页和离线 Skill 共用 `discover.py`、`search.py`。历史快照保留原始线索。首页按相同报名链接、日期、城市和场次归并活动，标题相似的候选交由原子引擎 DeepSeek 复核。每轮采集后最多复核 32 对，优先处理未结束活动，结果按活动信息缓存。模型不可用或证据不足时分开展示。展开「全部来源」可查看各平台原文，独立报名链接列在活动信息旁。周几和月日相符才推算近半年的年份，筛选开场日期时排除日期不明的活动。来源未标明的准入条件和价值评级保持未知。

## 日常使用

- 访问 https://radar.yangzhao.tech/ 。先问「上海免费的 AI 活动」，再问「换成杭州」可沿用费用条件。快捷问题会重置旧条件。活动发现的关键词、筛选和排序由服务器处理，浏览器负责展示。
- 搜索请求由原子引擎 `deepseek-v4.1-flash-1017` 将用户问题、简短对话上下文及筛选项转为条件。活动发现从服务器获取符合条件的活动，历史快照与个人收藏在当前页面筛选。云端不可用时页面提示降级为本地规则。避免在问题中输入个人信息。
- 书签图标保存当时的活动线索到本浏览器的 localStorage，清除站点数据会删除收藏。登录后异步合并本机收藏并同步到 PostgreSQL，成功后清除本机副本。首页与后台按会话恢复合并，member_sessions.last_import 用于避免重复写入。未登录可继续使用本地收藏。
- 立即刷新会启动后台任务。[渠道监控](https://radar.yangzhao.tech/#health) 支持单独刷新。按页保留最近 50 次状态统计，列出本页最近成功时间、耗时、重试次数及错误。跨渠道并发上限 4，同一渠道按页访问，普通请求超时 30 秒，暂时性网络错误最多重试两次，间隔 1、2 秒。访问受限时停止该渠道本轮后续页面。
- 首页按页合并最近成功列表，同网址只展示一次。失败页保留上次成功线索并标明时间。采集历史保留每批实际采到的链接，单独刷新只记录该渠道。首次采到某个来源作为基线，后续按来源和网址查重，恢复历史链接不计新增。变更表示列表文字变化。未出现不代表取消。
- 联谱卡片按原页起止时间换算上海时间。首页保留近 30 天已结束的活动，跨年多日场次保留到结束日。缺少时间的场次不强行判断。原始历史和浏览器收藏不会删除。
- 动态加载、拒绝访问或重定向可能导致其他来源缺失。活动文本可能含过期、重复、培训和线上场次，不能直接作为公告。
- 匿名访客可查看定时设置。管理者从 [管理后台](https://radar.yangzhao.tech/admin) 通过手机号和短信验证码登录，在「定时采集」启用并选择每 5、10、15、30、60 分钟或每天固定上海时间。新安装默认关闭。启用间隔模式后首轮立即触发，服务每 5 秒检查一次，错过多个间隔只补一次。关闭浏览器不影响执行。手动采集和定时任务互斥。Luma、魔搭社区、Kaggle 和 AI Builder Lab 的定时任务优先复用 10 分钟列表缓存，记录每个来源的增量与完整检查点。首次运行和距上次完整校验满 6 小时后执行完整扫描，以发现删除、改期和分页变化。手动刷新始终执行完整扫描。

## 本机开发和测试

使用 Python 3.12，仓库根目录执行以下命令。仅在私有本机环境运行开发服务，默认绑定 127.0.0.1。首次可加 `--seed` 指向公开候选 JSON。没有模型密钥时可测试规则降级。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-web.txt
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m scripts.webapp --data local/web
```

## Ubuntu 原生部署

1. 为服务器建独立系统用户和组 `event-radar`。把 scripts 下的 Python 文件、web 和 requirements-web.txt 放到 /opt/ai-event-radar，保持 root 所有、服务用户可读。用 Python 3.12 在该目录创建 runtime 虚拟环境并安装 requirements-web.txt。不要把开发数据库、私有清单或模型文件上传到公开站点。
2. 在 /etc/ai-event-radar.env 配置 `ATOMENGINE_API_KEY`、`RADAR_PHONE_SECRET`（随机生成）和 `RADAR_PHONE_DIGEST`（以该随机串为密钥，对授权的 11 位手机号做 HMAC-SHA256，十六进制小写）。文件归 root，权限 0600。旧密钥链接不再生效。换号时同步替换独立短信服务的收件人、清空 radar_sessions 并停用旧验证码。
3. 配置域名 DNS 与 TLS 证书。安装同目录 ai-event-radar.service 到 /etc/systemd/system/，nginx.conf 到 /etc/nginx/conf.d/ai-event-radar.conf。域名变化时同步修改 RADAR_ORIGIN、Nginx Host、server_name 和证书路径。只反向代理本机 8765，保持单 worker 多线程，避免多个调度器。使用 Certbot webroot /var/www/ai-event-radar 续期并重载 Nginx。
4. 生产库使用 PostgreSQL 16，创建与系统账号同名的非超级用户 event-radar，独立数据库 ai_event_radar 归该角色所有。撤销 PUBLIC 对该库的访问权。使用本机 Unix socket 和 peer 认证，无需调整其他数据库权限或开放网络端口。服务文件中 RADAR_DATABASE_URL 指定连接。用 pg_dump 备份该库。推荐本地通过仓库根目录的 Docker Compose 同时启动 PostgreSQL、Redis 和 Web 服务，本地拓扑与线上一致。SQLite 仅保留给离线脚本和不依赖外部服务的测试。
5. 去探索通过 Playwright 和配置在 RADAR_CHROMIUM 的受信任 Chromium headless shell 加载。浏览器目录由 root 持有，服务账号只读。Ubuntu 24.04 若限制用户命名空间，用同目录 ai-event-radar.chromium 给该二进制配置独立 AppArmor 规则。保留 Chromium 沙箱，子进程只传入运行所需环境，不传入业务密钥。未配置浏览器时记录为需补查。
6. 启动前按[Redis 与列表查询](#redis-与列表查询)配置专用缓存，并按[访问统计及短信登录](#访问统计及短信登录)安装短信服务、创建访问日志目录与文件。缺少日志目录会导致 Nginx 配置检查失败。
7. Nginx 按 IP 为首页和公开资源单独限流（每秒 40 次，突发 60 次），普通查询仍为每秒 8 次，突发 20 次。公开文件每次使用前向服务器验证版本，未修改时可返回 304。新增首页资源时同步更新 nginx.conf 的公开文件列表，避免占用查询额度。按 IP 对模型请求限速每分钟 12 次，允许短时突发。RADAR_CHAT_LIMIT 默认全站每天 400 次，包含失败尝试。RADAR_REFRESH_SECONDS 默认 120 秒，管理入口可略过冷却。可按使用量调整。模型费用取决于实际用量。

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now ai-event-radar
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl status ai-event-radar
curl -fsS https://radar.yangzhao.tech/api/status
```

应用更新后执行 `sudo systemctl restart ai-event-radar`，检查 /api/status 及采集历史。不要在采集进行中重启。


## 迁移已有服务

服务停写后用 SQLite 在线备份接口生成只读源副本，保留原库和旧代码以便回滚。目标库必须为空，以服务账号在代码目录运行以下命令。只导入本应用的公开历史。

```sh
RADAR_DATABASE_URL='dbname=ai_event_radar host=/var/run/postgresql' runtime/bin/python -m scripts.migrate_radar /var/lib/ai-event-radar/pre-postgres.sqlite3
```

迁移按批次顺序逐一比对原始链接和文字，重算增量，恢复最新成功页、定时设置和每日用量。历史记录缺少页面标识时优先按来源城市页归属。历史耗时缺失显示为横线。切换后核对历史批数、定时开关和下一次执行时间。若迁移失败，保持旧服务配置和旧库，切勿用空数据替换历史。
## 云端采集范围

所有来源按上海时区保留近 30 天内结束、进行中和未来活动，时间不明保留待查。首页中国优先，港澳台可合并或单选。全站订阅和活动索引按网址去重。AIEventNow 日历按其 6 小时周期同步，首页索引按每轮任务读取。联谱全站分页分批更新，去探索按发布时间翻页，AI Builder Lab 和 WaytoAGI 从公开活动数据提取。魔搭社区按小时读取公开列表全部分页，按活动 ID 去重。页码、总数或去重数量异常时保留上一次成功结果。未提供活动结束时间时，报名截止日仅用于判断是否还在收录窗口内，不当作开场日或结束时间。Kaggle 每小时分页同步公开竞赛和开放参与的社区赛，已结束列表按提交截止时间倒序读取到近 30 天窗口边界。只读取匿名公开列表，按竞赛网址去重，分页失败沿用上次完整快照。大批量 PostgreSQL 历史记录按压缩内容复用 snapshot_chunks，备份须包含该表。


生产服务设置 `RADAR_PUBLIC_FEEDS_ONLY=1`，停用活动行搜索页与 Luma Discover。无需登录平台或在个人电脑运行任务。服务器需要 curl 和 requirements-web.txt 中的 Pillow、zxing-cpp。每轮最多补查 8 个 AIEventNow 详情页的原文及 Event.offers.url，另查最多 10 个联谱近期或未来场次的公开报名区。联谱二维码限指定图片域名及路径，在独立进程解码，仅保留活动行数字活动 ID 对应的公开链接。去掉查询参数，不自动访问二维码指向的目标。成功后缓存 24 小时。优先核对未采集的近期技术交流、黑客松和路演，降低推广内容排序。首页合并活动行入口相同且城市日期一致的日历记录，保留各来源原文。采集历史按独立网址计数。

Luma 使用 scripts/registrations.py 中配置的 4 个公开主办方日历。每 12 小时更新，按公开地点和部分城市坐标识别地区，未识别城市的场次也保留，可能遗漏未公布地址的活动。渠道监控包含历史场次，缓存复用保留订阅时间。报名链接和日历都无法代表平台全量活动。订阅缓存位于 RADAR_DATA/subscriptions，采集快照与历史仍在 PostgreSQL。

[活动行直达页](https://radar.yangzhao.tech/?site=活动行)支持再叠加城市、日期和技术方向。渠道监控中的渠道名称可打开相应列表。各采集页的条数可能包含同一入口。判断实际覆盖量时，以首页筛选后按场次去重的结果为准。刷新失败时，活动卡片会注明沿用的报名链接采集时间。

## 活动标识与失效链接

服务启动时自动创建 `radar_event_ids`（开场日与来源别名摘要）和 `radar_link_checks`（公开页状态）。无需重写旧快照。每次正常采集后最多抽查 5 个白名单活动页，每个域名最多 1 个。先用 HEAD，首次 404 或 410 后至少间隔一小时再用 GET 复核。再次返回 404 或 410 才从当前清单隐藏，后续 2xx 恢复。网络异常、拒绝访问或限流会暂停该域的检查。普通查询不触发外部探测。不能据此判断有票或已通过审核。

## Agent Skill 安装页

首页入口指向 [安装页](https://radar.yangzhao.tech/skill/)。公开版和 ZIP 只需单个 `SKILL.md`，不依赖仓库脚本。仓库自身的 Skill 不允许自动改写 Git 工作区。

1. 修改 `skill-install/public/SKILL.md` 的说明和 `metadata.version`（三段数字，必须递增），同步仓库版 `SKILL.md` 和安装页版本。更新程序和本机报名助手分别维护在 `skill-install/update.py`、`skill-install/signup.py`，打包时自动嵌入，不要手工修改生成段。
2. 保留已签名的 `skill-install/public/version.json`，打包器会继承旧版本摘要用于保护用户改动。运行 `python3 skill-install/package.py`，再运行 `python3 -m unittest discover -s tests -p 'test_public_skill.py'`。使用装有 Playwright 和 Chrome 的环境运行 `python3 -m unittest discover -s tests -p 'browser_signup_*.py'` 和 `python3 tests/browser_skill_signup.py`，仅向拦截的测试表单提交虚构资料。打包器仅在发布新版本时使用发布机 `~/.config/ai-event-radar/skill-release.pem` 的私钥，保持权限 0600，私钥不入库、不上传。不能用新密钥直接替换已有信任根。
3. 将 `skill-install/public/` 中的 index.html、install.js、install.css、SKILL.md 和 ai-event-radar.zip 发布到 `/var/www/ai-event-radar/skill/`，最后原子替换 version.json。勿部署签名程序或密钥。不需重启采集服务。
4. 用 `python3 -I -S skill-install/update.py skill-install/public/SKILL.md --read-only` 确认线上返回 current 和预期版本。检查下载 ZIP 内文件与公开文件一致。


## Redis 与列表查询

生产环境使用专用 Redis 实例，PostgreSQL 保存采集数据、历史和复核结果。Ubuntu 上安装 redis-server，将 `deploy/redis-radar.conf` 放到 `/etc/systemd/system/redis-server.service.d/radar.conf`，重新加载 systemd 并重启该专用实例。配置关闭 TCP 和持久化，使用 `/run/redis/radar.sock`，内存上限 48 MB。不要将此配置套用到其他业务共享的 Redis。应用服务通过 SupplementaryGroups=redis 访问套接字。未使用 Redis 的环境应去掉该组和 RADAR_REDIS_SOCKET 配置。

活动发现、历史、渠道监控及收藏各自通过 `/api/state?view=...` 获取当前视图。默认 `/api/state` 继续返回全部公开活动供 Agent 使用。更新记录、渠道监控、历史分页和按批次查看快照均要求管理员会话。公开视图只保留最新批次摘要。活动发现首屏显示 16 条，后续查询通过 `POST /api/events` 传入条件和数量。Redis 按视图缓存快照，服务端在读取管理视图前检查权限。查询正文、管理密钥和个人收藏不写入缓存。响应保持 no-store。缓存跟随单 worker 的采集和复核完成、定时设置变更及分钟切换更新。缓存键写入 75 秒后过期，Redis 不可用时从数据库计算。用响应头 X-Radar-Cache 检查 HIT、MISS 或 BYPASS。


## 访问统计及短信登录

- PostgreSQL 环境额外配置独立随机密钥 `RADAR_MEMBER_SECRET` 用于前台验证码、会话标识和发送限流。保持 `RADAR_PHONE_SECRET` 稳定，它是账号标识的密钥，轮换前需迁移账号。更换管理员只更新授权摘要和独立短信服务中的收件人，重启应用同步角色。普通用户和管理员共用 radar_accounts，角色由服务端授权配置决定。旧版独立后台会话失效，管理员须通过首页登录一次。
- 前后台共享 30 天登录会话。前台验证码由应用生成，使用独立短信进程下发，5 分钟有效，最多尝试 5 次。发送间隔 60 秒，滚动 24 小时内每号 6 条、每 IP 30 条、全站前台 300 条。接口仅保存带密钥摘要及会话手机号尾号，不记录明文验证码。同步时按原文和报名链接合并，账号收藏不进入公共缓存。同步失败可在“我的账号”中重试。
- 服务端执行数据库建表，更新 `deploy/sms.cjs` 和 Nginx 配置后再重启应用。未配置 PostgreSQL 或前台密钥时仅提供本机收藏。

- 管理员登录后可直接访问 /admin。服务端按账号角色和授权摘要校验管理权限。首次成功登录记录注册时间和手机尾号，预配置但未登录的管理员不计入注册。今日新增按北京时间统计。
- 独立短信进程使用与 Botlas 相同的阿里云号码认证配置。Node 24 环境下将 sms.cjs 装到 /opt/radar-sms，安装 @alicloud/dypnsapi20170525@2.0.0 及 @alicloud/openapi-core@1.0.8。将 radar-sms.socket、radar-sms@.service 安装到 /etc/systemd/system，启用 socket。/etc/radar-sms.env 归 root、0600，仅配置 ALIYUN_ACCESS_KEY_ID、ALIYUN_ACCESS_KEY_SECRET、ALIYUN_PNVS_SIGN_NAME、ALIYUN_PNVS_TEMPLATE_CODE 和唯一 RADAR_ADMIN_PHONE。应用没有读取该文件的权限。两个站点共用通道，避免同一手机号同时索取多个验证码。
- 将 radar-logrotate 安装到 /etc/logrotate.d/ai-event-radar，创建 /var/log/ai-event-radar（root:event-radar，0750）及 access.log（www-data:event-radar，0640）。Nginx 只写时间、白名单路径、状态和耗时。单 worker 每 5 秒将日志增量导入现有 PostgreSQL，日志与文件偏移同事务。当前和上一份文件保留在本机。旧的共用访问日志沿原策略轮转。2026-12-28 16:35:40 至 2026-12-29 02:27:46 的雷达访问已由 scripts/import_access.py 一次性回填，radar_imports 防止重复导入。此期间其他虚拟主机独立记录，旧格式没有域名，不可套用到更早的混合日志。旧访客按公网 IP 和完整浏览器标识临时分组，只保存随机编号，排除已知自动化程序，要求每次首页成功请求在 90 秒内匹配一次独立的活动数据成功请求。跨新旧时段的 UV 显示两段中较大值至两段之和，实际人数可能受网络变化和设备共享影响。旧记录无耗时，仅有实测耗时的请求参与延迟统计。
- 按北京时间生成每日汇总，长期保存在 radar_daily。访问明细保留 30 个自然日，匿名行为与模型用量保留 90 个自然日。UV 按 90 天轮换的浏览器随机标识散列去重。仅首页加载计 PV。关闭追踪、拦截脚本和清除站点数据会影响统计。地域用服务器离线库估算。搜索仅存词表命中标签和筛选条件。报名点击不代表报名成功。
- 费用依据 https://api.atomclub.cn/api/pricing 的 deepseek-v4.1-flash-1017 公开价快照，按调用开始时的北京时间 08–22 点双倍、其他时间每百万 Token 输入 1 元、输出 4 元、命中缓存 0.02 元。调整单价需同步修改 scripts/analytics.py 中 charge 及测试。无用量的调用不估价。

## 行为统计维护

- 发布 Web 应用时同步整个 `scripts/` Python 包（含 controllers、services、repositories 子包），在开发机执行 `npm ci && npm run build` 后同步 `web/` 构建产物。服务端无需 Node.js。
- 同步部署 `web/telemetry.js`、活动首页、后台、`skill-install/public/`、`scripts/behavior.py`、`scripts/analytics.py`、`scripts/webapp.py` 和 Nginx 配置。启动时为 radar_actions 追加可空字段和索引，保留原有记录。应用及授信管理接口保持单 worker 部署。若已有旧版备份，回退时保留新增字段，通过显式列名写入旧事件。
- 匿名浏览器标识在活动页与安装页共用，服务端只存散列。批次按访客、页面和序号去重，曝光按访客、页面和活动去重。活动名来自 known_urls，来源只存分类。访问来源可用 utm_source=wechat、github、baidu 等标记。没有可识别来源时归入直接或未知。
- 卡片一半可见满 1 秒或收到主动操作即计曝光。按同页同场统计点击率。停留时长仅统计前台活跃时间，连续 60 秒无操作后暂停。滚动深度取页面最大滚动比例。列表页每 15 秒及切换至后台时回传进度。离开时的上报可能受浏览器限制。
- 主转化按所选时间内访问后点击报名的独立访客计算。按首次报名点击回看搜索、同场查看和同场收藏，三项可重叠。完整路径另按访问、搜索、查看、收藏、报名点击顺序计算，后三步须为同一活动。常见路径合并连续相同动作，超过 30 分钟无操作开始新会话。
- 留存按回访日选择人群，首访为保留期内首次可关联的活动首页访问，旧 Nginx 估算数据不参与。按上海时区排除未结束的观察日。早期无匿名标识的行为不回填。Skill 统计区分页面行为与 Nginx 成功响应，无法确认第三方实际安装结果。
- 在隔离 PostgreSQL 测试库中设置 RADAR_TEST_PG 后运行 `python -m unittest discover -s tests`，行为测试使用独立 schema 并回滚。未设置时跳过两项数据库用例。

### 首页加载与缓存

执行 `npm run build` 后，先发布静态资源，再发布 `web/index.html`、`web/admin.html`。构建脚本按文件内容生成版本参数。Nginx 只对带版本号的公开脚本、样式和图标设置 30 天缓存。入口 HTML 和无版本资源每次重新验证，接口保持原来的缓存策略。

首页预加载公开的首批活动。启用 Redis 后，调度器在每分钟最后 8 秒内按下一分钟的时间预计算快照，切换后再读取。采集或设置变动仍会使旧版本失效。
