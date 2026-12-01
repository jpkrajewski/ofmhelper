# Copyright (C) 2026 jpkrajewski

from concurrent.futures import ThreadPoolExecutor

from ofmhelpers.utils.sequence import IdSequence


def test_ids_start_at_one_and_count_up():
    ids = IdSequence()

    assert [ids.take(), ids.take(), ids.take()] == [1, 2, 3]


def test_threads_taking_at_once_never_get_the_same_id():
    ids = IdSequence()

    with ThreadPoolExecutor(max_workers=8) as pool:
        taken = list(pool.map(lambda _: ids.take(), range(2000)))

    assert sorted(taken) == list(range(1, 2001))
