# -*- coding: utf-8 -*-
"""Windows 桌面界面的日期对话框与概览导航回归测试。"""
from datetime import date, timedelta

import pytest


@pytest.fixture
def window(fresh_db, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from dcnews.gui import theme
    from dcnews.gui.app import AppContext
    from dcnews.gui.main_window import MainWindow

    app = widgets.QApplication.instance() or widgets.QApplication([])
    theme.apply_theme(app)
    window = MainWindow(AppContext())
    window.show()
    app.processEvents()
    yield window
    window.hide()
    window.shutdown()


def test_backfill_dialog_contains_only_one_visible_date_picker(window):
    from PySide6.QtCore import QDate, QTimer
    from PySide6.QtWidgets import QApplication, QDateEdit

    observed = []

    def inspect_dialog():
        dialog = QApplication.activeModalWidget()
        observed.extend(picker.text() for picker in dialog.findChildren(QDateEdit)
                        if picker.isVisible())
        dialog.accept()

    today = QDate.currentDate()
    start = today.addDays(-6)
    QTimer.singleShot(0, inspect_dialog)
    dates = window._pages["dashboard"]._choose_dates("补爬并启动", start, today,
                                                      start_only=True)
    assert observed == [start.toString("yyyy-MM-dd")]
    assert dates == (start.toString("yyyy-MM-dd"), today.toString("yyyy-MM-dd"))


def test_media_and_article_navigation(window, fresh_db):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    today = date.today()
    for i, (media, age) in enumerate((("日报", 0), ("晚报", 3), ("日报", 1),
                                     ("晚报", 14), ("晚报", 19), ("日报", 3))):
        fresh_db.insert_news({"url": f"https://example.com/media/{i}", "title": f"报道 {i}",
                              "media": media, "pub_date": (today - timedelta(days=age)).isoformat()})
    with fresh_db.get_conn() as conn:
        conn.execute("UPDATE news SET llm_decision=0 WHERE title='报道 5'")
    assert fresh_db.top_media() == [{"media": "日报", "count": 2}, {"media": "晚报", "count": 1}]
    overview = window._pages["dashboard"]
    news = window._pages["news"]
    window.resize(window.minimumSize())
    overview.refresh_all()
    QApplication.processEvents()
    overview._trend_range.setCurrentIndex(1)
    assert overview._rank_rows[0].text() == "晚报"
    QTest.mouseClick(overview._rank_rows[0], Qt.LeftButton)
    assert window._stack.currentWidget() is news
    assert news._total == 3 and news._filters()["media"] == "晚报"
    window._switch_page(0)
    QApplication.processEvents()
    table = overview._table
    article = overview._model.row_at(1)
    # 点击日期列也应打开这篇报道，而不是沿用上一次的媒体筛选。
    cell = table.visualRect(overview._model.index(1, 0))
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=cell.center())
    assert window._stack.currentWidget() is news
    assert news._current_row["id"] == article["id"]
    assert news._total == 5


def test_dashboard_first_load_and_inline_export(window, fresh_db, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog

    window.resize(window.minimumSize())
    page = window._pages["dashboard"]
    QApplication.processEvents()

    def geometry():
        QApplication.processEvents()
        return [w.geometry() for w in (page._header, page._chart, page._table, page._start_btn)]

    initial = geometry()
    page._on_cycle_started()
    assert geometry() == initial and page._table.loading
    page._table.viewport().grab()
    fresh_db.insert_news({"url": "https://example.com/1", "title": "测试稿件",
                          "pub_date": date.today().isoformat(), "media": "日报"})
    page._on_manual_done(dict(new=1, complete=1, partial=0, failed=0, cancelled=False,
                              body_deferred=0, body_failed=0))
    assert geometry() == initial and not page._table.loading
    page._export_btn.click()
    assert page._from.isVisible() and page._to.isVisible()
    assert page._from.date().daysTo(page._to.date()) == 6
    assert geometry() == initial
    dialogs = []

    def cancel_save(*args):
        dialogs.append(QApplication.activeModalWidget())
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", cancel_save)
    page._save.click()
    assert dialogs == [None] and page._from.isVisible()


def test_report_saved_without_followup_dialog(window, fresh_db, monkeypatch, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QFileDialog
    from openpyxl import load_workbook

    fresh_db.insert_news({"url": "https://example.com/report", "title": "当日稿件",
                          "pub_date": date.today().isoformat(), "media": "日报"})
    path = tmp_path / "report.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    loop = QEventLoop()
    messages = []

    def observe(text, folder):
        messages.append((text, folder))
        if folder:
            loop.quit()

    window.ctx.message.connect(observe)
    page = window._pages["dashboard"]
    page._export_btn.click()
    page._save.click()
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert messages[-1] == ("已保存 report.xlsx", str(tmp_path))
    assert window._reveal.isVisible() and QApplication.activeModalWidget() is None
    assert not page._from.isVisible()
    book = load_workbook(path)
    try:
        assert book.active["D3"].value == "当日稿件"
    finally:
        book.close()


def test_settings_folder_and_interval_controls(window, monkeypatch, tmp_path):
    from PySide6.QtCore import QPoint, QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton
    from dcnews import config
    from dcnews.gui.pages import settings

    window.ctx.settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    opened = []
    monkeypatch.setattr(settings, "open_path", lambda path: opened.append(path) or True)
    window.resize(window.minimumSize())
    window._switch_page(4)
    QApplication.processEvents()
    page = window._pages["settings"]
    row = next(btn for btn in page.findChildren(QPushButton)
               if btn.accessibleName().startswith("数据库"))
    assert row.height() >= 44
    QTest.mouseClick(row, Qt.LeftButton, pos=QPoint(20, row.height() // 2))
    QTest.mouseClick(row, Qt.LeftButton, pos=row.rect().center())
    assert opened == [config.DATA_DIR, config.DATA_DIR]
    value = page._spin.findChild(QLineEdit)
    assert value.width() >= 55
    page._spin.setValue(20)
    plus = next(btn for btn in page.findChildren(QPushButton) if btn.text() == "+")
    plus.click()
    assert page._spin.value() == window.ctx.interval_min() == 21


def test_chart_range_and_day_click_open_all_news_for_that_date(window, fresh_db):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    selected_day = (date.today() - timedelta(days=12)).isoformat()
    for index, media in enumerate(("央视网", "新闻网")):
        fresh_db.insert_news({"url": f"https://example.com/{index}", "title": f"东城稿件 {index}",
                              "media": media, "pub_date": selected_day})
    dashboard = window._pages["dashboard"]
    news = window._pages["news"]
    chart = dashboard._chart
    assert len(chart._data) == 7
    news._search.setText("旧筛选")
    dashboard._trend_range.setCurrentIndex(1)
    QApplication.processEvents()
    assert len(chart._data) == 30
    index = next(i for i, point in enumerate(chart._data) if point["full"] == selected_day)
    assert chart._data[index]["count"] == 2
    plot = chart._plot()
    center = plot.left() + (index + 0.5) * plot.width() / len(chart._data)
    QTest.mouseClick(chart, Qt.LeftButton, pos=QPoint(round(center), round(plot.center().y())))
    assert window._stack.currentWidget() is news
    assert news._date_range() == (selected_day, selected_day)
    assert news._search.text() == ""
    assert news._total == 2


def test_enabling_screening_reviews_the_library_without_monitoring(
        window, fresh_db, dotenv_file, monkeypatch):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QPushButton
    from dcnews.screening import NewsScreening

    fresh_db.insert_news({"url": "https://example.com/old", "title": "东城稿件"})
    monkeypatch.setattr(NewsScreening, "_read_detail",
                        lambda *_a: {"first_paragraph": "东城区社区居民举行展览。"})
    monkeypatch.setattr(NewsScreening, "classify", lambda *_a: 1)
    settings = window._pages["settings"]
    news = window._pages["news"]
    news.on_activated()
    status = news._model.index(0, 4)
    assert status.data() == "未校验"
    show_all = next(button for button in news.findChildren(QPushButton)
                    if button.text() == "显示全部")
    news._search.setText("无匹配")
    news._on_filter_changed()
    assert news._total == 0
    show_all.click()
    assert news._total == 1

    def enable():
        dialog = QApplication.activeModalWidget()
        dialog._key.setText("test-only")
        dialog._enabled.setChecked(True)
        dialog._save_configuration()

    loop = QEventLoop()
    window.ctx.history_jobs.busy_changed.connect(lambda busy: None if busy else loop.quit())
    QTimer.singleShot(0, enable)
    settings._open_screening_settings()
    window._switch_page(1)
    window.resize(window.minimumSize())
    QApplication.processEvents()
    assert news._table.columnWidth(2) >= 60
    assert not news._table.isColumnHidden(4)
    if fresh_db.search_news()[0]["llm_decision"] is None or window.ctx.history_jobs.is_busy():
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
    assert not window.ctx.monitor.is_active()
    assert fresh_db.search_news()[0]["llm_decision"] == 1
    assert news._model.index(0, 4).data() == "已通过"


def test_manual_llm_button_finishes_all_batches_with_or_without_first_paragraph(
        window, fresh_db, dotenv_file, monkeypatch):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QLabel, QComboBox
    from dcnews import llm_config, screening

    dotenv_file.write_text("DCNEW_LLM_ENABLED=0\nDEEPSEEK_API_KEY=test-only\n", encoding="utf-8")
    fresh_db.insert_news({"url": "https://example.com/keep", "title": "已通过"}, screened=True)
    drafts = [f"补查稿件 {i:02}" for i in range(42)]
    no_lead = set(drafts[:38])
    for i, title in enumerate(drafts):
        fresh_db.insert_news({"url": f"https://example.com/old/{i}", "title": title, "match_level": 1})
    calls = []

    def classify(_gate, title, lead):
        calls.append((title, lead))
        return int(title != drafts[0])

    def read_detail(_gate, row):
        return {} if row["title"] in no_lead else {"first_paragraph": "东城区举办文化展览。"}

    monkeypatch.setattr(screening.NewsScreening, "classify", classify)
    monkeypatch.setattr(screening.NewsScreening, "_read_detail", read_detail)
    window._switch_page(1)
    news = window._pages["news"]
    assert news._model.HEADERS == ["日期", "媒体", "标题", "分类", "LLM 校验"]
    assert not any("级别" in combo.itemText(i)
                   for combo in news.findChildren(QComboBox) for i in range(combo.count()))
    assert all(label.text() != "强匹配" for label in news.findChildren(QLabel))
    news._search.setText("已通过")
    news._on_filter_changed()
    assert news._total == 1

    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if news._review_button.isEnabled() else None)
    poll.start(20)
    QTimer.singleShot(5000, loop.quit)
    news._review_button.click()
    assert not news._review_button.isEnabled()
    loop.exec()
    poll.stop()

    assert [title for title, _ in calls] == drafts
    assert {title for title, lead in calls if not lead} == no_lead
    assert news._search.text() == "已通过"
    assert news._review_button.isEnabled()
    assert "已校验 42 条（其中仅标题 38 条）" in news._review_status.text()
    assert not llm_config.load_settings().enabled
    assert fresh_db.count_unscreened_news() == 0
    assert fresh_db.count_news() == 42
    assert sum(row["llm_title_only"] for row in fresh_db.search_news()) == 37
    assert not window.ctx.monitor.is_active()
    QApplication.processEvents()
