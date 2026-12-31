"""Pure rules for winner announcements and deposit bonuses (no I/O)."""
import re
from dataclasses import dataclass

MAX_WINNERS_PER_LIST = 100

DEFAULT_WINNER_TEMPLATE = (
    "🎉 እንኳን ደስ አለዎት! 🎉\n\n"
    "🏆 አሸናፊ፦ {name}\n"
    "💰 ያሸነፉት መጠን፦ {amount} ብር\n"
    "📱 ስልክ፦ {phone}\n\n"
    "እርስዎም ይጫወቱ፣ ያሸንፉ! 🍀"
)
DEFAULT_BONUS_TEMPLATE = (
    "🎁 ልዩ የቦነስ ቀን! 🎁\n\n"
    "{min_deposit} ብር እና ከዚያ በላይ ሲያስገቡ {bonus} ቦነስ ያገኛሉ!\n\n"
    "{custom_message}\n\n"
    "ℹ️ {terms}\n"
    "አሁኑኑ ያስገቡ፦ /topup"
)

WINNER_FIELDS = ("name", "amount", "phone")
BONUS_FIELDS = ("min_deposit", "bonus", "custom_message", "terms")

# "Yonas Girma 5000 ETB +2519******89", optionally numbered/bulleted and
# optionally separated with commas, pipes or dashes.
_LINE = re.compile(
    r"^\s*(?:\d{1,3}[.)]\s+|[-•]\s+)?"
    r"(?P<name>.+?)[\s,|–-]+"
    r"(?P<amount>\d[\d,]*)(?:\.0+)?\s*(?:ETB|birr|ብር)"
    r"[\s,|–-]+(?P<phone>\+?[\d*][\d*\s-]{6,})\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Winner:
    name: str
    amount: int
    phone: str  # always masked


def mask_phone(raw: str) -> str:
    """Return a publishable phone number. A full number is masked here so it
    is never stored or posted; an already-masked one is kept as typed."""
    phone = re.sub(r"[\s-]", "", raw)
    if "*" in phone:
        if not re.fullmatch(r"(\+?251|0)?[79]\d{0,3}\*{3,}\d{2,3}", phone):
            raise ValueError("masked phone should look like +2519******89")
        return phone
    match = re.fullmatch(r"(?:\+?251|0)?([79]\d{8})", phone)
    if not match:
        raise ValueError("phone number is not a valid Ethiopian mobile number")
    local = match.group(1)
    return f"+251{local[0]}******{local[-2:]}"


def parse_winner_list(text: str) -> tuple[list[Winner], list[str]]:
    """Returns (winners, errors). Callers queue nothing if there are errors."""
    lines = [(n, l.strip()) for n, l in enumerate((text or "").splitlines(), 1) if l.strip()]
    if not lines:
        return [], ["The list is empty."]
    if len(lines) > MAX_WINNERS_PER_LIST:
        return [], [f"At most {MAX_WINNERS_PER_LIST} winners per list."]
    winners, errors = [], []
    for number, line in lines:
        match = _LINE.match(line)
        if not match:
            errors.append(f"Line {number}: expected 'Name 5000 ETB +2519******89' - got '{line[:60]}'")
            continue
        try:
            name = " ".join(match["name"].split())
            amount = int(match["amount"].replace(",", ""))
            if not 2 <= len(name) <= 64:
                raise ValueError("name must be 2-64 characters")
            if not 0 < amount <= 100_000_000:
                raise ValueError("amount is out of range")
            winners.append(Winner(name, amount, mask_phone(match["phone"])))
        except ValueError as exc:
            errors.append(f"Line {number}: {exc}")
    return winners, errors


def validate_template(template: str, allowed: tuple, required: tuple) -> str:
    template = (template or "").strip()
    if not template or len(template) > 3000:
        raise ValueError("Template must be 1-3000 characters")
    unknown = set(re.findall(r"\{(\w+)\}", template)) - set(allowed)
    if unknown:
        raise ValueError(f"Unknown placeholder: {{{sorted(unknown)[0]}}}")
    for field in required:
        if f"{{{field}}}" not in template:
            raise ValueError(f"Template must include {{{field}}}")
    return template


def render(template: str, values: dict) -> str:
    # One pass, so a "{phone}" typed inside a name is never expanded.
    text = re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), template)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def bonus_amount(deposit: int, min_deposit: int, kind: str, value: int, cap: int = 0) -> int:
    if value <= 0 or deposit < min_deposit:
        return 0
    amount = deposit * value // 100 if kind == "percent" else value
    return min(amount, cap) if cap > 0 else amount


def bonus_label(kind: str, value: int, cap: int = 0) -> str:
    if kind != "percent":
        return f"{min(value, cap) if cap > 0 else value:,} ብር"
    return f"{value}% (እስከ {cap:,} ብር)" if cap > 0 else f"{value}%"


def bonus_terms(wallet: str) -> str:
    if wallet == "main":
        return "ቦነሱ ለመጫወት ነው፤ በቀጥታ ወጪ ማድረግ አይቻልም።"
    return "ቦነሱ በቦነስ ክፍል ለመጫወት ብቻ ነው፤ ወጪ ማድረግ አይቻልም።"


DEFAULT_REFERRAL_TEMPLATE = (
    "🤝 ጓደኞችዎን ይጋብዙ፣ ይሸለሙ! 🤝\n\n"
    "ለሚጋብዙት እያንዳንዱ ጓደኛ {amount} ብር ያገኛሉ!\n"
    "{friend_rule}\n\n"
    "{custom_message}\n\n"
    "👉 የግል መጋበዣ ሊንክዎን ለማግኘት /referral ይላኩ።\n"
    "ℹ️ {terms}"
)
REFERRAL_FIELDS = ("amount", "friend_rule", "custom_message", "terms")


def friend_rule(min_deposit: int) -> str:
    if min_deposit > 0:
        return f"ጓደኛዎ ተመዝግቦ {min_deposit:,} ብር እና ከዚያ በላይ ሲያስገባ ሽልማቱ ይከፈልዎታል።"
    return "ጓደኛዎ ስልክ ቁጥሩን አጋርቶ ሲመዘገብ ሽልማቱ ይከፈልዎታል።"
