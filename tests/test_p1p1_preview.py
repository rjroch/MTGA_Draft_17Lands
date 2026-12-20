from src.p1p1_preview import preview_size


def test_preview_is_at_least_25_percent_when_screen_allows():
    width, height = preview_size((1920, 1080), (1920, 1080))
    assert width >= int(1920 * 0.25)
    assert height >= int(1080 * 0.25)
    assert width == int(1920 * 0.5)
    assert height == int(1080 * 0.5)


def test_preview_shrinks_to_fit_small_screens():
    width, height = preview_size((4000, 3000), (1280, 720))
    assert width <= int(1280 * 0.8)
    assert height <= int(720 * 0.65)
    assert width > 0 and height > 0
