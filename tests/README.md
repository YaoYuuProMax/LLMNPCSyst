# 项目测试

## 离线回归

从仓库根目录运行。安装项目依赖和 PyQt5 后，可覆盖后端、工作台以及客栈客户端。测试使用模拟模型和内存数据库。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt PyQt5
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m unittest discover -v
```

## 在线验收

根据[部署指南](../document/DEPLOYMENT.md)启动服务，使用默认的 `game1` 配置。聊天、线索、持久化、同请求重试和服务重启见[聊天验收手册](NPC_CHAT_TESTING.md)。

## 在线跑一次聊天、行为与学习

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

`processed_request_ids` 列出本次处理的决定 ID，`lessons` 给出提炼的经验。证据不足时经验列表可以为空。后续聊天和选择可以参考已有经验、性格变化、记忆摘要及近期行为。

## 会话与记忆验收

- 在工作台使用「广播事件」向两个角色发送同一事件，分别确认角色后续发言均能参考该事件，未指定的角色不会收到。检查逐角色结果，并尝试输入不存在的角色，确认其他有效角色仍能成功记录。
- 使用工作台显式开启一个会话并发送台词，模拟刷新/退出客户端（保留相同玩家 ID），甚至重启后端。调用活跃会话查询，确认能够找回会话 ID、最新游戏分钟和近期原话。尝试开启另一会话应返回 409；封存查询到的会话后再开启新 ID 应成功。重试旧封存请求不得影响新会话。
- 在第 1 轮谈酒龄并封存，然后登记喝完酒的事件并移除酒的线索。第 2 轮换新 ID，把游戏分钟向后推进一天，再问「昨天你说这酒多少年？」。观察 NPC 能否回忆昨天的回答，并知道今天酒已喝完。
- 在第 1 轮聊「能否拿刨子抵房钱」后封存。下一轮分别问「还能拿工具抵房钱吗？」和「你说刨子抵房钱时的原话是什么？」。观察历史证据和原话是否分别生效。换成「今天买了苹果」，检查回复是否仍围绕当前话题。
- 在客栈示例中分别问 `bargain_host` 和 `bargain_guest`「旧渡口的铜铃在哪里？」，观察两人能否说出迁址史，以及铜铃的去向是否只由老板娘说出。
- 长篇设定和角色可知性见[《退潮来信》的对话测试](../examples/tide_letters/README.md#对话测试)。
