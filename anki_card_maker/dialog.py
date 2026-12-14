from dataclasses import dataclass
from pathlib import Path
import tempfile
from threading import Event
from uuid import uuid4

from aqt import dialogs, mw
from aqt.operations import CollectionOp
from aqt.qt import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTextEdit, QTimer, Qt, QVBoxLayout,
)
from aqt.sound import av_player
from aqt.utils import showWarning, tooltip

from .chatgpt import ChatGPT
from .collection import add_card, audio_to_repair, duplicate_labels, duplicates, example_audio_source, repair_audio
from .draft import Example, UserError, Vocabulary
from .runtime import synthesize

KEYS = ("word", "example")
LABELS = {"word": "词头", "example": "例句"}
LAST_DECK = "anki_card_maker_last_deck"


def describe(error):
    return str(error) if isinstance(error, UserError) else f"操作失败（{type(error).__name__}），请重试。"


def addon_config():
    return dict(mw.addonManager.getConfig(__name__) or {})


def button(text, action, layout):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    widget.clicked.connect(action)
    layout.addWidget(widget)
    return widget


@dataclass
class Audio:
    source: tuple[str, str | None] | tuple[str, None, str]
    data: bytes | None = None
    error: str = ""


class MakerDialog(QDialog):
    def __init__(self, parent, closed):
        super().__init__(parent)
        self.setWindowTitle("例句制卡")
        self.resize(675, 660)
        self.closed_callback = closed
        self.col = mw.col
        self.config = addon_config()
        self.chat = ChatGPT(self.config)
        self.cancel = Event()
        self.active = True
        self.auth_busy = False
        self.signing_in = False
        self.can_list_models = False
        self.loading_models = False
        self.generating = False
        self.saving = False
        self.preview = False
        self.preview_target = ""
        self.resetting = False
        self.example = None
        self.audio = {}
        self.pending = {}
        self.preview_dir = tempfile.TemporaryDirectory(prefix="anki-vocab-preview-")
        self.played_audio = False

        root = QVBoxLayout(self)
        account_row = QHBoxLayout()
        self.account = QLabel()
        self.account.setTextFormat(Qt.TextFormat.PlainText)
        account_row.addWidget(self.account, 1)
        self.login_button = button("登录 ChatGPT", self.toggle_login, account_row)
        self.logout_button = button("退出", self.logout, account_row)
        root.addLayout(account_row)

        form = QFormLayout()
        model_row = QHBoxLayout()
        self.model_picker = QComboBox()
        self.model_picker.addItem("自动选择")
        model_row.addWidget(self.model_picker, 1)
        self.refresh_models_button = button("刷新", self.refresh_models, model_row)
        form.addRow("GPT 模型", model_row)
        root.addLayout(form)

        root.addWidget(QLabel("英文例句"))
        self.sentence = QTextEdit()
        self.sentence.setAcceptRichText(False)
        self.sentence.setPlaceholderText("粘贴例句，并选中想学习的词或短语")
        self.sentence.setFixedHeight(90)
        self.sentence.textChanged.connect(self.sentence_changed)
        root.addWidget(self.sentence)

        target_row = QHBoxLayout()
        self.mark_button = button("标记所选目标", self.mark_target, target_row)
        self.target = QLabel()
        self.target.setTextFormat(Qt.TextFormat.PlainText)
        target_row.addWidget(self.target, 1)
        self.generate_button = button("生成卡片", self.generate, target_row)
        root.addLayout(target_row)

        form = QFormLayout()
        self.deck = QComboBox()
        self._load_decks()
        form.addRow("牌组", self.deck)
        self.front = QLabel()
        self.front.setTextFormat(Qt.TextFormat.RichText)
        self.front.setWordWrap(True)
        form.addRow("正面", self.front)
        self.word = QLineEdit()
        self.ipa = QLineEdit()
        self.ipa.setMaxLength(256)
        self.pos = QLineEdit()
        self.meaning = QLineEdit()
        self.translation = QLineEdit()
        self.origin = QTextEdit()
        self.origin.setAcceptRichText(False)
        self.origin.setPlaceholderText("词根、历史来源或词义演变")
        self.origin.setFixedHeight(68)
        self.word.textChanged.connect(self.audio_changed)
        self.pos.textChanged.connect(self.audio_changed)
        for label, field in (
            ("词头", self.word), ("音标（美式 IPA）", self.ipa), ("词性", self.pos),
            ("释义", self.meaning), ("例句译文", self.translation), ("单词来源", self.origin),
        ):
            form.addRow(label, field)

        self.audio_labels = {}
        self.audio_buttons = {}
        self.retry_buttons = {}
        for key in KEYS:
            row = QHBoxLayout()
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            row.addWidget(label, 1)
            self.audio_labels[key] = label
            self.audio_buttons[key] = button("试听", lambda checked=False, k=key: self.play(k), row)
            self.retry_buttons[key] = button("重试", lambda checked=False, k=key: self.retry(k), row)
            form.addRow(f"{LABELS[key]}音频", row)
        root.addLayout(form)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        root.addStretch()
        actions = QHBoxLayout()
        actions.addStretch()
        button("关闭", self.reject, actions)
        self.save_button = button("保存到 Anki", self.save, actions)
        root.addLayout(actions)

        self.audio_timer = QTimer(self)
        self.audio_timer.setSingleShot(True)
        self.audio_timer.setInterval(350)
        self.audio_timer.timeout.connect(self.start_audio)
        self.update_controls()
        self.sentence.setFocus()
        self.refresh_models()

    def _load_decks(self):
        last = mw.pm.profile.get(LAST_DECK)
        for row in self.col.decks.all_names_and_ids(skip_empty_default=False, include_filtered=False):
            self.deck.addItem(row.name, row.id)
        index = self.deck.findData(last)
        if index >= 0:
            self.deck.setCurrentIndex(index)
        else:
            current = self.deck.findData(self.col.decks.current()["id"])
            if current >= 0:
                self.deck.setCurrentIndex(current)

    def usable(self):
        return self.active and mw.col is self.col

    def update_controls(self):
        try:
            account = self.chat.status()
        except UserError as error:
            account = ""
            self.status.setText(str(error))
        self.account.setText(f"ChatGPT · {account}" if account else "ChatGPT · 未连接订阅")
        self.login_button.setText("取消登录" if self.signing_in else ("重新授权" if account else "登录 ChatGPT"))
        chat_busy = self.generating or self.auth_busy or self.loading_models or self.saving
        self.login_button.setEnabled(self.signing_in or not chat_busy)
        self.logout_button.setEnabled(not chat_busy)
        self.logout_button.setVisible(bool(account))
        self.model_picker.setEnabled(self.can_list_models and not chat_busy)
        self.refresh_models_button.setEnabled(self.can_list_models and not chat_busy)
        self.refresh_models_button.setText("加载中…" if self.loading_models else "刷新")
        self.generate_button.setEnabled(not chat_busy)
        self.generate_button.setText("生成中…" if self.generating else ("重新生成" if self.preview else "生成卡片"))
        self.mark_button.setEnabled(not self.saving)
        self.sentence.setReadOnly(self.saving)
        self.deck.setEnabled(not self.saving)
        for edit in (self.word, self.ipa, self.pos, self.meaning, self.translation, self.origin):
            edit.setEnabled(self.preview and not self.saving and not self.generating)
        self.target.setText(self.example.target if self.example else "尚未标记")
        self.front.setText(self.example.html if self.example else "")
        busy_audio = False
        for key in KEYS:
            source = self.source(key)
            result = self.audio.get(key)
            matching = result if result and source == result.source else None
            pending = bool(source and not matching)
            busy_audio |= pending
            self.audio_labels[key].setText(
                matching.error or "可试听" if matching else "生成中…" if pending else "待生成"
            )
            self.audio_buttons[key].setEnabled(bool(matching and matching.data))
            self.retry_buttons[key].setEnabled(bool(matching and matching.error) and not self.saving)
        self.save_button.setEnabled(self.current_preview() and not (self.saving or self.generating or busy_audio))

    def toggle_login(self):
        if self.signing_in:
            self.cancel.set()
            self.status.setText("正在取消登录…")
            return
        try:
            saved = self.chat.saved_account()
        except UserError as error:
            self.status.setText(str(error))
            return
        new_account = False
        if saved:
            choices = QMessageBox(self)
            choices.setWindowTitle("登录 ChatGPT")
            choices.setTextFormat(Qt.TextFormat.PlainText)
            choices.setText(f"上次使用 {saved}。")
            use_saved = choices.addButton("继续使用", QMessageBox.ButtonRole.AcceptRole)
            switch = choices.addButton("使用其他账号", QMessageBox.ButtonRole.ActionRole)
            choices.addButton(QMessageBox.StandardButton.Cancel)
            choices.exec()
            new_account = choices.clickedButton() == switch
            if not new_account and choices.clickedButton() != use_saved:
                return
        self.cancel = Event()
        self.auth_busy = self.signing_in = True
        self.status.setText("正在检查本地登录组件。浏览器打开后，请登录并授权使用 ChatGPT 订阅额度。")
        self.update_controls()
        mw.taskman.run_in_background(
            lambda: self.chat.sign_in(self.cancel, new_account), self.auth_finished, uses_collection=False,
        )

    def logout(self):
        self.auth_busy = True
        self.update_controls()
        mw.taskman.run_in_background(self.chat.sign_out, self.auth_finished, uses_collection=False)

    def auth_finished(self, future):
        if not self.usable():
            return
        was_signing_in = self.signing_in
        self.signing_in = self.auth_busy = False
        try:
            confirmed = future.result()
            if was_signing_in:
                message = "已连接 ChatGPT 订阅。"
            elif confirmed:
                message = "已退出 ChatGPT。"
            else:
                message = "已清除本地登录，远端撤销未确认。可到 ChatGPT 设置断开连接。"
        except Exception as error:
            message = describe(error)
        self.status.setText(message)
        self.refresh_models()

    def refresh_models(self):
        if not self.usable() or self.loading_models:
            return
        try:
            self.can_list_models = self.chat.has_subscription()
        except UserError as error:
            self.can_list_models = False
            self.status.setText(str(error))
        if not self.can_list_models:
            self.model_picker.clear()
            self.model_picker.addItem("自动选择")
            self.update_controls()
            return
        if self.status.text().startswith("无法加载模型列表"):
            self.status.clear()
        self.loading_models = True
        self.update_controls()
        mw.taskman.run_in_background(
            self.chat.list_models, self.models_loaded, uses_collection=False,
        )

    def models_loaded(self, future):
        if not self.usable():
            return
        self.loading_models = False
        try:
            models = future.result()
        except Exception as error:
            self.status.setText(f"无法加载模型列表。{describe(error)}")
        else:
            selected = self.model_picker.currentData()
            self.model_picker.clear()
            self.model_picker.addItem("自动选择")
            for model in models:
                self.model_picker.addItem(model.display_name, model.slug)
            index = self.model_picker.findData(selected)
            if index >= 0:
                self.model_picker.setCurrentIndex(index)
            elif selected:
                self.status.setText("所选模型已不可用，已切回自动选择。")
        self.update_controls()

    def sentence_changed(self):
        if not self.resetting:
            self.example = None
            self.audio_changed()

    def mark_target(self):
        cursor = self.sentence.textCursor()
        try:
            self.example = Example.from_qt_selection(
                self.sentence.toPlainText(), cursor.selectionStart(), cursor.selectionEnd(),
            )
        except UserError as error:
            self.status.setText(str(error))
            return
        if self.preview and not self.current_preview():
            self.status.setText("目标已更改，请重新生成词义和译文。")
        else:
            self.status.clear()
        self.audio_changed()

    def generate(self):
        if not self.example:
            self.mark_target()
        example = self.example
        if not example:
            return
        if self.preview and QMessageBox.question(
            self, "重新生成", "用 GPT 的新结果替换当前预览里的文字？",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.generating = True
        model = self.model_picker.currentData()
        self.status.setText("正在生成词义和译文…")
        self.update_controls()
        mw.taskman.run_in_background(
            lambda: self.chat.generate(example, model), lambda future: self.generated(example, future),
            uses_collection=False,
        )

    def generated(self, example, future):
        if not self.usable():
            return
        self.generating = False
        try:
            result = future.result()
        except Exception as error:
            self.status.setText(describe(error))
        else:
            if example == self.example:
                self.resetting = True
                for edit, value in (
                    (self.word, result.word), (self.ipa, result.ipa), (self.pos, result.part_of_speech),
                    (self.meaning, result.meaning), (self.translation, result.translation),
                ):
                    edit.setText(value)
                self.origin.setPlainText(result.origin)
                self.resetting = False
                self.preview = True
                self.preview_target = example.target.casefold()
                self.status.clear()
                self.audio_changed()
            else:
                self.status.setText("例句或目标已改动。请按当前内容重新生成。")
        self.update_controls()

    def source(self, key):
        if not self.current_preview():
            return None
        pos = self.pos.text().strip()
        if key == "example":
            return example_audio_source(self.example.html, pos)
        word = self.word.text().strip()
        return (word, pos) if word else None

    def current_preview(self):
        return bool(self.preview and self.example and self.example.target.casefold() == self.preview_target)

    def audio_changed(self):
        if not self.resetting:
            self.update_controls()
            if self.preview:
                self.audio_timer.start()

    def start_audio(self):
        if not self.usable():
            return
        for key in KEYS:
            source = self.source(key)
            result = self.audio.get(key)
            if not source or key in self.pending or (result and result.source == source):
                continue
            self.pending[key] = source
            mw.taskman.run_in_background(
                lambda value=source: synthesize(self.config, *value),
                lambda future, k=key, value=source: self.audio_finished(k, value, future),
                uses_collection=False,
            )
        self.update_controls()

    def audio_finished(self, key, source, future):
        if not self.usable():
            return
        self.pending.pop(key, None)
        if self.source(key) == source:
            try:
                self.audio[key] = Audio(source, data=future.result())
            except Exception as error:
                self.audio[key] = Audio(source, error=describe(error))
        self.start_audio()

    def retry(self, key):
        self.audio.pop(key, None)
        self.start_audio()

    def play(self, key):
        result = self.audio.get(key)
        if not result or not result.data or result.source != self.source(key):
            return
        try:
            file = Path(self.preview_dir.name) / f"{uuid4().hex}.mp3"
            file.write_bytes(result.data)
            av_player.play_file(str(file))
            self.played_audio = True
        except Exception as error:
            self.status.setText(describe(error))

    def confirm_duplicate(self, note_ids):
        if not note_ids:
            return True
        choices = QMessageBox(self)
        choices.setWindowTitle("已存在相同例句")
        decks = "、".join(duplicate_labels(self.col, note_ids))
        choices.setTextFormat(Qt.TextFormat.PlainText)
        choices.setText(f"同一句的同一处目标已有卡片。\n牌组：{decks}")
        open_existing = choices.addButton("打开已有卡", QMessageBox.ButtonRole.ActionRole)
        add_anyway = choices.addButton("继续新增", QMessageBox.ButtonRole.AcceptRole)
        choices.addButton(QMessageBox.StandardButton.Cancel)
        choices.exec()
        if choices.clickedButton() == open_existing:
            browser = dialogs.open("Browser", mw)
            browser.search_for("nid:" + ",".join(map(str, note_ids)))
            browser.raise_()
        return choices.clickedButton() == add_anyway

    def save(self):
        if not self.usable() or not self.current_preview() or self.saving:
            return
        try:
            vocab = Vocabulary(
                word=self.word.text().strip(),
                part_of_speech=self.pos.text().strip(),
                meaning=self.meaning.text().strip(),
                translation=self.translation.text().strip(),
                ipa=self.ipa.text().strip(),
                origin=self.origin.toPlainText().strip(),
            ).validate()
            deck_id = self.deck.currentData()
            if deck_id is None:
                raise UserError("请选择目标牌组。")
            example = self.example
            audio = {key: result.data for key, result in self.audio.items()
                     if result.data and result.source == self.source(key)}
            if len(audio) < 2 and QMessageBox.question(
                self, "音频未齐", "要保存文字和已生成的音频吗？",
            ) != QMessageBox.StandardButton.Yes:
                return
            existing = duplicates(self.col, example)
            if not self.confirm_duplicate(existing):
                return
        except Exception as error:
            self.status.setText(describe(error))
            return

        self.saving = True
        self.status.setText("正在保存…")
        self.update_controls()

        def write(col):
            if set(duplicates(col, example)) - set(existing):
                raise UserError("刚有另一张相同的卡加入收藏，请再次保存并确认。")
            return add_card(col, deck_id, example, vocab, audio)

        CollectionOp(parent=self, op=write).success(
            lambda changes: self.saved(deck_id)
        ).failure(self.save_failed).run_in_background()

    def saved(self, deck_id):
        if not self.usable():
            return
        self.saving = self.preview = False
        self.preview_target = ""
        mw.pm.profile[LAST_DECK] = deck_id
        self.resetting = True
        self.example = None
        self.audio.clear()
        for edit in (self.sentence, self.word, self.ipa, self.pos, self.meaning, self.translation, self.origin):
            edit.clear()
        self.resetting = False
        self.status.setText("已保存。可以录入下一条例句。")
        self.update_controls()
        self.sentence.setFocus()

    def save_failed(self, error):
        if self.usable():
            self.saving = False
            self.status.setText(describe(error))
            self.update_controls()

    def reject(self):
        if self.saving:
            return
        if self.sentence.toPlainText().strip() or self.preview:
            if QMessageBox.question(
                self, "关闭例句制卡", "这条草稿还没有保存。确定丢弃并关闭？",
            ) != QMessageBox.StandardButton.Yes:
                return
        self.dispose()

    def dispose(self):
        if not self.active:
            return
        self.active = False
        self.cancel.set()
        self.audio_timer.stop()
        if self.played_audio:
            av_player.stop_and_clear_queue()
        self.preview_dir.cleanup()
        super().reject()
        self.closed_callback()


def add_browser_menu(browser):
    def supplement():
        selected = browser.selected_notes()
        if len(selected) != 1:
            showWarning("请在浏览器里选中一张例句制卡笔记。", parent=browser)
            return
        col = mw.col
        nid = selected[0]
        try:
            sources = audio_to_repair(col.get_note(nid))
            if not sources:
                tooltip("当前卡片的音频已齐全。", parent=browser)
                return
        except Exception as error:
            showWarning(describe(error), parent=browser)
            return
        config = addon_config()

        def synthesize_missing():
            audio, errors = {}, []
            for key, source in sources.items():
                try:
                    audio[key] = synthesize(config, *source)
                except Exception as error:
                    errors.append(f"{LABELS[key]}：{describe(error)}")
            return audio, errors

        def generated(future):
            if mw.col is not col:
                return
            audio, errors = future.result()
            if not audio:
                showWarning("\n".join(errors), parent=mw)
                return

            def done(_):
                if errors:
                    showWarning("已补齐成功生成的部分。\n" + "\n".join(errors), parent=mw)
                else:
                    tooltip("已补齐音频。", parent=mw)

            CollectionOp(parent=mw, op=lambda db: repair_audio(db, nid, sources, audio)).success(
                done
            ).failure(lambda error: showWarning(describe(error), parent=mw)).run_in_background()

        tooltip("正在生成缺失的音频…", parent=browser)
        mw.taskman.run_in_background(synthesize_missing, generated, uses_collection=False)

    browser.form.menuEdit.addAction("例句制卡：补齐所选卡片音频", supplement)
