import re

_ALLOWED = re.compile(r"^[\d\s().+\-]+$")


def normalize_phone(raw: str) -> str:
    """Return the E.164 form of an Argentine mobile number, or raise ValueError.

    Accepts `+5492615551234`, `2615551234`, `0261 15-555-1234` and similar.
    """
    if not _ALLOWED.match(raw.strip()):
        raise ValueError("invalid phone")
    digits = re.sub(r"\D", "", raw)

    if digits.startswith("54") and len(digits) in (12, 13):
        national = digits[2:]
        if national.startswith("9") and len(national) == 11:
            national = national[1:]
        elif len(national) != 10:
            raise ValueError("invalid phone")
    else:
        national = digits[1:] if digits.startswith("0") else digits
        if len(national) == 12:
            # Domestic mobile format: area code, then "15", then the subscriber number.
            for area_len in (2, 3, 4):
                if national[area_len : area_len + 2] == "15":
                    national = national[:area_len] + national[area_len + 2 :]
                    break
        if len(national) != 10:
            raise ValueError("invalid phone")

    if national[0] == "0":
        raise ValueError("invalid phone")
    return f"+549{national}"
