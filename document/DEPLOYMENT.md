# 部署 NPC 服务

## 本地部署

准备 Python（建议 3.11）、带 Compose 的 Docker Desktop，以及可用的 DeepSeek API Key。打开 Docker Desktop，在项目根目录执行以下步骤。命令使用 Windows PowerShell。macOS 或 Linux 可以用 `python3 -m venv .venv` 创建环境，并用 `.venv/bin/python` 替换下文的 Python 路径。

1. 在根目录创建或编辑 `.env`。已有可用配置可以直接沿用。首次配置时替换前两项占位符，凭据仅保存在后端。

   ```dotenv
   MYSQL_PASSWORD=replace_with_your_database_password
   DEEPSEEK_API_KEY=replace_with_your_deepseek_key
   MYSQL_PORT=3307
   NPC_GAME=game1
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

看到 `Application startup complete` 后，打开 [交互式 API 文档](http://127.0.0.1:8000/docs)。默认部署供同机游戏端访问，基础地址为 `http://127.0.0.1:8000`。Compose 负责 MySQL，API 在宿主机运行。MySQL 初始化后将存档保存在 Docker 命名卷中。

选择其它游戏时可以修改 `.env` 中的 `NPC_GAME`，也可以在启动前用 PowerShell 设置 `$env:NPC_GAME = 'game2'`，进程环境变量优先于 `.env`。后端支持工厂启动方式 `python -m uvicorn main:create_app --factory --host 127.0.0.1 --port 8000`，同样读取该环境变量。详见[配置指南](CONFIGURATION.md)。

日常停止 API 用 Ctrl+C，停止数据库用 `docker compose stop mysql`。再次启动时重复步骤 3、4。`docker compose down -v` 会删除 `mysql_data` 及其中的存档。已有卷沿用初始化时的数据库密码，单独修改 `.env` 不会更新数据库用户密码。

升级到显式会话生命周期版本时，后端启动会自动为已有的 `npc_chat_session` 表补充活跃会话唯一约束，不需要重建数据库或清空原会话。旧存档如果异常地为同一玩家/NPC 保存了多个活跃会话，迁移会失败而不是擅自删除或封存它们。正常暂停或服务重启不会让会话自动结束，游戏可通过活跃会话接口恢复或封存。

## 并发配置

使用单个 Uvicorn worker 启动服务。同一玩家与 NPC 的写请求按顺序处理，不同玩家或不同 NPC 的请求可以同时处理。

可在项目的 `.env` 中设置以下参数，重启服务后生效。

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `NPC_CONCURRENCY` | 8 | 同时执行的写请求数 |
| `NPC_MAX_PENDING` | 64 | 正在执行和排队的写请求总数，须大于或等于并发数 |

达到接收上限时，新写请求返回 HTTP 503 和 `Retry-After: 1`。游戏端可等待至少一秒，再使用相同的请求内容和 `request_id` 重试。队列位于进程内，服务重启后，客户端也可以用原请求重试。多个 worker 或多个服务实例各自维护队列和限额。

## 可选的向量检索服务

如有 OpenAI 兼容的向量服务，可以在 `.env` 中启用向量相似度，再重启服务。填写实际的接口根路径、模型名和对应密钥。本地服务无需密钥时可省略第三项。

```dotenv
NPC_EMBEDDING_BASE_URL=http://127.0.0.1:8001/v1
NPC_EMBEDDING_MODEL=your-embedding-model
NPC_EMBEDDING_API_KEY=your-embedding-key
```

向量检索会把当前消息和尚未缓存的记忆文本发送给上面配置的服务。向量服务不可用时，记忆查询继续使用关键词和实体匹配。
