from phone_print.studio_win import pick_sync_button


def test_one_button_is_the_sync_button():
    assert pick_sync_button([("sync", 771)], gear_right=837) == "sync"


def test_the_settings_gear_next_to_it_is_left_out():
    # Bambu Studio 02.09.02.65 can show a settings gear after the sync
    # button, in the same column as the Printer header's gear.
    assert pick_sync_button([("sync", 771), ("gear", 834)], gear_right=837) == "sync"


def test_only_the_gear_means_no_sync_button():
    assert pick_sync_button([("gear", 834)], gear_right=837) is None


def test_no_buttons_means_no_sync_button():
    assert pick_sync_button([], gear_right=837) is None


def test_two_buttons_away_from_the_gear_column_is_not_guessed():
    assert pick_sync_button([("a", 700), ("b", 771)], gear_right=837) is None


def test_without_a_printer_header_gear_only_a_single_button_counts():
    assert pick_sync_button([("sync", 771)], gear_right=None) == "sync"
    assert pick_sync_button([("sync", 771), ("gear", 834)], gear_right=None) is None
