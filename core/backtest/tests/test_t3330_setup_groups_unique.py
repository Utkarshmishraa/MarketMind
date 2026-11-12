"""T-3330 (12 Nov 2026): the Test a setup form listed 'Moving average crossover' twice; every group title is unique."""
from backtest.setup_view import GROUPS


def test_group_titles_are_unique():
    titles = [t for t, _ in GROUPS]
    assert len(titles) == len(set(titles))


def test_every_field_sits_in_one_group():
    fields = [f for _, fs in GROUPS for f in fs]
    assert len(fields) == len(set(fields))
