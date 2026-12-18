<h1 align="center">LLMNPCSyst</h1>

<p align="center"><strong>让 NPC 记得昨天的约定，决定今天要不要再相信玩家一次。</strong></p>

<p align="center">
  <a href="#快速接入">快速接入</a> ·
  <a href="studio/README.md">NPC Studio</a> ·
  <a href="document/CONFIGURATION.md">角色与世界观</a> ·
  <a href="document/API.md">HTTP API</a>
</p>

用 **JSON 或 NPC Studio** 写好世界观、场景和角色，通过 HTTP 把大语言模型驱动的 NPC 接入你的游戏。你负责定义可用动作、执行选择并回传结果。后端负责生成台词、做出选择，并为每个存档保存角色记忆。

> **第一晚 · 渡口**
>
> **玩家**　船钱差两文。我把刨子押你这儿，明天来赎，行吗？
>
> **阿渡**　行。明儿日落前来。过了点，我就拿它修船了。
>
> **第二晚 · 玩家带着钱赶回渡口**
>
> **玩家**　还来得及吗？
>
> **阿渡**　你倒会挑时候，太阳刚挨着山尖。喏，刨子拿去。昨夜雨大，我给你裹了层油布。

在这段示意对话里，**收下刨子**可以是一次真正的游戏决策。游戏提供「接受抵押」和「拒绝赊账」两个选项。阿渡选了前者，游戏就把刨子从玩家背包转给他，再把结果告诉后端。下次见面，阿渡就能结合这段经历理解那句「还来得及吗？」

## 快速接入

### 1. 写一个角色

在 `config/` 下将 [template](config/template/) 复制为一个新目录，例如 `my_game`。在根目录的 `.env` 中设置 `NPC_GAME=my_game`（未设置时默认为 `game1`），无需修改 Python 源码。

| 文件 | 写什么 | 以渡口为例 |
| --- | --- | --- |
| `world.json` | 世界背景与规则 | 镇上只有一条渡船，日落停航。 |
| `scenes/example_scene.json` | 地点和现场环境 | 渡口的木桩上挂着一盏油灯。 |
| `characters/example_npc.json` | 身份、性格和说话方式 | 阿渡是个嘴硬心软的摆渡人。 |

<details>
<summary>展开查看阿渡的角色 JSON</summary>

```json
{
  "name": "阿渡",
  "persona": "在镇上摆渡十年，闲下来就自己修船。",
  "personality": "嘴硬心软，答应的事一定记得，最在意别人守不守时。",
  "speech_example": "上船吧。再磨蹭，太阳可不等你。"
}
```

</details>

可以直接编辑文件，也可以在安装 Python 依赖后运行 `python studio.py --game my_game --offline`，打开 [NPC Studio](http://127.0.0.1:8010/studio/) 编辑并保存。场景和角色文件的名称去掉 `.json` 后就是 API 使用的 ID。具体字段见[游戏配置](document/CONFIGURATION.md)。

### 2. 启动 NPC 后端

按[部署指南](document/DEPLOYMENT.md)安装依赖，在后端配置 DeepSeek API Key 和 MySQL 密码，并启动 MySQL。使用已安装依赖的 Python 环境，从仓库根目录运行：

```shell
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

后端默认监听本机。启动后可以在 [交互式 API 文档](http://127.0.0.1:8000/docs) 中直接发送第一条对话。

### 3. 从游戏发送第一条消息

向 `http://127.0.0.1:8000/npc/chat/message` 发送 POST 请求，内容类型为 `application/json`。如果你沿用了模板文件名，可以发送以下请求体：

```json
{
  "player_id": "save-001",
  "character_id": "example_npc",
  "scene_id": "example_scene",
  "request_id": "chat-001",
  "game_minute": 0,
  "message": "船家，天快黑了，还能送我过河吗？"
}
```

把响应中的 `reply` 显示为 NPC 台词。用 `player_id` 区分存档，同一次请求重试时沿用原请求体和 `request_id`。每条新消息分配新的 `request_id`，同一存档与角色的 `game_minute` 随游戏时间推进。

## 把对话接进玩法

| 你想实现的功能 | 接入文档 |
| --- | --- |
| 阿渡决定是否接受抵押，游戏据此转移物品 | [行为选择与结果反馈](document/NPC_BEHAVIOR.md) |
| 隔天再见，阿渡能回忆起玩家昨天的承诺 | [按轮管理会话](document/API.md#按轮管理会话) |
| 玩家问起航期时，阿渡才透露末班船提前的消息 | [线索与事件](document/API.md#线索和事件怎么写) |
| 只有亲历旧渡口洪水的人知道当年的隐情 | [世界知识与角色故事](document/CONFIGURATION.md#世界知识与角色故事) |
