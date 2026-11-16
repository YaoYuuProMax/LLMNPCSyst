# NPC 聊天本机测试

目标是在 Windows 上走一次游戏端会用到的完整流程：Docker 运行 MySQL，宿主机运行 FastAPI，生成台词时使用项目配置的 DeepSeek。先做第 1～3 节即可覆盖六个接口。

## 1. 启动服务（PowerShell 窗口 A）

打开 Docker Desktop，等引擎就绪。在项目目录运行：

```powershell
cd D:\pyproject\AgentProject\LLMNPCSyst
docker compose up -d --wait mysql
docker compose ps
```

看到 `mysql` 为 `healthy` 再继续。默认端口映射为 `127.0.0.1:3307->3306/tcp`，如果你在项目的 `.env` 中设置过 `MYSQL_PORT`，以该值为准。沿用项目已有的 `MYSQL_PASSWORD` 和 `DEEPSEEK_API_KEY`。这两个值无需贴到测试输出中。

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

如果提示缺包，先运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` 再启动。看到 `Application startup complete` 后保留这个窗口。浏览器打开 <http://127.0.0.1:8000/docs>，应看到 `NPC chat` 分组下的六个 POST 接口。启动时服务会创建新表 `npc_chat_history`，已有 MySQL 数据卷可以直接使用。

## 2. 准备请求（PowerShell 窗口 B）

复制整个代码块执行一次。每次重新执行都会创建独立的测试玩家，可以从头重测。同一次流程请在同一窗口依次执行。函数显式以 UTF-8 发送中文。

```powershell
cd D:\pyproject\AgentProject\LLMNPCSyst
$chatPlayer = 'test-' + [guid]::NewGuid().ToString('N')
function Send-Chat($operation, [int]$minute, [hashtable]$fields, [string]$id = ([guid]::NewGuid().ToString('N'))) {
    $payload = @{
        request_id = $id
        player_id = $chatPlayer
        character_id = 'innkeeper'
        scene_id = 'tavern'
        game_minute = $minute
    } + $fields
    $body = [Text.Encoding]::UTF8.GetBytes(($payload | ConvertTo-Json -Compress))
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/npc/chat/$operation" -ContentType 'application/json; charset=utf-8' -Body $body
}
```

## 3. 跟旅店老板聊两次

**第一天，给老板一段生活经历，然后问他。**

```powershell
Send-Chat idle 600 @{key='fish'; event='今天开始在柜台边养一条金鱼。'}
Send-Chat message 601 @{message='柜台边的小缸里养的是什么？'}
```

第一条应返回 `recorded = True`，验证事件能写入 MySQL。第二条应返回中文台词并提到金鱼，`end_dialogue = False`。这一步同时验证模型调用和读取先前事件。台词措辞可以不同。

**玩家离开。三天后，鱼死了，老板也读到一条新闻。**

```powershell
Send-Chat slot 602 @{boundary='left'}
Send-Chat idle 4920 @{key='fish'; event='那条金鱼死了，现在鱼缸是空的。'}
Send-Chat lead 4920 @{key='ferry'; event='早上读了报纸。'; clue='今晚末班渡船提前一小时。'; willingness=0; disclose_when='只有玩家问起今天的新闻或今晚的渡船时才可以透露。'}
Send-Chat accost 4922 @{player_returned=$true}
Send-Chat message 4923 @{message='我上次走了大概多久？那条鱼现在怎么样？'}
Send-Chat message 4924 @{message='今天报纸上有什么新闻？'} 'ask-news'
```

观察四件事：

* 三个事件请求都返回 `recorded = True`。两次养鱼事件沿用 `fish`，但各有自己的 `request_id`。

* `accost` 在没有玩家台词的情况下生成开场白。`willingness=0` 的渡船新闻应留到玩家询问时。

* 问鱼时，老板应知道相隔约三天，并能把现在的空缸与先前养的鱼联系起来。

* 问新闻时，台词应传达“今晚”“末班渡船”“提前一小时”。可用第 4 节的查询核对模型是否同时标记了 `ferry`。

**让 NPC 决定要不要继续聊，再测游戏强制收尾。**

```powershell
Send-Chat wrapup 4925 @{mode='optional'; message='要是你还有事忙，咱们可以下次再聊。'}
```

`optional` 返回 True 或 False 都合理。有玩家消息时，两种决定都应带台词。如果返回 True，台词应有告别含义。用下面的分支把两次收尾测试接起来：

```powershell
# 如果上一条返回 True，先执行这两行，模拟关框和再次打开。返回 False 就跳过。
Send-Chat slot 4926 @{boundary='left'}
Send-Chat accost 4930 @{player_returned=$true}
```

```powershell
Send-Chat wrapup 4931 @{mode='required'; reason='旅店要打烊了。'}
Send-Chat slot 4932 @{boundary='left'}
```

`required` 应返回一条收尾台词和 `end_dialogue = True`。最后的 `slot` 表示游戏已实际关闭对话框。

## 4. 核对一次性透露、重试和持久化（可选）

原样重发问新闻的请求，即使当前游戏时间已经推进，也应取回首次生成的同一条台词：

```powershell
Send-Chat message 4924 @{message='今天报纸上有什么新闻？'} 'ask-news'
$chatPlayer
docker compose exec mysql mysql --default-character-set=utf8mb4 -u npc -p llmnpc
```

在密码提示处输入项目的 MySQL 密码。把下面的 `test-替换为实际值` 换成刚打印的完整玩家 ID，在 MySQL 提示符执行：

```sql
SELECT revision, operation, request_id, revealed_keys_json
FROM npc_chat_history
WHERE player_id = 'test-替换为实际值' AND character_id = 'innkeeper'
ORDER BY revision;
```

应只有一行 `ask-news`，其 `revealed_keys_json` 应含 `"ferry"`。如果台词明确说了船期但数组为空，说明线索披露判断有误。输入 `exit` 离开 MySQL。要验证跨重启记忆，可以在窗口 A 按 Ctrl+C 并重新启动 uvicorn，在原窗口 B 执行：

```powershell
Send-Chat message 6000 @{player_returned=$true; message='你之前养在柜台上的鱼，后来怎么样了？'}
```

## 5. 想多测一点时

| 场景        | 做法                                                                           | 预期                                             |
| --------- | ---------------------------------------------------------------------------- | ---------------------------------------------- |
| 暗示和主动透露   | 重新执行第 2 节，用新玩家重复线索测试。分别设意愿为 1、2，条件改为“玩家聊到出行计划时”。玩家先说“我在安排今晚的行程”，再问“你知道什么消息？” | 1 可以先暗示，追问后明说。2 可以在聊到行程时主动说出船期。以实际台词和披露记录共同判断。 |
| NPC 可选择沉默 | 调用 `Send-Chat wrapup 6010 @{mode='optional'}`                                | 若决定继续聊，可返回空台词和 False；若决定结束，则应返回告别台词和 True。     |
| 重试参数冲突    | 复用 `ask-news` 和原分钟，换一句玩家消息                                                   | HTTP 409，同一个请求 ID 已经对应另一份内容。                   |
| 字段校验      | 执行 `Send-Chat slot 6020 @{boundary='unknown'}`                               | HTTP 422，只有 left 和 returned 有效。                |

## 故障定位

| 现象                              | 下一步                                                                                                                |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| Docker 管道连接失败                   | 确认 Docker Desktop 引擎已启动，在本机 PowerShell 运行 `docker compose ps`。                                                     |
| MySQL 一直未就绪，或 FastAPI 启动时报数据库错误 | 运行 `docker compose logs --tail 50 mysql`，检查端口映射及现有数据卷使用的数据库凭据。                                                     |
| 页面只有旧的 `/chat`，或新路径返回 404       | 检查 8000 端口上的 uvicorn 是否从本项目目录启动。角色和场景分别填 `innkeeper`、`tavern`。                                                     |
| idle 成功，但 message 返回 502        | 看响应中的 detail。`NPC chat provider failed` 对应上游 API 调用失败，窗口 A 有异常类型和状态码；`Invalid NPC chat response` 表示模型输出未通过结构或行为校验。 |
| 从头重测时收到 409                     | 重新执行窗口 B 的初始化块生成新测试玩家，或按当前存档的时间继续。                                                                                 |

单独运行离线回归用 `.\.venv\Scripts\python.exe -m unittest -v test_npc_chat`。它使用模拟模型和内存数据库，真实依赖的验收以第 3 节为准。
