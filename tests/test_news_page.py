"""新闻库的概览联动、检索和周报复核。"""
from datetime import date, timedelta

import pytest


@pytest.fixture
def news(fresh_db, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from dcnews.gui import theme
    from dcnews.gui.pages.news import NewsPage

    app = widgets.QApplication.instance() or widgets.QApplication([])
    theme.apply_theme(app)
    for i, (media, days) in enumerate((("北京日报", 1), ("北京日报", 20), ("央视网", 2))):
        fresh_db.insert_news({
            "url": f"https://example.com/post/{i}", "media": media,
            "title": f"东城稿件 {i}", "pub_date": (date.today() - timedelta(days=days)).isoformat(),
        })
    page = NewsPage(None)
    page.resize(750, 590)
    page.on_activated()
    page.show()
    app.processEvents()
    yield page
    page.close()


def test_dashboard_drilldown_clears_old_filters_and_selects_article(news, fresh_db):
    news._search.setText("旧条件")
    news.show_media("北京日报", 7)
    assert news._total == 1
    assert not news._debounce.isActive()
    news.show_media("北京日报", 30)
    assert news._total == 2
    article = fresh_db.search_news(media="央视网")[0]
    news.show_article(article["id"])
    news.on_activated()
    assert news._total == 3
    assert news._current_row["id"] == article["id"]
    assert news._table.columnWidth(2) > 180
    assert not news._table.isColumnHidden(4)


def test_search_keyboard_and_weekly_review(news, fresh_db):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    news._table.setFocus()
    QTest.keyClick(news._table, Qt.Key_F, Qt.ControlModifier)
    assert news._search.hasFocus()
    news._search.setText("未匹配")
    QTest.keyClick(news._search, Qt.Key_Return)
    assert news._no_match.isVisible() and not news._export.isEnabled()
    news._search.setText("央视网")
    QTest.keyClick(news._search, Qt.Key_Return)
    assert news._table.hasFocus()
    assert news._current_row["media"] == "央视网"
    news._report_btn.click()
    assert not fresh_db.report_rows(None, None, media="央视网")
    assert "已排除" in news._report_status.text()
    assert "已排除" in news._model.index(0, 2).data(Qt.AccessibleTextRole)
    news._report_btn.click()
    assert len(fresh_db.report_rows(None, None, media="央视网")) == 1
    assert "已纳入" in news._report_status.text()


def test_row_activation_and_stable_review_progress(news):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    table = news._table
    status = news._model.index(1, 4)
    QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualRect(status).center())
    assert news._current_row == news._model.row_at(1)
    assert news._current_row["title"] in news._detail_scroll.toPlainText()
    controls = (news._review_button, news._export, news._search, table, news._report_btn)

    def layout():
        QApplication.processEvents()
        return [(x.mapTo(news, x.rect().topLeft()), x.size()) for x in controls]

    initial = layout()
    news.set_review_status("正在校验新闻库中的未校验稿件…", running=True)
    assert initial == layout()
    news.set_review_status("校验完成 · 已校验 42 条（其中仅标题 38 条）。")
    assert initial == layout()


def test_detail_wraps_long_strings_as_literal_text(news, fresh_db):
    from PySide6.QtWidgets import QApplication

    text = "<b>标题</b>" + "a" * 300
    fresh_db.insert_news({"url": "https://example.com/detail", "title": text,
                          "media": "外部媒体", "summary": "https://example.org/" + "b" * 350})
    news.show_article(fresh_db.search_news(media="外部媒体")[0]["id"])
    QApplication.processEvents()
    detail = news._detail_scroll
    assert text in detail.toPlainText()
    assert detail.horizontalScrollBar().maximum() == 0
    assert news._open_btn.isVisible() and news._report_btn.isVisible()
