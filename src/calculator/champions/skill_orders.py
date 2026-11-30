DEFAULT_SKILL_ORDER: list[str] = ["Q", "W", "E", "Q", "Q", "R", "Q", "W", "Q", "W", "R", "W", "W", "E", "E", "R", "E", "E"]

_Q_MAX_THEN_E: list[str] = ["Q", "W", "E", "Q", "Q", "R", "Q", "E", "Q", "E", "R", "E", "E", "W", "W", "R", "W", "W"]
_Q_MAX_THEN_E_E_AT_TWO: list[str] = ["Q", "E", "W", "Q", "Q", "R", "Q", "E", "Q", "E", "R", "E", "E", "W", "W", "R", "W", "W"]
_W_MAX_THEN_Q: list[str] = ["Q", "W", "E", "W", "W", "R", "W", "Q", "W", "Q", "R", "Q", "Q", "E", "E", "R", "E", "E"]

_SKILL_ORDERS: dict[str, list[str]] = {
    "Singed": _Q_MAX_THEN_E,
    "Dr. Mundo": _Q_MAX_THEN_E,
    "Aurelion Sol": _Q_MAX_THEN_E,
    "Anivia": _Q_MAX_THEN_E_E_AT_TWO,
    "Aurora": _Q_MAX_THEN_E_E_AT_TWO,
    "Camille": _Q_MAX_THEN_E_E_AT_TWO,
    "Corki": _Q_MAX_THEN_E_E_AT_TWO,
    "Jarvan IV": _Q_MAX_THEN_E_E_AT_TWO,
    "Bel'Veth": _Q_MAX_THEN_E_E_AT_TWO,
    "Amumu": _W_MAX_THEN_Q,
    "Brand": _W_MAX_THEN_Q,
    "Briar": _W_MAX_THEN_Q,
    "Kog'Maw": _W_MAX_THEN_Q,
    "Cassiopeia": ["Q", "E", "W", "E", "E", "R", "E", "Q", "E", "Q", "R", "Q", "Q", "W", "W", "R", "W", "W"],
    "Azir": ["W", "Q", "E", "W", "W", "R", "W", "Q", "W", "Q", "R", "Q", "Q", "E", "E", "R", "E", "E"],
    "Jayce": ["Q", "W", "E", "Q", "Q", "Q", "Q", "Q", "W", "W", "W", "W", "W", "E", "E", "E", "E", "E"],
}


def get_ability_rank(ability_key: str, champion_level: int, champion_name: str = "") -> int:
    order = _SKILL_ORDERS.get(champion_name, DEFAULT_SKILL_ORDER)
    rank = 0
    for i in range(min(champion_level, len(order))):
        if order[i] == ability_key:
            rank += 1
    return rank
