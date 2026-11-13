"""Cooperative CLI cancellation so detached OpenCode processes are cleaned up."""
import threading

STOP = threading.Event()


def request_stop(*_):
    STOP.set()


def check_stop():
    if STOP.is_set():
        raise ValueError('Review cancelled')
