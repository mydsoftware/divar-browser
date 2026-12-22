"""Stable, verified Divar chat DOM selectors."""
import re

CHAT_BUTTON_NAME = "چت"
CHAT_URL_PATTERN = re.compile(r"^https?://(?:www\\.)?divar\\.ir/chat/[^/?#]+/?$")
MESSAGE_COMPOSER_SELECTOR = 'textarea[placeholder="متنی بنویسید"]'
SEND_BUTTON_NAME = "ارسال پیام"
