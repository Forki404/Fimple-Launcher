from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


def register(api) -> None:
    api.log("Hello Plugin загружен")

    def say_hello() -> None:
        clicks = int(api.get_setting("clicks", 0)) + 1
        api.set_setting("clicks", clicks)
        api.notify(f"Привет из плагина! Нажатий: {clicks}")

    api.register_home_action(
        "Привет от плагина",
        say_hello,
        tooltip="Пример действия, добавленного плагином",
        icon="puzzle",
    )

    def build_settings_panel() -> QWidget:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(QLabel(
            "Этот раздел добавлен плагином через api.register_settings_section()."))
        button = QPushButton("Показать уведомление")
        button.clicked.connect(say_hello)
        lay.addWidget(button)
        return panel

    api.register_settings_section("Hello Plugin", build_settings_panel)

    def on_instance_launched(payload) -> None:
        api.log(f"Запущен инстанс: {payload.get('id')}")

    api.on("instance_launched", on_instance_launched)
