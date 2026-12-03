# -*- coding: utf-8 -*-
"""后台任务：监听线程、一次性任务线程池、日志桥。"""
import logging
import threading
import traceback

from PySide6.QtCore import QObject, QRunnable, Qt, QThread, QThreadPool, Signal, Slot

logger = logging.getLogger("dcnews.gui")


class JobSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class FunctionJob(QRunnable):
    """在线程池中执行一个无参/任意参数函数。"""

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.signals = JobSignals()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self.setAutoDelete(True)

    def run(self):
        from .. import db

        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception:
            self.signals.failed.emit(traceback.format_exc(limit=4))
            return
        finally:
            db.reset_conn()
        self.signals.finished.emit(result)


class JobRunner(QObject):
    """最多 2 个并发任务；任务对象存活到结果信号送达。"""

    busy_changed = Signal(bool)

    def __init__(self, parent=None, max_threads=2):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))
        self._active = 0
        self._jobs = {}

    def is_busy(self) -> bool:
        return self._active > 0

    def submit(self, fn, *args, on_done=None, on_error=None, **kwargs) -> bool:
        if self._active >= self._pool.maxThreadCount():
            return False
        job = FunctionJob(fn, *args, **kwargs)
        self._jobs[id(job)] = job
        if on_done:
            job.signals.finished.connect(on_done, Qt.QueuedConnection)
        if on_error:
            job.signals.failed.connect(on_error, Qt.QueuedConnection)
        job.signals.finished.connect(
            lambda _result, j=job: self._job_done(j), Qt.QueuedConnection)
        job.signals.failed.connect(
            lambda _error, j=job: self._job_done(j), Qt.QueuedConnection)
        self._active += 1
        self.busy_changed.emit(True)
        self._pool.start(job)
        return True

    def _job_done(self, job):
        self._jobs.pop(id(job), None)
        self._active = max(0, self._active - 1)
        self.busy_changed.emit(self._active > 0)

    def wait(self, timeout_ms=2000) -> bool:
        return self._pool.waitForDone(timeout_ms)


class MonitorSignals(QObject):
    state = Signal(str)            # running / stopped
    cycle_started = Signal()
    cycle_finished = Signal(dict)
    cycle_failed = Signal(str)
    heartbeat = Signal(str)
    backfill_started = Signal(str)
    backfill_done = Signal(dict)
    done = Signal()


class MonitorWorker(QObject):
    """在独立 QThread 中运行的监听循环。"""

    def __init__(self, interval_min, backfill_from=None):
        super().__init__()
        self.signals = MonitorSignals()
        self.interval_min = max(1, int(interval_min))
        self.backfill_from = backfill_from
        self._stop = threading.Event()

    def request_stop(self):
        self._stop.set()

    @Slot()
    def run(self):
        from .. import db, pipeline

        try:
            db.init_db()
            self.signals.state.emit("running")
            if self.backfill_from:
                self.signals.backfill_started.emit(self.backfill_from)
                report = pipeline.resume_backfill(
                    self.backfill_from, should_stop=self._stop.is_set)
                self.signals.backfill_done.emit(report)
            while not self._stop.is_set():
                self.signals.cycle_started.emit()
                try:
                    result = pipeline.run_cycle(
                        should_stop=self._stop.is_set)
                    self.signals.cycle_finished.emit(result or {})
                    if result.get("heartbeat"):
                        self.signals.heartbeat.emit(result["heartbeat"])
                except Exception:
                    self.signals.cycle_failed.emit(
                        traceback.format_exc(limit=4))
                remaining = self.interval_min * 60
                while remaining > 0 and not self._stop.is_set():
                    step = min(1, remaining)
                    if self._stop.wait(step):
                        break
                    remaining -= step
        except Exception:
            self.signals.cycle_failed.emit(traceback.format_exc(limit=4))
        finally:
            db.reset_conn()
            self.signals.state.emit("stopped")
            self.signals.done.emit()


class MonitorController(QObject):
    """GUI 侧的监听控制器：启动、停止、状态信号。"""

    state_changed = Signal(bool, str)
    cycle_started = Signal()
    cycle_finished = Signal(dict)
    cycle_failed = Signal(str)
    heartbeat = Signal(str)
    backfill_started = Signal(str)
    backfill_done = Signal(dict)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread = None
        self._worker = None
        self._running = False
        self._stopping = False
        self.interval_min = 20

    def is_running(self) -> bool:
        return self._running

    def is_active(self) -> bool:
        return self._thread is not None

    def start(self, interval_min, backfill_from=None) -> bool:
        if self.is_active():
            return False
        self.interval_min = max(1, int(interval_min))
        thread = QThread(self)
        worker = MonitorWorker(self.interval_min, backfill_from)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.signals.state.connect(self._on_state)
        worker.signals.cycle_started.connect(self._on_cycle_started)
        worker.signals.cycle_finished.connect(self._on_cycle_finished)
        worker.signals.cycle_failed.connect(self._on_failed)
        worker.signals.heartbeat.connect(self.heartbeat)
        worker.signals.backfill_started.connect(self.backfill_started)
        worker.signals.backfill_done.connect(self.backfill_done)
        worker.signals.done.connect(thread.quit)
        thread.finished.connect(self._on_thread_finished)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        self._worker = worker
        self._running = True
        self._stopping = False
        thread.start()
        self.state_changed.emit(True, "运行中")
        return True

    def stop(self):
        if self._worker is not None:
            self._stopping = True
            self.state_changed.emit(True, "正在停止…")
            self._worker.request_stop()

    def wait(self, timeout_ms=30000) -> bool:
        if self._thread is None:
            return True
        # 直接请求事件循环退出：done→quit 是跨线程排队信号，
        # 调用方阻塞在 wait() 时不会送达，监听线程将无法结束。
        self._thread.quit()
        return self._thread.wait(timeout_ms)

    @Slot(str)
    def _on_state(self, state):
        if state == "stopped":
            self._running = False
            self.state_changed.emit(False, "已停止")

    @Slot()
    def _on_cycle_started(self):
        self.cycle_started.emit()
        if not self._stopping:
            self.state_changed.emit(True, "本轮抓取中…")

    @Slot(dict)
    def _on_cycle_finished(self, result):
        self.cycle_finished.emit(result)
        if not self._stopping:
            self.state_changed.emit(True, "运行中")

    @Slot(str)
    def _on_failed(self, error):
        self.cycle_failed.emit(error)
        if self._running and not self._stopping:
            self.state_changed.emit(True, "运行中")

    @Slot()
    def _on_thread_finished(self):
        self._running = False
        self._stopping = False
        self._thread = None
        self._worker = None
        self.finished.emit()


class QtLogBridge(QObject):
    message = Signal(str)


class QtLogHandler(logging.Handler):
    """把日志转发到 GUI 线程。"""

    def __init__(self, bridge):
        super().__init__()
        self.bridge = bridge
        self.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.bridge.message.emit(self.format(record))
        except Exception:
            pass
