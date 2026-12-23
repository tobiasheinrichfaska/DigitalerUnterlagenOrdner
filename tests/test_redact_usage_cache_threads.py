# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Audit 2026-12-21 #13: the tokeniser cache ``redact_copy._tokenised_usage`` is shared by every thread
(two windows redacting, the purge clearing it). Its eviction checked the size and then took the first
key; a ``cache_clear`` from another thread in between emptied the dict, and ``next(iter(...))`` raised
``StopIteration`` (the redaction failed closed). Now every access holds the cache's lock."""

import threading

from formats import redact_copy as rc


class _ClearedMeanwhile(dict):
    """Lets another thread's ``cache_clear`` run right after the eviction looked at the size: without a
    lock it empties the dict at once; with the lock it has to wait until the eviction is done."""

    def __init__(self, cache, items):
        super().__init__(items)
        self.cache, self.other = cache, None

    def __len__(self):
        n = super().__len__()
        if self.other is None and n:
            self.other = threading.Thread(target=self.cache.cache_clear)
            self.other.start()
            self.other.join(0.5)
        return n


def test_eviction_survives_a_cache_clear_from_another_thread():
    cache = rc._UsageCache(maxsize=1)
    first = cache(b"q Q")
    cache._d = _ClearedMeanwhile(cache, cache._d)
    out = cache(b"0 0 m 1 1 l S")             # needs an eviction; raised StopIteration before
    assert isinstance(out, tuple)
    cache._d.other.join(5)
    assert not cache._d.other.is_alive()
    assert cache.keys() == []                 # the clear still happened, after the eviction
    assert first == cache(b"q Q")             # and the cache keeps working


def test_concurrent_use_and_clear_never_raise():
    cache = rc._UsageCache(maxsize=4)
    errors, stop = [], threading.Event()
    streams = [b"%d 0 m S" % i for i in range(40)]

    def use():
        try:
            while not stop.is_set():
                for s in streams:
                    cache(s)
        except BaseException as e:  # noqa: BLE001 - any failure is the finding
            errors.append(e)

    def clear():
        try:
            while not stop.is_set():
                cache.cache_clear()
                cache.keys()
                cache.cache_info()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    workers = [threading.Thread(target=use) for _ in range(3)] + [threading.Thread(target=clear)]
    for t in workers:
        t.start()
    stop.wait(1.5)
    stop.set()
    for t in workers:
        t.join(10)
    assert errors == []
    assert len(cache.keys()) <= 4
