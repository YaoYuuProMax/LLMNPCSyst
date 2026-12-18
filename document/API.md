# HTTP API 指南

游戏端向服务发送 JSON，并根据响应更新台词、动作和游戏状态。启动服务后可打开 [交互式 API 文档](http://127.0.0.1:8000/docs) 查看完整字段。

## 按游戏事件选择接口

下表的 POST 请求都带 `player_id`、`character_id`、`request_id`（事件广播用 `character_ids` 替代单个 `character_id`）。表中路径相对于基础地址。聊天请求另带 `scene_id` 和非负整数 `game_minute`（从开局起累计，同一玩家与角色之间可相等，不能倒退）。玩家发言、NPC 搭话和收尾请求可选传 `player_returned: true` 标记本次返回。

| 游戏何时调用 | 接口（POST） | 额外字段与结果 |
| --- | --- | --- |
| 玩家说话 | `/npc/chat/message` | 传 `message`，显示返回的 `reply` |
| 玩家说话，允许 NPC 先说过渡台词 | `/npc/chat/message/stream` | 请求体与 `/npc/chat/message` 相同，逐行读取 NDJSON |
| NPC 主动搭话 | `/npc/chat/accost` | 返回开场台词 `reply` |
| NPC 身边发生了事 | `/npc/chat/idle` | 传 `key, event`，同一 key 可追加新进展，返回 `recorded` |
| 多个 NPC 都获知同一事件 | `/npc/chat/idle/broadcast` | 使用 `character_ids` 列表或字符串 `"all"`，传 `key, event`，返回总体及逐角色记录结果 |
| 加入可透露的剧情线索 | `/npc/chat/lead` | 传当前未使用的 `key`、线索背景 `event`、线索 `clue`、透露条件 `disclose_when`、意愿 `willingness`（0 等玩家问，1 可暗示，2 可主动说）。可选 `memory_event`，返回 `recorded` |
| 移除已失效的线索 | `/npc/chat/lead/remove` | 传当前有效的线索 `key`，可选 `memory_event`，返回 `recorded`。移除后可以重新使用同一个 `key` |
| 玩家离开或返回 | `/npc/chat/slot` | 传 `boundary`，取 `left` 或 `returned`，返回 `recorded` |
| 游戏准备结束对话 | `/npc/chat/wrapup` | 传 `mode`（`required` 必须收尾，`optional` 由角色判断），可附 `reason, message`。按 `end_dialogue` 关闭对话；可选收尾时 `reply` 可以为 null |
| 游戏显式开启一轮对话 | `/npc/chat/session/open` | 传新的 `session_id`，不生成台词，返回 `recorded`。可选，首条成功发言也会隐式开启 |
| 游戏直接封存本轮会话 | `/npc/chat/session/close` | 传当前 `session_id`，返回 `recorded` |
| NPC 面临有限选项 | `/npc/behavior/choose` | 传 `scene_id, description, options`。至少一个选项，每项包含互不重复的整数 `key` 和 `description` |
| 游戏已执行决定 | `/npc/behavior/feedback` | 沿用该决定 ID，传字符串 `feedback`，成功返回 `{"recorded":true}` |
| 积累了较长的旧式聊天历史 | `/npc/evolution/compress` | 仅传三个公共字段。保留最近 20 条聊天记录，更早的未压缩记录中，没有 `session_id` 的记录每满 10 条生成一个摘要。数量不足时返回 `{"summaries":[]}`。原始记录保留 |
| 发生可能影响性格的重要事件 | `/npc/evolution/personality` | 加传 `event`，例如“渡口被淹后，老板收留了三户人家”。返回 `change`（一句变化描述，或 null） |
| 一轮行为反馈已结算 | `/npc/evolution/learn` | 仅传三个公共字段。处理已反馈且尚未学习的决定，返回处理范围和经验，每条经验附来源决定 ID |

查询行为记录使用 **GET** `/npc/behavior/history?player_id=…&character_id=…`。每项包含原请求 `request`、决定 `behavior` 和 `feedback`，尚未回传时反馈为 null。三个演化接口均由游戏显式触发，可在章节结算等时点分别调用。

## 事件广播

使用 `POST /npc/chat/idle/broadcast` 一次将同一事件记录到多个 NPC 的独立记忆中。例如：

```json
{
  "request_id": "event-001",
  "player_id": "save1",
  "character_ids": ["bargain_host", "bargain_guest"],
  "scene_id": "bargaining",
  "game_minute": 120,
  "key": "fire",
  "event": "客栈厨房着火了。"
}
```

`character_ids` 可以是非空角色 ID 列表（重复 ID 自动去重），也可以是字符串 `"all"`，表示当前游戏配置中所有角色。服务不判断角色是否在场或知情；仅应向应该获知这件事的角色广播。 `scene_id` 是事件发生的场景，不是自动筛选接收者的条件。

正常接受广播后返回 HTTP 200 及逐角色结果，即使有个别角色写入失败。例如：

```json
{
  "recorded": false,
  "results": {
    "bargain_host": {"recorded": true, "status": 200, "detail": null},
    "bargain_guest": {"recorded": false, "status": 503, "detail": "NPC service busy"}
  }
}
```

总体 `recorded` 仅在所有接收角色均成功时为 true。广播不是跨角色事务：成功写入的角色不会因其他角色失败而回滚。使用原来的请求 ID、场景、时间、key 和事件内容重试（可原样重试，也可仅发送失败的角色列表），已经成功的角色会返回原结果而不重复写入。请求 ID 与单角色事件接口一样，按玩家和角色去重；不能用同一 ID 为已成功接收的角色改写事件。使用 `"all"` 的每次请求都会按当前配置展开角色列表；需要固定接收范围时请使用明确的列表。

503 表示服务繁忙，可稍后原样重试；404 表示角色不存在；409 可能是请求 ID 冲突或该角色的游戏时间已经超过事件时间，需要检查原因，不能盲目重试。整体输入错误或未知场景会在扇出前拒绝请求（422 或 404）。

广播复用单角色事件的并发队列，分批处理，不调用 LLM，不改变各角色的会话和线索状态。工作台「广播事件」支持输入角色 ID 列表或 `all`，部分失败时可以原样重试。

## NPC 状态

在角色 JSON 中定义 `states`。游戏端设置某个玩家和 NPC 的状态后，服务会按定义把已设置的数值和描述提供给后续发言与行为选择。首次读取返回 `{"revision":0,"enabled":true,"values":{}}`。

| 接口 | 参数与返回 |
| --- | --- |
| `GET /npc/state` | 查询参数 `player_id`、`character_id`。返回 `enabled`、`values` 和 `revision`。 |
| `POST /npc/state/set` | 传 `player_id`、`character_id`，以及 `enabled` 或部分 `values`，例如 `{"low_mood":5}`。可选 `base_revision`，版本不符返回 409。返回更新后的快照。 |
| `POST /npc/state/adjust` | 传 `player_id`、`character_id`、`scene_id`、`event`。返回 `assessment`、`base_revision` 和 `changes`，每项包含 `before`、`delta`、`after`。 |

关闭 `enabled` 会停用发言和行为选择的状态上下文。游戏仍可读写快照，或显式请求调整建议。`adjust` 先让模型描述角色感受，再按规则评估数值。无须调整时 `changes` 为空。接受建议时，用建议的 `base_revision` 和各项 `after` 调用 `set` 提交。

工作台「NPC 状态」分组提供这三个操作。默认客栈配置的 `innkeeper` 已定义 `low_mood`，可以先设为 5，再用「玩家还清欠款」试调。

## 流式对话

调用流式接口后，按换行解析每个 JSON 对象。一次回忆可能依次返回：

```jsonl
{"type":"decision","decision":"recall","prelude":"容我想想，那是几时的事来着……"}
{"type":"result","result":{"reply":"那是五年前的事了。","end_dialogue":false,"revealed_lead_keys":[]}}
```

`decision` 可取 `reply`（直接回答）、`think`（权衡）、`recall`（回忆）或 `clarify`（需要澄清所指的会话）。收到非空的 `prelude` 就可以立即展示。正式回复在 `result.reply` 中，存档也以这条回复为准。判别超时或输出无效时按 `reply` 继续，`prelude` 为 null。

流中的 `error` 事件包含 `status` 和 `detail`。连接中断或收到可重试错误时，沿用原请求及 `request_id`。如果之前已经存档，重试只返回已保存的 `result`。

## 线索透露状态

玩家发言（含流式）、角色主动搭话和收尾接口的正式回复均包含 `revealed_lead_keys`，列出**本次新完整透露**的线索 key。仅暗示、复述已透露线索或没有正式台词时返回空数组。例如：

```json
{
  "reply": "这瓶酒已经陈酿十二年了。",
  "end_dialogue": false,
  "revealed_lead_keys": ["wine-year"]
}
```

游戏可根据这些 key 更新任务进展或解锁信息，不必自行解析 NPC 台词。相同 `request_id` 的重试仍返回原来的透露结果，游戏应按请求 ID 去重处理，避免重复奖励等副作用。

游戏加载存档、刷新页面或需要确认状态时，可查询 **GET** `/npc/chat/lead/status?player_id=save1&character_id=innkeeper`。无需场景、游戏时间、会话 ID 或请求 ID，不调用模型。

```json
{
  "revision": 12,
  "leads": {
    "wine-year": {"revealed": true},
    "ferry-news": {"revealed": false}
  }
}
```

该接口只返回当前有效线索的 key 和透露状态，不返回线索秘密正文。状态跨会话保存；移除线索后对应 key 消失，再次加入同 key 时作为新线索，初始状态为 false。无有效线索时 `leads` 为空对象。`revision` 是当前已提交的聊天日志版本。工作台提供「查询线索透露状态」操作。

## 按轮管理会话

游戏端为每轮对话指定一个新的 `session_id`。同一个存档玩家（`player_id`）和 NPC 同时最多有一轮进行中的会话。会话存在于数据库中，不与 HTTP 连接、页面或服务进程绑定。

1. 可调用 `POST /npc/chat/session/open`，传聊天公共字段及新会话 ID，显式开启会话，无需生成台词。也可以直接调用 `/npc/chat/message`、`/npc/chat/message/stream` 或 `/npc/chat/accost`，第一条成功发言会隐式开启会话。后续发言使用相同的 ID 和场景。事件和线索继续通过各自的接口记录。
2. 调用 `/npc/chat/wrapup` 时传同一 ID。NPC 确定告别时，服务会同时存档告别台词并封存会话。游戏也可以显式调用 `/npc/chat/session/close`，传入聊天公共字段和会话 ID。暂时离开或返回继续调用 `/npc/chat/slot`，回来可以接着聊同一轮。
3. 下一轮换用新 ID。逐轮摘要会在封存后后台生成。生成期间，下一轮会看到这轮的待摘要状态。摘要生成失败时保留原话和待摘要状态，后续会话请求或使用相同请求 ID 重试封存可以重新安排摘要。

角色可以参考已封存会话的摘要和个人记忆。玩家明确问起某次对话时，NPC 可以回忆原话，指代模糊时可以追问。旧客户端可以在**没有活跃会话时**省略 `session_id`；若已有活跃会话，玩家发言、搭话和收尾都必须明确使用该 ID。需要压缩旧式聊天历史时可调用 `/npc/evolution/compress`。

### 查询与崩溃恢复

游戏加载存档、页面刷新或重新连接后，先调用：

```http
GET /npc/chat/session/active?player_id=save1&character_id=innkeeper&include_dialogue=true
```

此接口只读取已提交的存档，不需要 `request_id`、`scene_id` 或 `game_minute`，也不会调用模型。存在活跃会话时，例如：

```json
{
  "active": true,
  "session": {
    "session_id": "night-1",
    "scene_id": "tavern",
    "start_revision": 4,
    "start_minute": 60,
    "last_turn_minute": 65,
    "dialogue": [
      {"game_minute": 65, "speaker": "player", "text": "掌柜的，今天还有客房吗？", "turn_revision": 5},
      {"game_minute": 65, "speaker": "npc", "text": "还有一间。", "turn_revision": 5}
    ]
  },
  "latest_revision": 6,
  "latest_game_minute": 68
}
```

`include_dialogue` 默认为 false（`dialogue: null`）；传 true，返回最多最近 20 个已提交的发言请求对应的玩家/NPC 原话。显式开启但尚未发言时，`last_turn_minute` 为 null，原话列表为空。没有活跃会话时，返回 `active: false, session: null`；仍会返回最新聊天记录的版本和游戏分钟（没有任何记录时分别为 0 和 null）。

- **继续会话：** 使用查询到的 `session_id` 和 `scene_id` 继续发言，游戏分钟不能小于 `latest_game_minute`。
- **丢弃当前会话界面但保留记忆：** 用查询到的 ID 和场景调用原有的 `POST /npc/chat/session/close`，游戏分钟取当前游戏时间与 `latest_game_minute` 的较大值，随后用新的 ID 开启下一轮。封存不生成告别台词，已保存原话不会被删除，也不会误关后来创建的会话。尚无对话的会话不需要模型总结。
- **没有活跃会话：** 正常开启新一轮即可。

同一个 `request_id` 的开启、发言和封存仍然支持原样重试。已封存的 ID 不能再开启；新的封存请求若指向已经封存的 ID，返回 409，不会重复写入。游戏可再次查询确定是否有需要处理的活跃会话。新会话冲突时，409 的 `detail.code` 为 `active_session_exists`，并返回当前活跃的 `session_id`、`scene_id`；其它会话冲突码为 `session_closed`、`session_already_open`、`session_scene_mismatch`。查询返回的是当时已提交的状态，若仍有发言或开启请求正在执行，应在收到冲突后重新查询。

服务不会按现实时间自动封存会话：游戏可能正常暂停很长时间，由游戏端决定恢复还是结束。如果重新载入的是更早的存档分支，不能将同一 `player_id` 的游戏时间回拨，应使用独立的存档 ID。

工作台的「查询活跃会话」操作可以查看已保存原话，并自动回填活跃会话 ID、场景和最新游戏时间，随后可切换到发言或封存操作。

## 重试与排查

| 现象 | 游戏端或开发者的处理方式 |
| --- | --- |
| 超时，无法确定是否写入 | 原样重发同一请求，保留 `request_id`。每个新事件分配新 ID；再次触发学习或压缩也要使用新 ID，否则会取回上次结果 |
| 404 | 对照配置文件名检查角色和场景 ID；反馈时还要核对玩家、角色及原决定 ID |
| 409 | 查看响应中的 `detail`。输入冲突时检查 ID 复用、游戏时间、重复线索或不同反馈；若提示历史被并发更新，按提示重发同一请求 |
| 422 | 在 `/docs` 核对必填字段、额外字段与类型，尤其是选项 key 应为 JSON 整数 |
| 502 | 查看 API 终端日志，检查模型连接、凭据和模型输出校验；恢复后使用原请求重试 |
| 数据库启动失败 | 运行 `docker compose ps` 和 `docker compose logs mysql`，核对端口及密码 |

行为选择和反馈的完整 JSON 示例见[行为接口](NPC_BEHAVIOR.md)。当前版本的完整请求及响应结构也可从运行中的 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) 获取。

## 线索和事件怎么写

加入或移除线索时，`memory_event` 只写简单的持有变化，例如「你持有了一瓶酒」或「你不再持有这瓶酒」。省略它时，只更新当前线索。线索背景、私有信息和透露条件用于当前提示词，移除后不再作为有效线索提供给 NPC。

交易结果、物品去向和事情的经过请用 `/npc/chat/idle` 单独记录。例如，交付酒时先移除 `wine-year` 线索，再写事件「你把酒和铜钱一起换了间房」。谈崩后酒被巡捕没收，也移除同一个线索，事件则写「巡捕没收了你的酒」。如果谈崩后仍然持有酒，只需写谈判结果的事件，线索可以保留。
