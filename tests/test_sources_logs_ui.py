"""来源目录筛选与本地日志阅读，使用模拟体检结果和临时日志。"""
import pytest


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from dcnews.gui import theme

    instance = widgets.QApplication.instance() or widgets.QApplication([])
    theme.apply_theme(instance)
    return instance


def test_sources_combine_catalog_and_health_filters(app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from dcnews import sources
    from dcnews.gui.app import AppContext
    from dcnews.gui.pages.sources import SourcesPage

    catalog = [
        dict(key="daily", kind="epaper", media="日报"),
        dict(key="local", kind="list", media="地方频道"),
        dict(key="video", kind="list", media="新闻视频"),
        dict(key="query", kind="search", media="站内检索"),
    ]
    monkeypatch.setattr(sources, "source_catalog", lambda: catalog)
    page = SourcesPage(AppContext())
    page.resize(750, 596)
    page.show()
    app.processEvents()
    try:
        assert page._model.rowCount() == 4
        assert not page._table.isColumnHidden(5)
        assert not page._status_filter.isEnabled()
        page._table.setFocus()
        QTest.keyClick(page._table, Qt.Key_F, Qt.ControlModifier)
        assert page._search.hasFocus()
        page._kind.setCurrentIndex(page._kind.findData("epaper"))
        page._search.setText("DAILY")
        results = [
            dict(key="daily", kind="search", count=3, hits=2, error="timeout", partial=True,
                 body_sampled=3, body_readable=2),
            dict(key="local", count=1, body_sampled=1, body_error="missing"),
            dict(key="video", count=1, body_sampled=1, verified_clips=1),
            dict(key="query", count=-1, error="offline"),
        ]
        summary = dict(total=4, body_sampled=3, only_video=1, with_body=1,
                       without_body=2, partial=1, failed=1)
        page._on_health_check_done((results, summary))
        app.processEvents()
        assert page._model.rowCount() == 1
        assert page._model.row_at(0)["kind"] == "epaper"
        assert page._model.index(0, 5).data() == "2/3"
        assert not page._table.isColumnHidden(5)
        assert page._table.horizontalScrollBar().maximum() == 0
        page._status_filter.setCurrentIndex(page._status_filter.findData("failed"))
        assert page._empty.isVisible()
        page._reset.click()
        assert page._model.rowCount() == 4
        page._status_filter.setCurrentIndex(page._status_filter.findData("unreadable"))
        assert page._model.rowCount() == 1
        assert page._model.row_at(0)["key"] == "local"
        page._status_filter.setCurrentIndex(page._status_filter.findData("issues"))
        assert page._model.rowCount() == 3
    finally:
        page.close()


def test_source_check_layout_and_error_detail(app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from dcnews import sources
    from dcnews.gui.app import AppContext
    from dcnews.gui.pages.sources import SourcesPage

    catalog = [dict(key=str(i), kind="list", media=f"媒体 {i}") for i in range(20)]
    monkeypatch.setattr(sources, "source_catalog", lambda: catalog)
    ctx = AppContext()
    monkeypatch.setattr(ctx.jobs, "submit", lambda *args, **kwargs: True)
    page = SourcesPage(ctx)
    page.resize(750, 596)
    page.show()
    table = page._table

    def layout():
        app.processEvents()
        return (page._run_btn.geometry(), page._window_combo.geometry(),
                page._search.geometry(), page._status_filter.geometry(), table.geometry(),
                [table.columnWidth(i) for i in range(8)])

    try:
        initial = layout()
        page._run_btn.click()
        assert layout() == initial
        assert page._delegate.loading and not page._run_btn.isEnabled()
        error = "异常" * 150
        results = [dict(key="1", count=10, error="响应超时", body_error=error, partial=True)]
        summary = dict(window="2026-02-01 ~ 2026-02-03", body_sampled=1, with_body=0,
                       without_body=1, failed=0, partial=1)
        page._on_health_check_done((results, summary))
        assert layout() == initial
        assert not page._delegate.loading and page._status_filter.isEnabled()
        for col in (1, 7):
            QTest.mouseClick(table.viewport(), Qt.LeftButton,
                             pos=table.visualRect(page._model.index(1, col)).center())
            assert page._details.isVisible()
            assert error in page._details.toPlainText()
            assert "响应超时" in page._details.toPlainText()
            table.selectRow(0)
            assert not page._details.isVisible()
        page._run_btn.click()
        assert not page._delegate.loading and "上次结果" in page._status.text()
        assert page._model.index(1, 3).data() == 10
        page._on_health_check_error("临时故障")
        assert page._run_btn.isEnabled() and "失败" in page._status.text()
    finally:
        page.close()


def test_logs_filter_context_and_preserve_reading_position(app, monkeypatch, tmp_path):
    from dcnews import config
    from dcnews.gui.pages.logs import LogsPage

    path = tmp_path / "test.log"
    monkeypatch.setattr(config, "LOG_PATH", str(path))
    prefix = "2026-02-01 15:00:00 "
    error = prefix + "ERROR dcnews failed\nTraceback\nTimeoutError: SAMPLE"
    records = [f"{prefix}INFO dcnews {i}" for i in range(100)]
    records.append(error)
    path.write_text("\n".join(records), encoding="utf-8")
    page = LogsPage(None)
    page.resize(750, 596)
    page.show()
    app.processEvents()
    try:
        bar = page._view.verticalScrollBar()
        assert bar.value() == bar.maximum() > 0
        bar.setValue(3)
        records.append(prefix + "WARNING dcnews new")
        path.write_text("\n".join(records), encoding="utf-8")
        page.refresh()
        assert bar.value() == 3
        page._view.selectAll()
        page.refresh()
        assert page._view.textCursor().hasSelection()
        page._latest.click()
        assert page._view.toPlainText().endswith("new")
        page._search.setText("sample")
        assert page._view.toPlainText() == error
        page._level.setCurrentText("仅警告")
        assert page._view.document().isEmpty()
        page._search.clear()
        assert page._view.toPlainText() == records[-1]
        page._clear_view()
        assert not page._timer.isActive()
        assert page._view.document().isEmpty()
        assert path.read_text(encoding="utf-8") == "\n".join(records)
        page._auto.click()
        assert page._view.toPlainText() == records[-1]
    finally:
        page.close()
