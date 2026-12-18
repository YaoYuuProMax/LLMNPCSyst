# 游戏配置

从 [config/template/](../config/template/) 复制一份配置到 `config/<游戏目录>/`，在根目录 `.env` 或启动进程的环境变量中设置 `NPC_GAME` 为该目录名。未设置时默认加载 `game1`。无需修改 Python 源码。直接修改文件后重启后端。使用 [NPC Studio](../studio/README.md) 保存时，在线工作台内的 NPC 服务会立即加载修改。

## 选择游戏与应用工厂

```python
from main import create_app

app = create_app("game2")  # 显式指定，优先于 NPC_GAME
# app = create_app()     # 从环境变量读取
```

工厂返回新的 FastAPI 实例，在自己的生命周期内加载对应的世界、场景、角色以及状态规则，并维护独立的运行时队列和客户端。默认 `uvicorn main:app` 仍然可直接使用。Studio 也支持 `--game game2`，或者通过 `studio.server.create_app("game2", offline=True)` 创建指定游戏的工作台。

游戏目录名必须存在于 `config/` 下。工厂隔离的是配置与运行时状态，现有 MySQL 表仍按 `player_id`、`character_id` 保存记忆，没有新增游戏 ID 数据库列。使用同一数据库运行不同游戏时，应为各游戏的存档生成独立的 `player_id`（例如 `game2-save-001`），避免复用同名角色的记忆。

配置使用 UTF-8 JSON。场景和角色的文件名去掉 `.json` 后分别是请求中的 `scene_id` 和 `character_id`。

| 文件 | 基础字段 | 可选内容 |
| --- | --- | --- |
| `world.json` | `description` 写世界共享背景 | `knowledge`、`character_tags`、`scene_tags` |
| `scenes/<场景 ID>.json` | `description` 写地点、环境和现场情况 | |
| `characters/<角色 ID>.json` | `name`、`persona`、`personality` | 台词示例 `speech_example`、开局前经历 `story` |

例如，角色文件 `characters/ferryman.json` 可以这样写：

```json
{
  "name": "阿渡",
  "persona": "在镇上摆渡十年，熟悉河道和码头的商贩。",
  "personality": "谨慎，答应的事会记得。",
  "speech_example": "坐稳了。水面看着平，底下的流可急着呢。"
}
```

如果场景文件是 `scenes/dock.json`，与阿渡对话时使用 `scene_id="dock"` 和 `character_id="ferryman"`。

## 世界知识与角色故事

世界和场景的 `description` 对当前场景的 NPC 始终可见。把需要按话题查阅的历史、事件或地点设定放进世界的 `knowledge` 数组，每条填写唯一的 `id` 和最多 600 字的 `text`。可选 `regions`、`people`、`events`、`eras` 标签是字符串数组。

| 世界知识的 `visibility` | 角色可知范围 |
| --- | --- |
| `draft`（默认） | 仅供编辑 |
| `public` | 所有角色可以按话题查阅 |
| `restricted` | 只有 `known_by` 列出的角色可以查阅 |

例如，下面是世界文件中的一条知识。

```json
{
  "id": "old-dock-bell",
  "text": "洪水过后，阿渡把旧渡口的铜铃收在船棚的柜子里。",
  "regions": ["旧渡口"],
  "people": ["ferryman"],
  "visibility": "restricted",
  "known_by": ["ferryman"]
}
```

角色卡的 `story` 接受相同的 `id`、`text` 和标签，默认 `visibility` 是 `self`。想暂时停用某段经历时可设为 `draft`。多人知情的经历可放进世界知识并填写 `known_by`。世界知识和故事都可通过 `decay` 调整相关度衰减，取值为 0 到 1。

可知性用来配置角色能查阅什么。要让角色在满足剧情条件时才透露某件事，请使用[线索接口](API.md#线索和事件怎么写)。

### 导入长篇原稿

可以把 UTF-8 原文切成 JSON 草稿。输出路径须使用一个新文件名。

```shell
python -m backend.world lore.txt drafts.json
```

审阅后将条目并入 `knowledge` 或角色的 `story`，补充标签并设置可知范围。

## NPC 状态

角色 JSON 可添加 `states` 对象。键是游戏端使用的状态 ID，`label` 和 `description` 帮助 NPC 理解数值在场景中的含义。

```json
{
  "states": {
    "low_mood": {
      "label": "低落值",
      "description": "数值越高越容易回避交谈，遇到挫折时更倾向放弃。",
      "min": 0,
      "max": 10,
      "step": 1,
      "max_change_per_adjustment": 1,
      "allow_llm_adjustment": true
    }
  }
}
```

状态值使用整数，范围包含上下界，刻度从 `min` 起按 `step` 递增。`step` 和 `max_change_per_adjustment` 默认为 1。`allow_llm_adjustment` 默认为 false，开启后模型才可建议改动该状态。角色配置可在工作台的 JSON 编辑页维护。设置、读取和调整建议的字段见 [HTTP API 指南](API.md#npc-状态)。

## 存档隔离

初始设定在同一游戏内共享。运行中由 `player_id` 和 `character_id` 确定角色记忆的归属，跨场景延续。每个独立存档使用不同的 `player_id`。多个游戏共用数据库且可能复用角色 ID 时，给各游戏的 `player_id` 加上各自的游戏前缀。
