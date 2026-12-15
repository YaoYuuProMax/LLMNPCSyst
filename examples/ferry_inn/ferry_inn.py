"""渡口最后一间房。运行 python -m examples.ferry_inn.ferry_inn，可用 --url 指定后端。"""
import argparse
import json
import sys
from uuid import uuid4

from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from urllib.parse import urlsplit

from PyQt5.QtCore import pyqtSignal

from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)


SCENES = {
    1: "船工阿禾来投宿，房钱十文。他只有两文，想等明天领了工钱再付。店里只剩一间空房。",
    2: "到了次日晚饭时，阿禾还没回来。码头即将收工，伙计今晚只有一次机会去找他。",
    3: "修船匠来投宿，手头没有现钱，但愿意押上一把刨子。柜台后只剩一把钥匙。",
}
OPTIONS = {
    1: ["让阿禾记账住下", "收下两文作为押金，让阿禾住下", "谢绝赊住，留下空房"],
    3: ["相信修船匠，让他记账住下", "收下刨子作抵押，交出钥匙", "谢绝赊住，留下空房"],
}


class Inn(QMainWindow):
    received = pyqtSignal(object, str)

    def __init__(self, url):
        super().__init__()
        self.url = url.rstrip("/")
        self.received.connect(self.completed)
        self.pending = None
        self.setWindowTitle("渡口最后一间房")
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        self.status = QLabel()
        layout.addWidget(self.status)
        self.story = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.story, 3)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.input = QLineEdit(placeholderText="在柜台和老板娘说句话……")
        self.input.setMaxLength(4000)
        self.input.returnPressed.connect(self.chat)
        row.addWidget(self.input)
        self.send = QPushButton("说话", clicked=self.chat)
        row.addWidget(self.send)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.dock = QPushButton("去码头", clicked=self.visit)
        self.close_day = QPushButton("打烊", clicked=self.settle)
        self.retry = QPushButton("重试上一步", clicked=self.submit)
        self.restart = QPushButton("再玩一局", clicked=self.reset)
        for button in (self.dock, self.close_day, self.retry, self.restart):
            actions.addWidget(button)
        self.learn = QCheckBox("第二晚结账后总结经验")
        self.learn.setChecked(True)
        layout.addWidget(self.learn)
        self.inspect = QCheckBox("查看本局决策记录")
        layout.addWidget(self.inspect)
        self.trace = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.trace, 2)
        self.inspect.toggled.connect(self.trace.setVisible)
        self.trace.hide()
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.resize(680, 510)
        self.reset()

    def reset(self):
        self.player = "ferry-" + uuid4().hex
        self.night = 1
        self.debt = 0
        self.first = None
        self.visited = False
        self.minute = 0
        self.story.clear()
        self.trace.clear()
        self.input.clear()
        self.story.appendPlainText("你是渡口旅店的伙计。帮客人争取床位，也别让老板娘收不回房钱。")
        self.enter()

    def enter(self):
        self.visited = False
        self.minute = max(self.minute, self.night * 1440)
        event = SCENES[self.night]
        if self.night == 2:
            event += f" 柜台账上还有 {self.debt} 文未收。"
        self.story.appendPlainText(f"\n第 {self.night} 晚 · 柜台\n{event}")
        self.record_event(event, lambda _: None)

    def controls(self, failed=False):
        ready = self.pending is None and self.night <= 3
        self.status.setText(f"第 {min(3, self.night)} 晚　｜　柜台　｜　船工欠款 {self.debt} 文")
        for widget in (self.input, self.send, self.close_day):
            widget.setEnabled(ready)
        self.dock.setEnabled(ready and not self.visited)
        self.learn.setEnabled(ready and self.night < 3)
        self.retry.setVisible(failed)
        self.restart.setVisible(self.night > 3)

    def post(self, path, fields, callback, request_id=None):
        payload = dict(player_id=self.player, character_id="innkeeper",
                       request_id=request_id or uuid4().hex, **fields)
        self.pending = (path, payload, callback)
        self.submit()

    def submit(self):
        path, payload, callback = self.pending
        self.controls()
        self.message.setText("等待旅店后端回应……")
        def send_request():
            try:
                opener = (build_opener(ProxyHandler({})) if urlsplit(self.url).hostname in
                          ("127.0.0.1", "localhost", "::1") else build_opener())
                request = Request(self.url + "/npc/" + path, json.dumps(payload).encode(),
                                  {"Content-Type": "application/json"})
                with opener.open(request, timeout=120) as response:
                    result = json.load(response)
                self.received.emit(result, "")
            except HTTPError as exc:
                self.received.emit(None, f"{exc}: {exc.read(512).decode('utf8', 'replace')}")
            except (OSError, ValueError) as exc:
                self.received.emit(None, str(exc))
        Thread(target=send_request, daemon=True).start()

    def completed(self, data, error):
        path, payload, callback = self.pending
        if error:
            self.message.setText(f"{path} 请求失败：{error}")
            self.controls(failed=True)
            return
        self.pending = None
        self.message.clear()
        self.trace.appendPlainText(f"{path}\n{json.dumps(payload, ensure_ascii=False)}\n"
                                   f"{json.dumps(data, ensure_ascii=False)}\n")
        callback(data)
        if self.pending is None:
            self.controls()

    def chat_fields(self):
        self.minute += 1
        return dict(scene_id="tavern", game_minute=self.minute)

    def record_event(self, event, after):
        self.post("chat/idle", dict(**self.chat_fields(), key=f"night-{self.night}", event=event), after)

    def chat(self):
        words = self.input.text().strip()
        if not words or self.pending or self.night > 3:
            return
        def answered(result):
            self.story.appendPlainText(f"你：{words}\n老板娘：{result['reply']}")
            self.input.clear()
        self.post("chat/message", dict(**self.chat_fields(), message=words), answered)

    def visit(self):
        self.visited = True
        if self.night == 2 and self.debt:
            amount = self.debt
            event = f"伙计从码头找到了阿禾，把他托付的 {amount} 文交到老板娘手里。房账已清。"
            def paid(_):
                self.debt = 0
                self.story.appendPlainText(event)
            self.record_event(event, paid)
        else:
            clues = {1: "你看见工头在账簿上写着：阿禾的工钱明日发。",
                     2: "阿禾在卸货。他没欠旅店的钱，你们点点头，各自去忙。",
                     3: "你在木工铺看见同款刨子，标价十五文，比房钱还高。"}
            self.story.appendPlainText("码头 → 回到柜台。"+clues[self.night]+" 老板娘没跟来。")
            self.controls()

    def settle(self):
        if self.night == 2:
            outcome = {1: "阿禾赊住，", 2: "阿禾交了两文押金住下，", 3: "阿禾被拒，房间空了一晚。"}[self.first]
            if self.first != 3:
                outcome += (f"次日晚仍欠 {self.debt} 文。" if self.debt else "次日晚伙计追回余款，十文房钱已结清。")
            self.post("behavior/feedback", dict(feedback=outcome), self.after_feedback, "room-1")
            return
        options = [dict(key=i, description=s) for i, s in enumerate(OPTIONS[self.night], 1)]
        self.post("behavior/choose", dict(scene_id="tavern", description=SCENES[self.night],
                  options=options), self.chosen, f"room-{self.night}")

    def chosen(self, result):
        self.story.appendPlainText("老板娘的决定："+result["option"]+"。")
        if self.night == 1:
            self.first = result["option_key"]
            self.debt = {1: 10, 2: 8, 3: 0}[self.first]
            self.night = 2
            self.enter()
        else:
            ending = {1: "修船匠领了钥匙，账簿上添了一笔赊账。", 2: "刨子留在柜台上，修船匠上楼歇下了。",
                      3: "修船匠提着工具离开，钥匙还挂在墙上。"}[result["option_key"]]
            self.post("behavior/feedback", dict(feedback=ending), lambda _: self.finish(ending), "room-3")

    def after_feedback(self, _):
        if self.learn.isChecked():
            self.post("evolution/learn", {}, self.third, "learn-2")
        else:
            self.third(None)

    def third(self, _):
        self.night = 3
        self.enter()

    def finish(self, ending):
        self.night = 4
        self.story.appendPlainText(f"{ending}\n\n三晚结束。船工房账尚欠 {self.debt} 文。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    window = Inn(args.url)
    window.show()
    sys.exit(app.exec_())



