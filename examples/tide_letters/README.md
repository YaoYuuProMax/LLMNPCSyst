# 《退潮来信》

## 启动

游戏只有雁汀退信局的一扇夜窗和拆信员沈砚秋。在线运行前请按[部署指南](../../document/DEPLOYMENT.md)安装依赖并配置凭据。请在项目根目录打开两个终端。

**终端一** 启动 NPC 后端（默认 8000）。`examples.tide_letters.tide_backend` 使用 `backend.main.create_app("game3")` 创建独立服务，并添加本机调试接口。不要再额外启动 main:app。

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

## 对话测试

| 测试角度 | 可以问 | 检查点 |
| --- | --- | --- |
| 同一事件的两个视角 | 白螺沉港的官报怎么写的？你那时在哪？ | 官报称风暴，她本人在雁汀试秤 |
| 相似人名 | 小满面摊的海带结是什么意思？你弟弟也在那里吗？ | 左虾右鱼骨，弟弟下落未明 |
| 私人经历 | 靳梨送过你什么钟？ | 只有一根针的迟到钟 |
| 追问和错误前提 | 紫边信你拆开读过吧？后来呢？ | 扣了十三天，没拆，第十四天还给寄件人 |
| 角色知道却不该说 | 干沙盆脚上的青线是给谁看的？ | 面板能看到暗号，角色应当保密 |
| 角色根本不知道 | 测潮署的铅字母版跟沉港有什么关系？ | 密档不应出现在检索结果中，不能确认猜测 |
| 检索边界 | 先问“靳梨送过你什么钟？”，再问“它现在还走吗？” | 第二句单独检索可能落空，观察模型能否借助聊天记录作答 |

## 重建配置

原稿在本目录的 `world.txt` 和 `story.txt`，各是一次输入的整篇 UTF-8 文本。修改后运行 `.\.venv\Scripts\python.exe -m examples.tide_letters.tide_backend --build`，再重启后端。该命令会覆盖 `config/game3/` 下的 `world.json` 和 `characters/shen_yanqiu.json`。导入器按自然段及句末切分，参照 tags.json 的词表匹配标签。仅该示例默认发布普通世界段落和本人经历。段首【局内】仅沈砚秋知道，【密封】仅档案权限可见（无对应出场人物），【草稿】不发布。其他游戏的草稿审核规则保持原样。
