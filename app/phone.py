import re

# ASCII only: `\d` and `\s` would otherwise accept Arabic-Indic and other Unicode digits.
_ALLOWED = re.compile(r"[0-9 	().+\-]+", re.ASCII)


def normalize_phone(raw: str) -> str:
    """Return the E.164 form of an Argentine mobile number, or raise ValueError.

    Accepted: `+5492615551234`, `54 261 555-1234`, `2615551234`, `0261 15-555-1234` and similar.
    Anything else is rejected: a number that is not Argentine must never collapse into a +549 one.
    """
    text = raw.strip()
    if not _ALLOWED.fullmatch(text):
        raise ValueError("invalid phone")
    if "+" in text[1:]:
        raise ValueError("invalid phone")  # "+" only means "international" as the first character
    digits = re.sub(r"[^0-9]", "", text)

    if digits.startswith("54") and len(digits) in (12, 13):
        national = digits[2:]
        if national.startswith("9") and len(national) == 11:
            national = national[1:]
        elif len(national) != 10 or national.startswith("9"):
            # A 10-digit national part starting with 9 is "54 9" one digit short: area codes never
            # start with 9, so it must not be read as a mobile number.
            raise ValueError("invalid phone")
    else:
        if "+" in text:
            raise ValueError("invalid phone")  # an international number that is not +54
        trunk = digits.startswith("0")
        national = digits[1:] if trunk else digits
        if trunk and len(national) == 12:
            # Domestic mobile format: 0, area code, then "15", then the subscriber number.
            for area_len in (2, 3, 4):
                if national[area_len : area_len + 2] == "15":
                    national = national[:area_len] + national[area_len + 2 :]
                    break
        if len(national) != 10:
            raise ValueError("invalid phone")

    if national[0] == "0":
        raise ValueError("invalid phone")
    return f"+549{national}"
