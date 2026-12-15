# NPC 行为接口

每次交互由游戏端分配一个 request_id，在同一 player_id 和 character_id 下唯一。

## 1. 游戏发起选择

POST /npc/behavior/choose

```json
{
  "request_id": "meal-001",
  "player_id": "save-1",
  "character_id": "innkeeper",
  "scene_id": "tavern",
  "description": "午餐时间到了，你想吃哪一道？",
  "options": [
    {"key": 1, "description": "热汤面"},
    {"key": 2, "description": "烤鱼"}
  ]
}
```

## 2. 后端返回行为，游戏按 option_key 执行

```json
{"option_key": 1, "option": "热汤面", "reason": "我一会儿还要照看客人，吃碗面省时间。"}
```

## 3. 游戏回传实际结果

POST /npc/behavior/feedback

```json
{"request_id": "meal-001", "player_id": "save-1", "character_id": "innkeeper", "feedback": "面条卖完了，掌柜没吃上。"}
```

成功返回 `{"recorded": true}`。重复提交相同请求或相同反馈可安全重试。复用同一标识修改请求或反馈会返回 409。未知交互的反馈返回 404。无选项、重复 key 或非整数 key 返回 422。模型输出无效或选了不存在的 key 返回 502，可以使用原请求重试。

## 查询行为记忆

GET /npc/behavior/history?player_id=save-1&character_id=innkeeper

每条记录包含原始 request、已选择的 behavior 和游戏返回的 feedback。等待游戏反馈时 feedback 为 null。反馈写回同一条记录。行为历史跨场景保存，列表按 request_id 排列。后续对话和行为选择可参考近期记录。

[返回 HTTP API 指南](API.md)
