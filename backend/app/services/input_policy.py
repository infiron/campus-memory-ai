import re
from urllib.parse import urlsplit

from fastapi import HTTPException


def validate_source_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        if (parts.scheme in {"http", "https"} and parts.hostname
                and parts.username is None and parts.password is None
                and not any(char.isspace() or ord(char) < 32 or char in r"\<>" for char in url)
                and (parts.port is None or parts.port > 0)):
            return
    except ValueError:
        pass
    raise HTTPException(status_code=422, detail="请填写完整的 HTTP 或 HTTPS 来源链接，且链接不得包含登录凭据")


def privacy_warnings(text: str | None) -> list[str]:
    """Conservative first-pass detector; reviewer must still inspect content manually."""
    value = text or ""
    warnings = []
    if re.search(r"(?<![A-Z0-9._%+-])[A-Z0-9._%+-]{1,64}@[A-Z0-9.-]{1,253}\.[A-Z]{2,63}", value, re.IGNORECASE):
        warnings.append("可能包含邮箱地址")
    if re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", value):
        warnings.append("可能包含中国手机号")
    if re.search(r"(?<!\d)\+\d{1,3}[\s().-]?(?:\d[\s().-]?){7,12}\d(?!\d)", value):
        warnings.append("可能包含国际电话号码")
    return warnings
