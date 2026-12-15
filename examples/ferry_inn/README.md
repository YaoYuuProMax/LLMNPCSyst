# 渡口最后一间房

玩家在三个夜晚和渡口客栈的老板对话，围绕谁能住进最后一间房触发 NPC 行为，并把实际结果回传后端。第二晚结束时可以选择让 NPC 总结经验。

按[部署指南](../../document/DEPLOYMENT.md)以 `game1` 配置启动 NPC 后端，在当前 Python 环境安装 PyQt5，然后从仓库根目录启动客户端。

```powershell
python -m pip install PyQt5
python -m examples.ferry_inn.ferry_inn
```

客户端默认连接 `http://127.0.0.1:8000`，可以用 `--url` 更换地址。场景 ID 为 `tavern`，角色 ID 为 `innkeeper`。
