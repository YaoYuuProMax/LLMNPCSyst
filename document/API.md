# HTTP API 指南

游戏端向服务发送 JSON，并根据响应更新台词、动作和游戏状态。启动服务后可打开 [交互式 API 文档](http://127.0.0.1:8000/docs) 查看完整字段。

## 按游戏事件选择接口

下表的 POST 请求都带 `player_id`、`character_id`、`request_id`。表中路径相对于基础地址。聊天请求另带 `scene_id` 和非负整数 `game_minute`（从开局起累计，同一玩家与角色之间可相等，不能倒退）。玩家发言、NPC 搭话和收尾请求可选传 `player_returned: true` 标记本次返回。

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
| 游戏直接封存本轮会话 | `/npc/chat/session/close` | 传当前 `session_id`，返回 `recorded` |
| NPC 面临有限选项 | `/npc/behavior/choose` | 传 `scene_id, description, options`。至少一个选项，每项包含互不重复的整数 `key` 和 `description` |
| 游戏已执行决定 | `/npc/behavior/feedback` | 沿用该决定 ID，传字符串 `feedback`，成功返回 `{"recorded":true}` |
| 积累了较长的旧式聊天历史 | `/npc/evolution/compress` | 仅传三个公共字段。保留最近 20 条聊天记录，更早的未压缩记录中，没有 `session_id` 的记录每满 10 条生成一个摘要。数量不足时返回 `{"summaries":[]}`。原始记录保留 |
| 发生可能影响性格的重要事件 | `/npc/evolution/personality` | 加传 `event`，例如“渡口被淹后，老板收留了三户人家”。返回 `change`（一句变化描述，或 null） |
| 一轮行为反馈已结算 | `/npc/evolution/learn` | 仅传三个公共字段。处理已反馈且尚未学习的决定，返回处理范围和经验，每条经验附来源决定 ID |

查询行为记录使用 **GET** `/npc/behavior/history?player_id=…&character_id=…`。每项包含原请求 `request`、决定 `behavior` 和 `feedback`，尚未回传时反馈为 null。三个演化接口均由游戏显式触发，可在章节结算等时点分别调用。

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
{"type":"result","result":{"reply":"那是五年前的事了。","end_dialogue":false}}
```

`decision` 可取 `reply`（直接回答）、`think`（权衡）、`recall`（回忆）或 `clarify`（需要澄清所指的会话）。收到非空的 `prelude` 就可以立即展示。正式回复在 `result.reply` 中，存档也以这条回复为准。判别超时或输出无效时按 `reply` 继续，`prelude` 为 null。

流中的 `error` 事件包含 `status` 和 `detail`。连接中断或收到可重试错误时，沿用原请求及 `request_id`。如果之前已经存档，重试只返回已保存的 `result`。

## 按轮管理会话

游戏端为每轮对话指定一个新的 `session_id`。同一个玩家和 NPC 同时可以有一轮进行中的会话。

1. 调用 `/npc/chat/message`、`/npc/chat/message/stream` 或 `/npc/chat/accost` 时传会话 ID。第一条成功发言会开启该会话，后续发言使用相同的 ID 和场景。事件和线索继续通过各自的接口记录。
2. 调用 `/npc/chat/wrapup` 时传同一 ID。NPC 确定告别时，服务会同时存档告别台词并封存会话。游戏也可以显式调用 `/npc/chat/session/close`，传入聊天公共字段和会话 ID。暂时离开或返回继续调用 `/npc/chat/slot`，回来可以接着聊同一轮。
3. 下一轮换用新 ID。逐轮摘要会在封存后后台生成。生成期间，下一轮会看到这轮的待摘要状态。摘要生成失败时保留原话和待摘要状态，后续会话请求或使用相同请求 ID 重试封存可以重新安排摘要。

角色可以参考已封存会话的摘要和个人记忆。玩家明确问起某次对话时，NPC 可以回忆原话，指代模糊时可以追问。旧客户端可以省略 `session_id`，需要压缩旧式聊天历史时可调用 `/npc/evolution/compress`。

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
