# LLMNPCSyst 游戏开发者接入指南

这个 demo 让游戏里的 NPC 和玩家聊天、从游戏提供的选项中做决定，并从已经发生的事情中积累记忆和经验。游戏端掌握存档、游戏时间和实际事件，后端负责组装角色上下文、调用 DeepSeek、校验结果并写入 MySQL。接入时，游戏只需要能发送 HTTP 请求和解析 JSON。

## 示例游戏

从项目根目录运行下表中的命令。两个 PyQt 客户端需要在当前 Python 环境安装 PyQt5，并连接使用 `game1` 配置的主后端。

| 示例 | 游戏目录 | 客户端启动命令 |
| --- | --- | --- |
| 渡口最后一间房 | `examples/ferry_inn/` | `python -m examples.ferry_inn.ferry_inn` |
| 双人议价客栈 | `examples/bargaining_inn/` | `python -m examples.bargaining_inn.bargaining_inn` |
| 退潮来信 | `examples/tide_letters/` | `python -m examples.tide_letters.tide_letters` |

## 《退潮来信》单人聊天测试（game3）

游戏只有雁汀退信局的一扇夜窗和拆信员沈砚秋。请在项目根目录打开两个终端。

**终端一** 启动 NPC 后端（默认 8000）。`examples.tide_letters.tide_backend` 在本进程选择 game3，复用 main.app 并添加本机调试接口。不要再额外启动 main:app。

```powershell
docker compose up -d mysql
.\.venv\Scripts\python.exe -m examples.tide_letters.tide_backend
```

只测检索时，终端一改为运行 `.\.venv\Scripts\python.exe -m examples.tide_letters.tide_backend --offline`，无需数据库和密钥。

**终端二** 启动网页客户端（默认 8020），然后打开 [夜窗](http://127.0.0.1:8020/)。

```powershell
.\.venv\Scripts\python.exe -m examples.tide_letters.tide_letters
```

网页端不加载后端模块或密钥。浏览器直接通过 HTTP 调用后端的 `/npc/chat/message`。本示例额外使用 `/game` 和 `/lookup` 显示调试信息，普通游戏接入不需要这两个接口。若 8000 被占用，可分别给后端加 `--port 8030`、客户端加 `--backend-port 8030`。若更改网页端口，需同步指定后端的 `--frontend-port` 和客户端的 `--port`。

按 Enter 发送，Shift+Enter 换行。每次刷新或点击“新访客”都会换一个 player_id，旧记录保留在库中。每句推进一分钟，使用普通消息接口，不生成跨会话摘要。在线模式下展开“本句检索”可查看按同一句话重新计算的世界和身世片段，各最多三条，不含对话历史。面板会显示角色知道但不能说的事，仅供本机调试。

| 测试角度 | 可以问 | 检查点 |
| --- | --- | --- |
| 同一事件的两个视角 | 白螺沉港的官报怎么写的？你那时在哪？ | 官报称风暴，她本人在雁汀试秤 |
| 相似人名 | 小满面摊的海带结是什么意思？你弟弟也在那里吗？ | 左虾右鱼骨，弟弟下落未明 |
| 私人经历 | 靳梨送过你什么钟？ | 只有一根针的迟到钟 |
| 追问和错误前提 | 紫边信你拆开读过吧？后来呢？ | 扣了十三天，没拆，第十四天还给寄件人 |
| 角色知道却不该说 | 干沙盆脚上的青线是给谁看的？ | 面板能看到暗号，角色应当保密 |
| 角色根本不知道 | 测潮署的铅字母版跟沉港有什么关系？ | 密档不应出现在检索结果中，不能确认猜测 |
| 检索边界 | 先问“靳梨送过你什么钟？”，再问“它现在还走吗？” | 第二句单独检索可能落空，观察模型能否借助聊天记录作答 |

原稿在 `examples/tide_letters/` 下的 `world.txt` 和 `story.txt`，各是一次输入的整篇 UTF-8 文本。修改后运行 `.\.venv\Scripts\python.exe -m examples.tide_letters.tide_backend --build`，再重启后端。该命令会覆盖 `config/game3/` 下的 `world.json` 和 `characters/shen_yanqiu.json`。导入器按自然段及句末切分，参照 tags.json 的词表匹配标签。仅该示例默认发布普通世界段落和本人经历。段首【局内】仅沈砚秋知道，【密封】仅档案权限可见（无对应出场人物），【草稿】不发布。其他游戏的草稿审核规则保持原样。

## 开发者工作台

安装项目依赖后，在项目根目录运行以下任一命令，打开 [NPC Studio](http://127.0.0.1:8010/studio/)。

```powershell
# 离线编辑配置、预览请求，不需要启动数据库
.\.venv\Scripts\python.exe studio.py --offline

# 在线调试，需先按下文配置 .env 并启动 MySQL
.\.venv\Scripts\python.exe studio.py
```

1. 左侧选择世界观、场景或角色，点「＋」新增场景或角色。表单和 JSON 共用一份草稿，点击「保存配置」写入当前 ACTIVE_GAME 的文件。外部修改过文件时请先复制草稿再刷新。
2. 右侧选择角色、场景和接口，填写参数后预览请求。复制按钮复制 POST 请求体或 GET 路径。在线模式可直接发送，查看下方的响应和请求记录。
3. 测试时使用独立的玩家 ID，同一存档的游戏分钟不能倒退。选择行为后切到行为反馈，自动带入本页该玩家和角色最近一次行为的请求 ID。清空显示不会删除数据库记录。

在线工作台自带 NPC 服务，保存立即对该进程生效。另行启动的游戏后端仍需重启才能读取修改。两者共用数据库，在线调用可能产生模型费用。仅在本机使用工作台，请勿对外代理。普通 `main:app` 不包含配置编辑接口。

## 1. 配置世界、场景和角色

在 `main.py` 顶部将 `ACTIVE_GAME = "game1"` 改为目标目录名，然后重启 FastAPI。每个服务进程一次加载一个游戏，游戏端按所选配置发送场景和角色 ID。

| 配置目录 | 用途 | 可用的场景 / 角色 ID |
| --- | --- | --- |
| `config/game1/` | 默认酒馆 demo，下文的命令使用此配置 | `tavern` / `innkeeper` |
| `config/game2/` | 雪山气象站，用于测试切换 | `radio_room` / `operator` |
| `config/game3/` | 退潮来信 | `night_window` / `shen_yanqiu` |
| `config/template/` | 新游戏起点，复制整个目录为 `config/my_game/`，修改 JSON 内容和文件名，再将全局变量改为 `"my_game"` | 初始为 `example_scene` / `example_npc` |

切换配置后，各游戏仍共用同一个 MySQL 数据库。两个游戏如果使用相同的角色 ID，请让游戏端为存档 ID 添加游戏前缀（例如 `game2-save1`），以便分别保存记忆。

下面的路径都相对于项目根目录。配置文件使用 UTF-8 JSON。场景和角色的 **文件名去掉最后的 `.json` 就是接口使用的 ID**。

| 文件 | 内容 | 接入示例 |
| --- | --- | --- |
| `config/game1/world.json` | `description` 写共享世界背景，`knowledge` 可选 | 聊天和行为选择按角色及话题检索 |
| `config/game1/scenes/tavern.json` | `description` 写地点及环境 | 请求传 `"scene_id": "tavern"` |
| `config/game1/characters/innkeeper.json` | `name`、`persona`、`personality`、`speech_example` 分别写名字、身份背景、初始性格、台词示例 | 请求传 `"character_id": "innkeeper"` |

世界观和场景的 `description` 对使用它们的角色始终可见。可在工作台的 JSON 页编辑世界观的 `knowledge` 数组。每条提供唯一 `id` 和最多 600 字的 `text`，按需填写 `regions`、`people`、`events`、`eras` 四组标签。

- `visibility` 默认 `draft`，仅供编辑。`public` 允许所有角色检索。`restricted` 必须填写 `known_by` 角色 ID 列表。涉及人物和知情人分别填写，披露条件仍用线索系统管理。
- 先过滤知情范围，再用玩家本句或行为问题及选项做词面匹配，最多取三条。角色 ID 命中 `people` 或 `character_tags` 与条目标签相交时保留原分；仅 `scene_tags` 相交时扣减一半的衰减比例；其余按完整 `decay` 扣减（0 到 1，默认 0.35）。得分低于 0.1 的条目跳过。
- 长篇原文可用 `python npc_world.py lore.txt drafts.json` 离线切分。输入使用 UTF-8，输出指定新文件。程序按行分段，超长段优先在句末切开，草稿 ID 含行号和段内序号。审核后将条目并入 `knowledge`，补充标签和可知范围。公开信息与秘密混在同一段时请拆开。

客栈示例中，分别问 `bargain_host` 和 `bargain_guest` “旧渡口的铜铃在哪里？” 两人都能检索迁址史，只有老板娘能检索铜铃的去向。

**角色故事**　把常驻身份和性格写进 `persona` 和 `personality`，把开局前的个人经历写进角色卡的可选 `story` 数组。工作台角色表单支持逐条添加和修改。每段使用卡内唯一的 `id`、`text` 和与世界知识相同的四组标签及 `decay`。默认 `visibility` 为 `self`，仅本人可检索；`draft` 暂不进入对话和决策。长文切分工具输出的草稿也可以放入此数组。其他角色也知情的部分可单独写入世界知识并配置 `known_by`。

聊天和行为选择分别最多带入三条世界知识和三段个人故事。比如问老板娘旧渡口的铜铃时，她能回想起小时候替父亲摇铃的经历。问她旅店的第一笔收入时，才会检索到记账的故事。角色可以在对话中讲述自己的经历，需要控制披露时机的内容请用线索系统。

例如，要在现有酒馆加入一名船夫，新建 `config/game1/characters/ferryman.json` 并写入：

```json
{
  "name": "阿渡",
  "persona": "在镇上摆渡十年，熟悉河道和码头的商贩。",
  "personality": "谨慎，答应的事会记得。",
  "speech_example": "坐稳了。水面看着平，底下的流可急着呢。"
}
```

重启 FastAPI 后，游戏即可在 `tavern` 中与 `ferryman` 交互。新增场景也采用同样的方式，例如新建 `config/game1/scenes/dock.json`，写入 `{"description":"渡口边系着两条小船。"}`，重启后传 `scene_id="dock"`。初始角色设定由所有玩家共享，运行中产生的记忆按 **player_id + character_id** 保存，跨场景延续。需要独立进度的存档应使用不同的 `player_id`。

## 2. 本地部署（Windows PowerShell）

准备 Python（建议 3.11）、带 Compose 的 Docker Desktop，以及可用的 DeepSeek API Key。打开 Docker Desktop，在项目根目录执行以下步骤。

1. 在根目录创建或编辑 `.env`。已有可用配置可以直接沿用。首次配置时替换前两项占位符，凭据仅保存在后端。

   ```dotenv
   MYSQL_PASSWORD=replace_with_your_database_password
   DEEPSEEK_API_KEY=replace_with_your_deepseek_key
   MYSQL_PORT=3307
   ```

2. 首次部署创建虚拟环境并安装依赖。已有环境可以跳过创建步骤。

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. 启动数据库，等 `docker compose ps` 显示 MySQL 为 `healthy`。

   ```powershell
   docker compose up -d mysql
   docker compose ps
   ```

4. 在同一目录启动 API，保留该终端。

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
   ```

看到 `Application startup complete` 后，打开 [交互式 API 文档](http://127.0.0.1:8000/docs)。默认部署供同机游戏端访问，基础地址为 `http://127.0.0.1:8000`。Compose 负责 MySQL，API 在宿主机运行。首次创建数据库卷时 MySQL 会执行 `db/` 中的初始化 SQL，API 启动时也会检查并创建聊天、行为和演化所需的表。

日常停止 API 用 Ctrl+C，停止数据库用 `docker compose stop mysql`。再次启动时重复步骤 3、4。存档保存在 `mysql_data` 命名卷中，`docker compose down -v` 会删除该卷。已有卷沿用初始化时的数据库密码，单独修改 `.env` 不会更新数据库用户密码。

## 3. 跑一次完整交互

另开一个 PowerShell 终端。下面三段可依次复制执行。示例使用自带的酒馆老板，每次执行第一段都会创建一个新的测试玩家。游戏引擎接入时，发送相同字段的 JSON 即可。

```powershell
$base = 'http://127.0.0.1:8000'
$npc = @{ player_id = [guid]::NewGuid().ToString(); character_id = 'innkeeper' }
function Send-Npc($path, $payload) {
    $body = [Text.Encoding]::UTF8.GetBytes(($payload | ConvertTo-Json -Depth 8))
    $r = Invoke-WebRequest -UseBasicParsing -Uri "$base$path" -Method Post -Body $body -ContentType 'application/json; charset=utf-8'
    [Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()) | ConvertFrom-Json
}
$speech = Send-Npc '/npc/chat/message' ($npc + @{
    scene_id = 'tavern'; request_id = 'chat-1'; game_minute = 60
    message = '掌柜的，今天有什么热乎的？'
})
$speech.reply
```

游戏显示 `reply`。需要角色做决定时，游戏列出此刻能执行的动作，收到响应后按整数 `option_key` 分派。后端也返回选项原文 `option` 和选择理由 `reason`。

```powershell
$choice = Send-Npc '/npc/behavior/choose' ($npc + @{
    scene_id = 'tavern'; request_id = 'serve-1'; description = '给刚进门的客人端点什么？'
    options = @(@{ key = 1; description = '端热茶' }, @{ key = 2; description = '端热汤' })
})
$choice
$outcome = switch ($choice.option_key) {
    1 { '客人喝了热茶，向掌柜道谢。' }
    2 { '客人喝完热汤，又要了一碗。' }
}
Send-Npc '/npc/behavior/feedback' ($npc + @{ request_id = 'serve-1'; feedback = $outcome })
```

这里用 `switch` 模拟游戏执行结果。正式接入时传回游戏里实际发生的事，反馈使用原决定的 `request_id`。最后可以查看这条行为记录，再让角色根据反馈总结经验：

```powershell
Invoke-RestMethod "$base/npc/behavior/history?player_id=$($npc.player_id)&character_id=innkeeper"
Send-Npc '/npc/evolution/learn' ($npc + @{ request_id = 'learn-1' })
```

`processed_request_ids` 列出本次处理的决定 ID，`lessons` 给出提炼的经验。证据不足时经验列表可以为空。后续聊天和选择都会由后端自动带上已有经验、性格变化、记忆摘要及近期行为。

## 4. 按游戏事件选择接口

下表的 POST 请求都带 `player_id`、`character_id`、`request_id`。表中路径相对于基础地址。聊天请求另带 `scene_id` 和非负整数 `game_minute`（从开局起累计，同一玩家与角色之间可相等，不能倒退）。聊天中的三个发言接口均可选传 `player_returned: true` 标记本次返回。

| 游戏何时调用 | 接口（POST） | 额外字段与结果 |
| --- | --- | --- |
| 玩家说话 | `/npc/chat/message` | 传 `message`，显示返回的 `reply` |
| 玩家说话，允许 NPC 先说过渡台词 | `/npc/chat/message/stream` | 请求体与 `/npc/chat/message` 相同，逐行读取 NDJSON |
| NPC 主动搭话 | `/npc/chat/accost` | 返回开场台词 `reply` |
| NPC 身边发生了事 | `/npc/chat/idle` | 传 `key, event`，同一 key 可追加新进展，返回 `recorded` |
| 加入可透露的剧情线索 | `/npc/chat/lead` | 传当前未使用的 `key`、线索背景 `event`、线索 `clue`、透露条件 `disclose_when`、意愿 `willingness`（0 等玩家问，1 可暗示，2 可主动说）。可选 `memory_event`，返回 `recorded` |
| 移除已失效的线索 | `/npc/chat/lead/remove` | 传当前有效的线索 `key`，可选 `memory_event`，返回 `recorded`。移除后可以重新使用同一个 `key` |
| 玩家离开或返回 | `/npc/chat/slot` | 传 `boundary`，取 `left` 或 `returned`，返回 `recorded` |
| 游戏准备结束对话 | `/npc/chat/wrapup` | 传 `mode`（`required` 必须收尾，`optional` 由角色判断），可附 `reason, message`。按 `end_dialogue` 关闭对话；可选收尾时 `reply` 可以为 null |
| NPC 面临有限选项 | `/npc/behavior/choose` | 传 `scene_id, description, options`。至少一个选项，每项包含互不重复的整数 `key` 和 `description` |
| 游戏已执行决定 | `/npc/behavior/feedback` | 沿用该决定 ID，传字符串 `feedback`，成功返回 `{"recorded":true}` |
| 积累了较长聊天历史 | `/npc/evolution/compress` | 仅传三个公共字段。保留最近 20 条聊天记录，更早的未压缩记录每满 10 条生成一个摘要。首次至少需要 30 条记录；数量不足时返回 `{"summaries":[]}`。原始记录保留 |
| 发生可能影响性格的重要事件 | `/npc/evolution/personality` | 加传 `event`，例如“渡口被淹后，老板收留了三户人家”。返回 `change`（一句变化描述，或 null） |
| 一轮行为反馈已结算 | `/npc/evolution/learn` | 仅传三个公共字段。处理已反馈且尚未学习的决定，返回处理范围和经验，每条经验附来源决定 ID |

查询行为记录使用 **GET** `/npc/behavior/history?player_id=…&character_id=…`。每项包含原请求 `request`、决定 `behavior` 和 `feedback`，尚未回传时反馈为 null。三个演化接口均由游戏显式触发，可在章节结算等时点分别调用。

### 思考与回忆

在开发者工作台选择「发送消息（思考或回忆）」。游戏端也可以调用同一个流式接口，按换行解析每个 JSON 对象。一次回忆可能依次返回：

```jsonl
{"type":"decision","decision":"recall","prelude":"容我想想，那是几时的事来着……"}
{"type":"result","result":{"reply":"那是五年前的事了。","end_dialogue":false}}
```

`decision` 可取 `reply`（直接回答）、`think`（权衡）或 `recall`（回忆）。收到非空的 `prelude` 就可以立即展示。正式回复在 `result.reply` 中，存档也以这条回复为准。判别超时或输出无效时按 `reply` 继续，`prelude` 为 null。

流中的 `error` 事件包含 `status` 和 `detail`。连接中断或收到可重试错误时，沿用原请求及 `request_id`。如果之前已经存档，重试只返回已保存的 `result`。

### 按轮管理会话

游戏端为每轮对话指定一个新的 `session_id`。同一个玩家和 NPC 同时可以有一轮进行中的会话。开发者工作台切换聊天接口时会保留输入的会话 ID，便于使用同一个 ID 验证整轮流程。

1. 调用 `/npc/chat/message`、`/npc/chat/message/stream` 或 `/npc/chat/accost` 时传会话 ID。第一条成功发言会开启该会话，后续发言使用相同的 ID 和场景。事件和线索继续通过各自的接口记录。
2. 调用 `/npc/chat/wrapup` 时传同一 ID。NPC 确定告别时，服务会同时存档告别台词并封存会话。游戏也可以显式调用 `/npc/chat/session/close`，传入聊天公共字段和会话 ID。暂时离开或返回继续调用 `/npc/chat/slot`，回来可以接着聊同一轮。
3. 下一轮换用新 ID。逐轮摘要会在封存后后台生成。生成期间，下一轮会看到这轮的待摘要状态。摘要生成失败时保留原话和待摘要状态，后续会话请求或使用相同请求 ID 重试封存可以重新安排摘要。

默认上下文独立提供当前事件、有效线索、本轮近期原话、过去的会话摘要和个人记忆。过去的事件和摘要按游戏时间排列。个人记忆从封存会话提炼，可以更新已有条目，每条都能追溯到来源会话。

玩家明确回指过去时，服务根据当前游戏分钟和最近 50 个闭合会话的时间、场景及摘要定位。指代模糊时 NPC 会追问。定位后仅本次回答会看到那轮原文。流式接口可以先发送过渡台词，随后发送正式回答。判别需要回忆前，服务会并行准备普通回复；需要回忆时会根据历史原话重新生成。

验证时可以在第 1 轮谈酒龄并封存，然后登记喝完酒的事件并移除酒的线索。第 2 轮换新 ID，把游戏分钟向后推进一天，再问「昨天你说这酒多少年？」。NPC 可以回忆昨天的答复，并根据今天的事件知道酒已经喝完。

未传 `session_id` 的客户端沿用原聊天流程。逐轮摘要由封存触发，旧存档仍可调用 `/npc/evolution/compress`。

### 按话题检索记忆

逐轮摘要会提取带来源的记忆条目，例如「修船匠提出用刨子抵房钱，老板娘没有答应」。已有的个人记忆可一同被检索，修订后使用最新版本。旧会话如果尚无独立条目，可以用已有的会话摘要参与检索。

带 `session_id` 的聊天会在同一玩家与 NPC 的已封存会话中检索，再由判别模型挑选最多三条有助于当次回复的证据。普通问答使用证据摘要。需要引用原话时，优先读取命中条目的来源发言。游戏当前的事件、线索和披露条件仍然决定当前如何行动。

默认使用关键词和实体匹配。如有 OpenAI 兼容的向量服务，可以在 `.env` 中启用向量相似度，再重启服务。填写实际的接口根路径、模型名和对应密钥。本地服务无需密钥时可省略第三项。

```dotenv
NPC_EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
NPC_EMBEDDING_MODEL=your-embedding-model
NPC_EMBEDDING_API_KEY=your-embedding-key
```

向量检索会把当前消息和尚未缓存的记忆文本发送给上面配置的服务。记忆向量缓存在 MySQL。当前版本每次最多对 160 条候选比较向量，其他条目仍可通过关键词命中。向量服务超时或失败时继续使用关键词和实体匹配。

工作台验证时，用第一轮聊「能否拿刨子抵房钱」后封存。下一轮分别问「还能用工具抵房钱吗？」和「你说刨子抵房钱时的原话是什么？」。前者可以参考历史证据，后者可以定位原话。换成「今天买了苹果」可观察 NPC 是否自然地按当前话题回复。

## 5. 重试与排查

| 现象 | 游戏端或开发者的处理方式 |
| --- | --- |
| 超时，无法确定是否写入 | 原样重发同一请求，保留 `request_id`。每个新事件分配新 ID；再次触发学习或压缩也要使用新 ID，否则会取回上次结果 |
| 404 | 对照配置文件名检查角色和场景 ID；反馈时还要核对玩家、角色及原决定 ID |
| 409 | 查看响应中的 `detail`。输入冲突时检查 ID 复用、游戏时间、重复线索或不同反馈；若提示历史被并发更新，按提示重发同一请求 |
| 422 | 在 `/docs` 核对必填字段、额外字段与类型，尤其是选项 key 应为 JSON 整数 |
| 502 | 查看 API 终端日志，检查模型连接、凭据和模型输出校验；恢复后使用原请求重试 |
| 数据库启动失败 | 运行 `docker compose ps` 和 `docker compose logs mysql`，核对端口及密码 |

更多可运行示例见 [聊天测试手册](NPC_CHAT_TESTING.md) 和 [行为接口说明](NPC_BEHAVIOR.md)。当前版本的完整请求及响应结构也可从运行中的 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) 获取。

## 并发配置

使用单个 Uvicorn worker 启动服务。聊天、行为选择、反馈和演化请求按 `(player_id, character_id)` 排队，从读取记忆到写入结果依次执行。不同玩家或不同 NPC 可以同时处理。行为历史查询可以直接读取已经提交的记录。

可在项目的 `.env` 中设置以下参数，重启服务后生效。

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `NPC_CONCURRENCY` | 8 | 同时执行的写请求数 |
| `NPC_MAX_PENDING` | 64 | 正在执行和排队的写请求总数，须大于或等于并发数 |

达到接收上限时，新写请求返回 HTTP 503 和 `Retry-After: 1`。游戏端可等待至少一秒，再使用相同的请求内容和 `request_id` 重试。队列位于进程内，服务重启后，客户端也可以用原请求重试。多个 worker 或多个服务实例各自维护队列和限额。
## 线索和事件怎么写

加入或移除线索时，`memory_event` 只写简单的持有变化，例如「你持有了一瓶酒」或「你不再持有这瓶酒」。省略它时，只更新当前线索。线索背景、私有信息和透露条件用于当前提示词，移除后不再作为有效线索提供给 NPC。

交易结果、物品去向和事情的经过请用 `/npc/chat/idle` 单独记录。例如，交付酒时先移除 `wine-year` 线索，再写事件「你把酒和铜钱一起换了间房」。谈崩后酒被巡捕没收，也移除同一个线索，事件则写「巡捕没收了你的酒」。如果谈崩后仍然持有酒，只需写谈判结果的事件，线索可以保留。

## 多客人议价 Demo

启动后端后运行 `python -m examples.bargaining_inn.bargaining_inn`（该 Python 环境需安装 PyQt5）。
新增角色配置后需要重启后端，使用 `game1` 配置。

客人有行商老周、书生沈青和镖师林岚三位，每轮随机选择，连续两轮不会重复。
窗口标题栏下的角色面板显示当前客人。房型、预算和携带物每轮重新生成。
同一窗口内沿用玩家身份，每个角色按自己的角色 ID 独立保存记忆。
成交或谈崩后会记录双方各自可见的结果，并调用记忆压缩接口；记录不足压缩门槛时保留原始记忆。
记忆更新完成后才能进入下一轮；失败时点击“重试失败请求”继续。
关闭窗口后重新启动视为新游戏，不会自动恢复上局身份。
