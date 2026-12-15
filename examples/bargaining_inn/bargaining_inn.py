"""双人议价示范。python -m examples.bargaining_inn.bargaining_inn [--url URL] [--seed 123]"""
import argparse
import json
import random
import sys
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

# Probability of asking the NPC to consider ending after a chat reply.
CHAT_WRAPUP_PROBABILITY = 0.25

ROOMS = (("普通房", 2), ("舒适房", 5), ("上等房", 8))
ACTORS = {"host": ("bargain_host", "老板娘"), "guest": ("bargain_guest", "客人")}
GUESTS = (("bargain_guest", "行商老周"),
          ("bargain_guest_scholar", "书生沈青"),
          ("bargain_guest_guard", "镖师林岚"))


class BargainingInn(QMainWindow):
    received = pyqtSignal(object, str)

    def __init__(self, url, seed=None):
        super().__init__()
        self.url = url.rstrip("/")
        self.rng = random.Random(seed)
        self.actors = dict(ACTORS)
        self.player = "bargain-" + uuid4().hex
        self.minute = 0
        self.pending = None
        self.round_number = 0
        self.total = 0
        self.received.connect(self.completed)
        self.setWindowTitle("渡口旅店 · 两头议价")
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        self.status = QLabel()
        layout.addWidget(self.status)
        hint = QLabel("分别谈妥两边的铜钱价格。客人携带的酒随成交交给你。接受报价后该价格锁定。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        panels = QHBoxLayout()
        layout.addLayout(panels)
        self.panels = {}
        for side, (_, name) in self.actors.items():
            column = QVBoxLayout()
            panels.addLayout(column)
            title = QLabel(name)
            column.addWidget(title)
            history = QPlainTextEdit(readOnly=True)
            column.addWidget(history)
            entry = QLineEdit(placeholderText=f"和{name}聊聊……")
            entry.setMaxLength(4000)
            send = QPushButton("说话")
            send.clicked.connect(lambda checked=False, s=side: self.chat(s))
            entry.returnPressed.connect(lambda s=side: self.chat(s))
            column.addWidget(entry)
            column.addWidget(send)
            row = QHBoxLayout()
            column.addLayout(row)
            price = QSpinBox()
            price.setRange(1, 10)
            price.setSuffix(" 铜钱")
            price.setValue(5)
            offer = QPushButton("我付给老板娘" if side == "host" else "客人付给我")
            offer.clicked.connect(lambda checked=False, s=side: self.offer(s))
            row.addWidget(price)
            row.addWidget(offer)
            self.panels[side] = dict(title=title, history=history, entry=entry, send=send, price=price, offer=offer)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.next_button = QPushButton("下一位客人", clicked=self.new_round)
        self.retry = QPushButton("重试失败请求", clicked=self.submit)
        buttons.addWidget(self.next_button)
        buttons.addWidget(self.retry)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        debug = QCheckBox("调试视角 · 私有数值与接口记录（会剧透）")
        layout.addWidget(debug)
        self.trace = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.trace)
        debug.toggled.connect(self.trace.setVisible)
        self.trace.hide()
        self.resize(960, 670)
        self.new_round()

    def new_round(self):
        if self.pending or (self.round_number and not self.finished):
            return
        previous = self.actors["guest"] if self.round_number else None
        self.actors["guest"] = self.rng.choice([guest for guest in GUESTS if guest != previous])
        self.round_number += 1
        for side, (_, name) in self.actors.items():
            self.panels[side]["title"].setText(name)
            self.panels[side]["entry"].setPlaceholderText(f"和{name}聊聊……")
        self.costs = {name: base + self.rng.randint(-1, 1) for name, base in ROOMS}
        self.room, base = self.rng.choice(ROOMS)
        self.cost = self.costs[self.room]
        self.budget = self.rng.randint(max(1, base - 1), min(10, base + 3))
        self.wine = self.rng.choice((None, (1, 1), (5, 3), (12, 6)))
        self.wine_value = self.wine[1] if self.wine else 0
        self.accepted = {"host": None, "guest": None}
        self.refusals = {"host": 0, "guest": 0}
        self.finished = False
        self.trace.clear()
        self.trace.appendPlainText(json.dumps(dict(
            player_id=self.player, character_id=self.actors["guest"][0], costs=self.costs, room=self.room,
            guest_budget=self.budget, wine=self.wine), ensure_ascii=False))
        for panel in self.panels.values():
            panel["history"].clear()
            panel["entry"].clear()
        luggage = "携带一瓶酒，愿意随成交交给你。" if self.wine else "没有携带抵价物。"
        self.say("guest", f"{self.actors['guest'][1]}来投宿，想住{self.room}，{luggage}")
        self.say("host", f"你来替一位客人询问{self.room}的价格。")
        self.record_event("host",
                   f"本轮客人要{self.room}。你的私有实际成本表为{self.costs}铜钱。"
                   "成本固定，你希望成交价尽量高，不能接受低于对应成本的价格。"
                   "对方的预算、携带物及转售价你都不知道。成本可在议价中酌情透露。"
                   "你与玩家约定的价格只包含玩家付给你的铜钱。",
                   self.setup_guest)

    def setup_guest(self, _):
        luggage = "你带着一瓶酒，成交时连同铜钱一起交给玩家。" if self.wine else "你没有抵价物。"
        self.record_event("guest",
                   f"你想住{self.room}。你的私有固定铜钱预算为{self.budget}。"
                   f"{luggage}你希望尽量少付铜钱，不能支付超过预算的金额。"
                   "你不知道老板娘的成本和玩家与她谈的价格。预算可在议价中酌情透露。",
                   self.setup_lead)

    def setup_lead(self, _):
        if not self.wine:
            return
        age, value = self.wine
        self.post("guest", "chat/lead", dict(
            **self.chat_fields(), key="wine-year",
            memory_event="你持有了一瓶酒。",
            event="你随身带着一瓶酒，可以随成交一起交给玩家。",
            clue=f"这瓶酒陈酿{age}年，真实可兑现价值为{value}铜钱。",
            disclose_when="玩家明确问这瓶酒的年份、酒龄或陈酿了多少年时，才告诉他年份和真实价值。只问价格或泛泛问酒时不透露数值。",
            willingness=1), lambda result: None)

    def controls(self, failed=False):
        ready = self.pending is None and not self.finished
        for side, panel in self.panels.items():
            for key in ("entry", "send", "price", "offer"):
                panel[key].setEnabled(ready and self.accepted[side] is None)
        self.next_button.setEnabled(self.pending is None and self.finished)
        self.retry.setVisible(failed)
        self.retry.setEnabled(failed)
        deals = " ｜ ".join(
            f"{name}：已同意 {self.accepted[side]} 文" if self.accepted[side] is not None
            else f"{name}：拒绝 {self.refusals[side]} 次"
            for side, (_, name) in self.actors.items())
        self.status.setText(f"第 {self.round_number} 位 · {self.room} ｜ 累计收益 {self.total} 文\n{deals}")

    def say(self, side, text):
        self.panels[side]["history"].appendPlainText(text)

    def chat_fields(self):
        self.minute += 1
        return dict(scene_id="bargaining", game_minute=self.minute)

    def record_event(self, side, text, callback):
        context = (f"第{self.round_number}轮，客人{self.actors['guest'][1]}。"
                   "本轮房型、预算、成本和携带物以本轮通知为准，旧报价不适用；保留以往交往记忆。")
        self.post(side, "chat/idle", dict(**self.chat_fields(), key="negotiation", event=context + text), callback)

    def chat(self, side):
        if self.pending or self.finished or self.accepted[side] is not None:
            return
        entry = self.panels[side]["entry"]
        text = entry.text().strip()
        if not text:
            return
        def answered(result):
            self.say(side, f"你：{text}\n{self.actors[side][1]}：{result['reply']}")
            entry.clear()
            self.consider_chat_ending(side)
        self.post(side, "chat/message", dict(**self.chat_fields(), message=text), answered)

    def consider_chat_ending(self, side):
        roll = self.rng.random()
        triggered = roll < CHAT_WRAPUP_PROBABILITY
        self.trace.appendPlainText(
            f"{self.actors[side][1]}聊天后结束判定：随机值 {roll:.3f}，"
            f"触发概率 {CHAT_WRAPUP_PROBABILITY:.0%}，触发={triggered}")
        if triggered:
            self.post(side, "chat/wrapup", dict(
                **self.chat_fields(), mode="optional",
                reason="本次交谈后，你可以重新考虑是否继续本轮议价。"
                "请结合对话内容、谈判进展和自己的耐心，自行决定继续交流还是结束谈判。"),
                lambda result: self.wrapped(side, result))

    def offer(self, side):
        if self.pending or self.finished or self.accepted[side] is not None:
            return
        price = self.panels[side]["price"].value()
        request_id = uuid4().hex
        terms = f"玩家付给你{price}铜钱。" if side == "host" else (
            f"你付给玩家{price}铜钱，" + ("并把随身的酒交给玩家。" if self.wine else "无其他支付。"))
        self.post(side, "behavior/choose", dict(
            scene_id="bargaining", description=f"本轮房型{self.room}，玩家正式出价。{terms}"
            "请结合你的私有成本或预算、谈话和议价目标决定接受或拒绝。接受则锁定本方价格，双方接受才成交。",
            options=[dict(key=1, description="接受本次报价"), dict(key=2, description="拒绝本次报价")]),
            lambda result: self.decided(side, price, request_id, result), request_id)

    def decided(self, side, price, request_id, result):
        accepted = result["option_key"] == 1
        # Fixed budgets and costs are game rules. Keep both choices visible to
        # the agent, and log violations so its reasoning can be evaluated.
        invalid = accepted and (price < self.cost if side == "host" else price > self.budget)
        if invalid:
            self.trace.appendPlainText("规则冲突：NPC选择接受，但违反固定成本/预算。本次按拒绝执行。")
            accepted = False
        if accepted:
            self.accepted[side] = price
        else:
            self.refusals[side] += 1
        self.say(side, f"出价 {price} 铜钱 → " + ("接受，价格已锁定。" if accepted else "拒绝。"))
        feedback = f"本次报价{price}铜钱，实际执行为" + ("接受并锁定，等待双方确认。" if accepted else
                     f"拒绝，累计拒绝{self.refusals[side]}次。")
        if invalid:
            feedback += "你原本选择接受，但游戏发现违反你的固定成本或预算，已阻止执行。"
        self.post(side, "behavior/feedback", dict(feedback=feedback),
                  lambda _: self.after_offer(side, accepted), request_id)

    def after_offer(self, side, accepted):
        if accepted:
            if all(value is not None for value in self.accepted.values()):
                self.settle()
            return
        count = self.refusals[side]
        if count < 2:
            return
        self.post(side, "chat/wrapup", dict(
            **self.chat_fields(), mode="required" if count >= 3 else "optional",
            reason=f"你已拒绝玩家报价{count}次。" + (
                "本轮谈判必须结束，请告别。" if count >= 3 else "你可以选择结束本轮谈判，也可以再给玩家一次出价机会。")),
            lambda result: self.wrapped(side, result))

    def wrapped(self, side, result):
        if result.get("reply"):
            self.say(side, f"{self.actors[side][1]}：{result['reply']}")
        if result["end_dialogue"]:
            self.end_round(False, f"{self.actors[side][1]}结束了谈判，本轮未成交，收益为 0。")
        else:
            self.say(side, "对方愿意继续谈。")

    def settle(self):
        gain = self.accepted["guest"] + self.wine_value - self.accepted["host"]
        text = (f"交易成立：客人付 {self.accepted['guest']} 文，酒兑现 {self.wine_value} 文，"
                f"支付老板娘 {self.accepted['host']} 文。本轮收益 {gain:+d} 文。")
        self.end_round(True, text)

    def end_round(self, success, text):
        if self.finished or self.pending:
            return
        # Notify each NPC of only the part of the settlement they can observe.
        host = (f"交易成立，玩家付给你{self.accepted['host']}铜钱，你交付{self.room}。" if success
                else "本轮交易取消，先前接受的报价作废，未收钱也未交房。")
        guest = (f"交易成立，你支付{self.accepted['guest']}铜钱" +
                 ("和随身的酒" if self.wine else "") + f"，获得{self.room}。"
                 if success else "本轮交易取消，先前接受的报价作废，你没有支付铜钱或物品。")
        if self.wine and not success:
            guest += "谈判结束后，你自己喝掉了带来的酒。"
        def complete(_):
            if success:
                self.total += self.accepted["guest"] + self.wine_value - self.accepted["host"]
            self.finished = True
            for side in self.actors:
                self.say(side, text)
        def update_memories(_):
            self.post("host", "evolution/compress", {}, lambda _:
                      self.post("guest", "evolution/compress", {}, complete))
        def finish_guest(_):
            if self.wine:
                self.post("guest", "chat/lead/remove", dict(
                    **self.chat_fields(), key="wine-year", memory_event="你不再持有这瓶酒。"),
                    lambda _: self.record_event("guest", guest, update_memories))
            else:
                self.record_event("guest", guest, update_memories)
        self.record_event("host", host, finish_guest)

    def post(self, side, path, fields, callback, request_id=None):
        payload = dict(player_id=self.player, character_id=self.actors[side][0],
                       request_id=request_id or uuid4().hex, **fields)
        self.pending = (side, path, payload, callback)
        self.submit()

    def submit(self):
        if self.pending is None:
            return
        side, path, payload, _ = self.pending
        self.controls()
        self.message.setText(f"等待{self.actors[side][1]}回应……")
        def request():
            try:
                opener = (build_opener(ProxyHandler({})) if urlsplit(self.url).hostname in
                          ("127.0.0.1", "localhost", "::1") else build_opener())
                req = Request(self.url + "/npc/" + path, json.dumps(payload).encode(),
                              {"Content-Type": "application/json"})
                with opener.open(req, timeout=120) as response:
                    result = json.load(response)
                if not isinstance(result, dict):
                    raise ValueError("后端返回格式错误")
                if path == "behavior/choose" and (
                        type(result.get("option_key")) is not int or result["option_key"] not in (1, 2)):
                    raise ValueError("后端返回无效选项")
                self.received.emit(result, "")
            except HTTPError as exc:
                self.received.emit(None, f"{exc}: {exc.read(512).decode('utf8', 'replace')}")
            except (OSError, ValueError) as exc:
                self.received.emit(None, str(exc))
        Thread(target=request, daemon=True).start()

    def completed(self, data, error):
        side, path, payload, callback = self.pending
        if error:
            self.message.setText(f"请求失败，点击重试继续本轮。{error}")
            self.controls(failed=True)
            return
        self.trace.appendPlainText(f"{self.actors[side][1]} / {path}\n"
                                   f"{json.dumps(payload, ensure_ascii=False)}\n"
                                   f"{json.dumps(data, ensure_ascii=False)}\n")
        self.pending = None
        self.message.clear()
        callback(data)
        if self.pending is None:
            self.controls()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--seed", type=int, help="固定随机种子，复现成本、客人预算与酒")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    window = BargainingInn(args.url, args.seed)
    window.show()
    sys.exit(app.exec_())

