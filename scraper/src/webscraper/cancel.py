"""Cooperative stop for a running scrape: workers raise at their next checkpoint."""
import time


class ScrapeCancelled(BaseException):
    """A BaseException, so the adapters' `except Exception` blocks cannot swallow a stop."""


_should_stop = None


def configure(should_stop=None):
    """Install the callable that says whether the current scrape should stop (None: never)."""
    global _should_stop
    _should_stop = should_stop


def stopping():
    return _should_stop is not None and bool(_should_stop())


def checkpoint():
    if stopping():
        raise ScrapeCancelled()


def pause(seconds):
    """A polite delay between requests that ends the scrape when a stop was requested."""
    checkpoint()
    time.sleep(seconds)
    checkpoint()
