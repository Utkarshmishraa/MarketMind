"""T-3920 / T-4171 (live 10 Dec 2026): the idea's AI note never says whether the entry is reached (the card's Trade
levels do) and carries no event code or machine date."""
from ideas.desk_ai_explain import drop_entry_state, plain_words


def test_the_note_does_not_state_the_entry():
    text = ("Why it fired: The idea has entered. The rule saw a breakdown.\n"
            "What to check: The entry level was reached, and the stop is 45.50.")
    assert drop_entry_state(text) == "Why it fired: The rule saw a breakdown.\nWhat to check:"


def test_event_codes_and_machine_dates_are_words():
    got = plain_words("This idea fired due to NEW IDEA event at 09:30:00 IST on 2026-12-10.")
    assert got == "This idea fired due to a new alert at 09:30 IST on 10 Dec 2026."
