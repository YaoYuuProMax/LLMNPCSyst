# NPC Studio

按[部署指南](../document/DEPLOYMENT.md)安装 Python 依赖后，在项目根目录运行以下任一命令，打开 [NPC Studio](http://127.0.0.1:8010/studio/)。

```powershell
# 离线编辑配置、预览请求，不需要启动数据库
.\.venv\Scripts\python.exe studio.py --offline

# 在线调试，需先按部署指南配置 .env 并启动 MySQL
.\.venv\Scripts\python.exe studio.py

# 显式选择 game2 配置（优先于 NPC_GAME）
.\.venv\Scripts\python.exe studio.py --game game2 --offline
```

1. 左侧选择世界观、场景或角色，点「＋」新增场景或角色。表单和 JSON 共用一份草稿，点击「保存配置」写入 `config/<游戏目录>/`。游戏目录优先由 `--game` 指定，否则读取环境变量 `NPC_GAME` 或默认 `game1`。外部修改过文件时请先复制草稿再刷新。
2. 右侧选择角色、场景和接口，填写参数后预览请求。复制按钮复制 POST 请求体或 GET 路径。在线模式可直接发送，查看下方的响应和请求记录。
3. 测试时使用独立的玩家 ID，同一存档的游戏分钟不能倒退。选择行为后切到行为反馈，自动带入本页该玩家和角色最近一次行为的请求 ID。清空显示不会删除数据库记录。

在线工作台自带 NPC 服务，保存立即对该进程生效。另行启动的游戏后端仍需重启才能读取修改。两者共用数据库，在线调用可能产生模型费用。仅在本机使用工作台，请勿对外代理。普通 `main:app` 不包含配置编辑接口。

程序内集成可使用 `from studio.server import create_app`，调用 `create_app("game2", offline=True)`（在线时为 `offline=False`）。各实例使用自己选定的配置目录及 NPC 服务。

世界、场景和角色字段见[游戏配置](../document/CONFIGURATION.md)。
