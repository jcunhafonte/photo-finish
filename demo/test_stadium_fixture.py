from demo.stadium_fixture import (
    average_lap_time,
    is_disqualified,
    is_podium,
    lap_count,
    points_for_place,
)


def test_points_for_place():
    assert points_for_place(1) == 10
    assert points_for_place(10) == 1
    assert points_for_place(11) == 0


def test_is_podium():
    assert is_podium(1) is True
    assert is_podium(3) is True
    assert is_podium(4) is False


def test_lap_count():
    assert lap_count(10.0, 2.5) == 4
    assert lap_count(9.9, 2.5) == 3


def test_is_disqualified():
    assert is_disqualified(2) is False
    assert is_disqualified(3) is True
    assert is_disqualified(4) is True


def test_average_lap_time():
    assert average_lap_time(300.0, 3) == 100.0
    assert average_lap_time(120.0, 0) == 0.0
