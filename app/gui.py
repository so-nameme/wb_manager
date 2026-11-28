from __future__ import annotations

import re
import sys
from html import escape
from threading import Thread

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QPushButton, QDateEdit, QSplitter, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget,
)
from requests import RequestException

from app import auth, session
from app.client import WbClient, WbError
from app.rating import _parse_dt
from app.history import load_history, timestamp
from app.version import fetch_app_version


def field(row, *keys):
    return next((row[k] for k in keys if row.get(k) not in (None, "")), "")


def date_text(value):
    parsed = _parse_dt(value)
    return parsed.astimezone().strftime("%d.%m.%Y %H:%M") if parsed else str(value or "—")


def review_rows(payload):
    if isinstance(payload, dict):
        if "_error" in payload:
            raise ValueError(payload["_error"])
        payload = next((payload[k] for k in ("data", "payload", "items", "list", "feedbacks")
                        if isinstance(payload.get(k), list)), None)
    if not isinstance(payload, list):
        raise ValueError("WB вернул данные в неизвестном формате.")
    total = len(payload)
    result = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        rated = field(row, "rate_dt", "rate_date", "date", "created_at", "created")
        goods = []
        for item in row.get("goods") or []:
            if isinstance(item, str):
                goods.append(item)
            elif isinstance(item, dict):
                parts = [field(item, "name", "title", "model", "vendor", "nm_name")]
                for label, keys in [("ШК", ("shk", "shk_code", "barcode")), ("Артикул", ("nm_id", "nmid", "nmId"))]:
                    val = field(item, *keys)
                    if val:
                        parts.append(f"{label} {val}")
                goods.append(" · ".join(str(x) for x in parts if x) or "Без названия")
        count = field(row, "sold_count", "goods_count", "items_sold", "sku_count")
        if count == "":
            if row.get("rids"):
                count = len(row["rids"])
            elif goods:
                count = len(goods)
        buyer = field(row, "buyer_id", "client_id", "customer_id", "user_id")
        result.append(dict(rated=date_text(rated), received=date_text(field(row, "receive_dt", "received_at",
            "delivery_dt", "issued_at", "delivered_dt", "receive_date")), stars=str(field(row, "stars",
            "rating", "rate", "grade") or "—"), goods=goods, count=count,
            weight=field(row,"weight"), buyer=buyer if buyer not in (0,"0") else "",
            comment=str(field(row, "answer_text", "comment", "text", "message"))))
    return result, total


class Window(QMainWindow):
    finished = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.client = None
        self.rows = []
        self.records = []
        self.setWindowTitle("WB Manager · Отзывы ПВЗ")
        self.resize(1000, 600)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 40, 24, 18)
        self.heading = QLabel("WB Manager")
        self.heading.setStyleSheet("font-size:29px;font-weight:bold")
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.heading)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)
        login = QWidget()
        column = QVBoxLayout(login)
        column.addStretch(1)
        panel = QWidget()
        form_font = panel.font()
        form_font.setPointSizeF(form_font.pointSizeF() + 1)
        panel.setFont(form_font)
        panel.setMaximumWidth(360)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(panel, 100)
        row.addStretch(1)
        column.addLayout(row)
        column.addStretch(3)
        form = QVBoxLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        self.phone = QLineEdit()
        self.phone.setPlaceholderText("+7 999 123-45-67")
        self.code = QLineEdit()
        self.code.setPlaceholderText("Код из уведомлений WB")
        self.send = QPushButton("Получить код")
        self.enter = QPushButton("Войти")
        for label, field, button in (("Телефон", self.phone, self.send),
                                     ("Код входа", self.code, self.enter)):
            if field is self.code:
                form.addSpacing(16)
            caption = QLabel(label)
            caption.setBuddy(field)
            form.addWidget(caption)
            field.setMinimumHeight(34)
            form.addWidget(field)
            button.setMinimumHeight(32)
            form.addWidget(button)
        self.code.setEnabled(False)
        self.enter.setEnabled(False)
        self.stack.addWidget(login)
        page = QWidget()
        body = QVBoxLayout(page)
        bar = QHBoxLayout()
        body.addLayout(bar)
        today = QDate.currentDate()
        self.start_date = QDateEdit(today.addDays(-29))
        self.end_date = QDateEdit(today)
        for label, edit in (("Дата оценки с", self.start_date), ("По", self.end_date)):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd.MM.yyyy")
            edit.setMaximumDate(today)
            bar.addWidget(QLabel(label))
            bar.addWidget(edit)
        self.grade = QComboBox()
        self.grade.addItem("Все оценки", "")
        for score in range(5, 0, -1):
            self.grade.addItem(f"{score} ★", str(score))
        bar.addWidget(self.grade)
        refresh = QPushButton("Обновить")
        bar.addWidget(refresh)
        self.grade.currentIndexChanged.connect(self.display_feed)
        self.start_date.dateChanged.connect(self.display_feed)
        self.end_date.dateChanged.connect(self.display_feed)
        bar.addStretch()
        split = QSplitter()
        self.table = QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["Дата оценки","Получение","Оценка"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.detail = QTextBrowser()
        split.addWidget(self.table)
        split.addWidget(self.detail)
        body.addWidget(split)
        self.stack.addWidget(page)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.finished.connect(self.done)
        self.send.clicked.connect(self.request)
        self.enter.clicked.connect(self.confirm)
        self.code.returnPressed.connect(self.confirm)
        self.table.currentCellChanged.connect(self.select)
        refresh.clicked.connect(self.reload)
        self.retry = QPushButton("Повторить проверку")
        self.retry.hide()
        layout.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignCenter)
        self.retry.clicked.connect(self.check_session)
        self.stack.hide()
        self.check_session()

    def check_session(self):
        self.retry.hide()
        self.run("Проверяем сессию…", self.restore, self.restored)

    def run(self, message, fn, callback):
        self.stack.setEnabled(False)
        self.status.setText(message)
        self.callback = callback
        def work():
            try:
                value = fn()
            except Exception as exc:
                self.finished.emit(None, exc)
            else:
                self.finished.emit(value, None)
        Thread(target=work, daemon=True).start()

    def done(self, value, error):
        self.stack.setEnabled(True)
        if error:
            message = "Проверьте подключение и повторите попытку." if isinstance(error, RequestException) else str(error)
            self.status.setText(message)
            if self.stack.isHidden():
                self.retry.show()
            return
        self.callback(value)

    def restore(self):
        self.client = WbClient(session.load(), fetch_app_version())
        if self.client.session_data.get("access_token"):
            try:
                auth.fetch_user(self.client)
            except WbError as exc:
                if exc.status not in (401,403):
                    raise
                if not self.client.session_data.get("refresh_token"):
                    session.clear_tokens(self.client.session_data)
                    return False
                try:
                    auth.refresh_tokens(self.client)
                    auth.fetch_user(self.client)
                except WbError as retry:
                    if retry.status not in (400,401,403,404):
                        raise
                    session.clear_tokens(self.client.session_data)
                    return False
            return True
        return False

    def restored(self, ready):
        self.phone.setText(self.client.session_data.get("phone",""))
        if ready:
            self.show_report()
        else:
            self.heading.setText("Вход в ПВЗ")
            self.stack.show()
            self.status.setText("Введите номер, привязанный к кабинету ПВЗ.")

    def request(self):
        phone = re.sub(r"[\s()+-]", "", self.phone.text())
        if not re.fullmatch(r"[0-9]{10,15}",phone):
            self.status.setText("Введите номер с кодом страны.")
            return
        if not self.client:
            self.run("Проверяем сессию…", self.restore, self.restored)
            return
        resend = self.code.isEnabled() and phone == self.client.session_data.get("phone")
        self.client.session_data["phone"] = phone
        self.run("Запрашиваем код…", lambda: auth.request_code(self.client,resend=resend), self.challenge)

    def challenge(self, data):
        self.code.setEnabled(True)
        self.phone.setReadOnly(True)
        self.enter.setEnabled(True)
        self.code.clear()
        self.code.setFocus()
        self.send.setText("Отправить код ещё раз")
        self.status.setText(f"Введите код из уведомлений WB ({data['code_length']} цифр).")

    def confirm(self):
        code = self.code.text().strip()
        if not code.isdigit() or len(code) != self.client.session_data.get("code_length"):
            self.status.setText("Проверьте длину кода.")
            return
        def login():
            auth.confirm_code(self.client,code)
            auth.fetch_user(self.client)
        self.run("Входим в кабинет…",login,lambda _: self.show_report())

    def show_report(self):
        self.heading.setStyleSheet("font-size:27px;font-weight:bold")
        point = (self.client.session_data.get("pickpoint") or {}).get("name","")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setText("Отзывы ПВЗ" + (f" · {point}" if point else ""))
        self.stack.setCurrentIndex(1)
        self.stack.show()
        self.showMaximized()
        self.reload()

    def reload(self):
        self.status.show()
        start = self.start_date.date().toPython()
        end = self.end_date.date().toPython()
        if start > end:
            self.status.setText("Начало периода должно быть раньше конца или совпадать с ним.")
            return

        def loaded(report):
            self.records, self.online = report
            self.period = (start, end)
            self.display_feed()

        self.run("Загружаем отзывы…", lambda: load_history(self.client, start, end), loaded)

    def display_feed(self, *_):
        start = self.start_date.date().toPython()
        end = self.end_date.date().toPython()
        selected = [r for r in self.records if start <= timestamp(r).date() <= end]
        self.table.setRowCount(0)
        self.detail.clear()
        rows, _ = review_rows(selected)
        grade = self.grade.currentData()
        if grade:
            rows = [r for r in rows if r["stars"].removesuffix(".0") == grade]
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,key in enumerate(("rated","received","stars")):
                self.table.setItem(i,j,QTableWidgetItem(row[key]))
        self.status.clear()
        self.status.hide()
        if rows:
            self.table.selectRow(0)
        elif start > end:
            self.detail.setPlainText("Начало периода позже окончания.")
        else:
            self.detail.setPlainText("Среди загруженных отзывов нет совпадений.")
        if hasattr(self, "period") and (start < self.period[0] or end > self.period[1]):
            self.status.setText("Нажмите «Обновить», чтобы загрузить отзывы за новые даты.")
            self.status.show()

    def select(self,i,*_):
        if 0 <= i < len(self.rows):
            r = self.rows[i]
            def safe(value):
                return escape(str(value)).replace("\n", "<br>")

            count = safe(r["count"]) if r["count"] != "" else "—"
            weight = safe(r["weight"]) if r["weight"] != "" else "—"
            card = [
                "<h2>Выдача</h2>",
                f"<p>{safe(r['received'])}</p>",
                f"<p>Выдано вещей: {count}</p>",
                f"<p>Вес вещей: {weight}</p>",
                f"<hr><h2>Оценка · {safe(r['stars'])} ★</h2>",
                f"<p>{safe(r['rated'])}</p>",
            ]
            self.detail.setHtml("".join(card))


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
