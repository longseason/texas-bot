"""Card encoding.

Server JSON card  <->  int 0..51  <->  treys int.

int layout: rank_index * 4 + suit_index, rank_index 0 = deuce ... 12 = ace.
"""

from treys import Card

SUIT_IDX = {"hearts": 0, "diamonds": 1, "clubs": 2, "spades": 3}
SUIT_CHR = "hdcs"                # index -> treys suit char (matches SUIT_IDX)
RANK_CHR = "23456789TJQKA"       # rank_index -> char

FULL_DECK = tuple(range(52))

# Pre-computed lookup so the Monte Carlo inner loop never calls Card.new().
TREYS = tuple(Card.new(RANK_CHR[c // 4] + SUIT_CHR[c % 4]) for c in FULL_DECK)


def rank(c):
    return c // 4


def suit(c):
    return c % 4


def _rank_from_server(raw):
    """Server ranks are ints 2..14, but be lenient with strings ('10', 'K', 'T')."""
    if isinstance(raw, int):
        return raw
    s = str(raw).upper()
    if s.isdigit():
        return int(s)
    return {"T": 10, "J": 11, "Q": 12, "K": 13, "A": 14}[s]


def to_int(card):
    """Server card dict -> int 0..51, or None if hidden/empty/malformed."""
    if not card or card.get("rank") in (None, "?") or card.get("suit") in (None, "?"):
        return None
    try:
        r = _rank_from_server(card["rank"]) - 2
        s = SUIT_IDX[str(card["suit"]).lower()]
    except (KeyError, ValueError):
        return None
    if not 0 <= r <= 12:
        return None
    return r * 4 + s


def from_str(s):
    """'As', 'Td', '10h' -> int.  Handy for tests and tools."""
    s = s.strip()
    r, su = s[:-1].upper(), s[-1].lower()
    if r == "10":
        r = "T"
    return RANK_CHR.index(r) * 4 + SUIT_CHR.index(su)


def to_str(c):
    return RANK_CHR[c // 4] + SUIT_CHR[c % 4]


def parse_cards(cards):
    out = []
    for c in cards or []:
        v = to_int(c)
        if v is not None:
            out.append(v)
    return out


def parse_hole(player):
    """Player dict -> [c1, c2] or None if not dealt / hidden."""
    out = parse_cards(player.get("hole_cards"))
    return out if len(out) == 2 else None
