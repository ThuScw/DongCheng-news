# -*- coding: utf-8 -*-
"""外部退出信号：安装程序覆盖安装前，请正在运行的实例安全退出。"""
import logging
import os

from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger("dcnews.gui")

SERVER_NAME = "DongChengNews.quit.v1"
LOCK_NAME = "gui.lock"


def listen_for_quit(callback, parent=None):
    """在 GUI 进程中监听 ``quit`` 请求；返回的 server 需保持引用。"""
    server = QLocalServer(parent)
    QLocalServer.removeServer(SERVER_NAME)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(SERVER_NAME):
        logger.warning("无法监听退出信号：%s", server.errorString())
        return None

    def _finish(conn):
        try:
            data = bytes(conn.readAll())
        except RuntimeError:
            return
        if b"quit" in data:
            logger.info("收到安装程序的退出请求")
            callback()

    def _accept():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.readyRead.connect(lambda c=conn: _finish(c))
            conn.disconnected.connect(lambda c=conn: _finish(c))
            conn.disconnected.connect(conn.deleteLater)

    server.newConnection.connect(_accept)
    return server


def request_quit(timeout_ms=60000) -> bool:
    """请已运行实例退出；没有实例或成功退出均返回 True。"""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(1500):
        return True
    sock.write(b"quit")
    sock.flush()
    sock.waitForBytesWritten(1500)
    if sock.state() == QLocalSocket.UnconnectedState:
        return True
    return sock.waitForDisconnected(timeout_ms)


def lock_path(data_dir):
    return os.path.join(data_dir, LOCK_NAME)
