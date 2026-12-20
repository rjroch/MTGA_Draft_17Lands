from typing import List, Dict, Any
from urllib.parse import urlencode
import re
from src.card_http import (
    LANDS_API_HOSTS,
    fetch_json,
    is_allowed_card_image_url,
)
from src.logger import create_logger
from src.constants import (
    WIN_RATE_OPTIONS,
    DATA_FIELD_17LANDS_DICT,
    DATA_SECTION_IMAGES,
    DATA_FIELD_NAME,
    LIMITED_USER_GROUP_ALL,
    FILTER_OPTION_ALL_DECKS,
    DATA_FIELD_IWD,
    DATA_FIELD_ATA,
    DATA_FIELD_ALSA,
    DATA_SECTION_RATINGS,
    DECK_COLORS,
    COLOR_WIN_RATE_GAME_COUNT_THRESHOLD_DEFAULT,
)

URL_17LANDS = "https://www.17lands.com"
CARD_DATA_ENDPOINT = f"{URL_17LANDS}/api/card_data"
IMAGE_17LANDS_SITE_PREFIX = "/static/images/"
COLOR_FILTER = [c for c in DECK_COLORS if c not in [FILTER_OPTION_ALL_DECKS, "Auto"]]
REQUEST_TIMEOUT = 30
ALL_TIME_PERIOD = "ALL_TIME"
logger = create_logger()


class Seventeenlands:
    def build_card_ratings_url(
        self, set_code, draft, start_date, end_date, user_group, color
    ):
        from src.utils import normalize_color_string

        # The live card_data API ignores start_date/end_date and keys off
        # time_period (ALL_TIME, LAST_WEEK, LAST_DAY, ...). ALL_TIME matches
        # the 17Lands card_data table. Dates stay in the signature because
        # FileExtractor still records them in the dataset metadata.
        _ = (start_date, end_date)

        params = {
            "expansion": set_code,
            "event_type": draft,
            "time_period": ALL_TIME_PERIOD,
        }
        if user_group != LIMITED_USER_GROUP_ALL:
            params["user_group"] = user_group.lower()
        std_color = normalize_color_string(color)
        if std_color != FILTER_OPTION_ALL_DECKS:
            params["colors"] = std_color
        return f"{CARD_DATA_ENDPOINT}?{urlencode(params)}"

    def download_card_ratings(
        self, set_code, colors, draft, start_date, end_date, user_group, card_data
    ):
        from src.utils import normalize_color_string

        url = self.build_card_ratings_url(
            set_code, draft, start_date, end_date, user_group, colors
        )
        payload = fetch_json(url, allowed_hosts=LANDS_API_HOSTS, timeout=REQUEST_TIMEOUT)
        self.process_card_ratings(
            normalize_color_string(colors), payload, card_data
        )

    def download_color_ratings(
        self,
        set_code,
        draft,
        start_date,
        end_date,
        user_group,
        color_filter=None,
        threshold=COLOR_WIN_RATE_GAME_COUNT_THRESHOLD_DEFAULT,
    ):
        url = self._build_color_ratings_url(
            set_code, draft, start_date, end_date, user_group
        )
        payload = fetch_json(url, allowed_hosts=LANDS_API_HOSTS, timeout=REQUEST_TIMEOUT)
        return self._process_color_ratings(
            payload, color_filter or COLOR_FILTER, threshold
        )

    def process_card_ratings(self, color, cards, card_data):
        cards = self._card_data_rows(cards)
        for card in cards:
            try:
                name = card.get(DATA_FIELD_NAME, "")
                if name not in card_data:
                    card_data[name] = {
                        DATA_SECTION_RATINGS: [],
                        DATA_SECTION_IMAGES: [],
                    }
                for data_field in DATA_FIELD_17LANDS_DICT[DATA_SECTION_IMAGES]:
                    if data_field in card and card[data_field]:
                        img = (
                            f"{URL_17LANDS}{card[data_field]}"
                            if card[data_field].startswith(IMAGE_17LANDS_SITE_PREFIX)
                            else card[data_field]
                        )
                        if not is_allowed_card_image_url(img):
                            logger.warning("Skipping non-allowlisted card image URL")
                            continue
                        if img not in card_data[name][DATA_SECTION_IMAGES]:
                            card_data[name][DATA_SECTION_IMAGES].append(img)
                color_data = {color: {}}
                for key, value in DATA_FIELD_17LANDS_DICT.items():
                    if key == DATA_SECTION_IMAGES:
                        continue
                    if value in card:
                        if key in WIN_RATE_OPTIONS or key == DATA_FIELD_IWD:
                            color_data[color][key] = (
                                round(float(card[value]) * 100.0, 2)
                                if card[value]
                                else 0.0
                            )
                        elif key in (DATA_FIELD_ATA, DATA_FIELD_ALSA):
                            color_data[color][key] = round(float(card[value] or 0.0), 2)
                        else:
                            color_data[color][key] = int(card[value] or 0)
                card_data[name][DATA_SECTION_RATINGS].append(color_data)
            except Exception as error:
                logger.error(error)
        return card_data

    def _build_color_ratings_url(
        self, set_code, draft, start_date, end_date, user_group
    ):
        params = {
            "expansion": set_code,
            "event_type": draft,
            "start_date": start_date,
            "end_date": end_date,
            "combine_splash": "true",
        }
        if user_group != LIMITED_USER_GROUP_ALL:
            params["user_group"] = user_group.lower()
        return f"https://www.17lands.com/color_ratings/data?{urlencode(params)}"

    def _process_color_ratings(
        self, colors_json: List[Dict], color_filter: list, threshold: int
    ):
        from src.utils import normalize_color_string

        color_ratings = {}
        game_count = 0
        for entry in colors_json:
            try:
                if entry.get("is_summary"):
                    if entry.get("color_name") == "All Decks":
                        game_count = entry.get("games", 0)
                    continue

                raw_code = entry.get("short_name", "")
                if not raw_code:
                    match = re.search(r"\((.*?)\)", entry.get("color_name", ""))
                    raw_code = match.group(1) if match else ""

                if not raw_code:
                    continue
                std_key = normalize_color_string(raw_code)

                if entry.get("games", 0) >= threshold:
                    winrate = round(
                        (float(entry.get("wins", 0)) / entry.get("games", 1)) * 100, 1
                    )
                    color_ratings[std_key] = winrate
            except Exception:
                continue

        return (color_ratings, game_count)

    def _card_data_rows(self, payload: Any) -> List[Dict]:
        """Unwrap the live {data: [...]} card_data envelope, or accept a bare list."""
        if isinstance(payload, dict):
            payload = payload.get("data")
        if not isinstance(payload, list):
            raise ValueError("17Lands card data payload does not contain a data list.")
        return payload
