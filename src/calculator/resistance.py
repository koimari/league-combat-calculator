def apply_resistance(raw_damage: float, resistance: float) -> float:
    if resistance >= 0:
        return raw_damage * (100.0 / (100.0 + resistance))
    return raw_damage * (2.0 - 100.0 / (100.0 - resistance))


def reduce_resistance(resistance: float, reduction_percent: float = 0.0, reduction_flat: float = 0.0) -> float:
    resistance -= reduction_flat
    if reduction_percent and resistance > 0:
        resistance *= 1.0 - reduction_percent / 100.0
    return resistance


def apply_magic_penetration(target_magic_resistance: float, flat_penetration: float, percent_penetration: float) -> float:
    if target_magic_resistance <= 0:
        return target_magic_resistance
    effective = target_magic_resistance * (1.0 - percent_penetration)
    effective = effective - flat_penetration
    return max(0.0, effective)


def apply_armor_penetration(
    target_armor: float,
    flat_penetration: float,
    percent_penetration: float,
    percent_bonus_penetration: float = 0.0,
    *,
    bonus_armor: float | None = None,
) -> float:
    if target_armor <= 0:
        return target_armor
    if percent_bonus_penetration > 0.0 and bonus_armor is not None:
        bonus = min(max(0.0, bonus_armor), target_armor)
        base = target_armor - bonus
        effective = base * (1.0 - percent_penetration) + bonus * (1.0 - percent_penetration) * (1.0 - percent_bonus_penetration)
    else:
        effective = target_armor * (1.0 - percent_penetration)
    effective = effective - flat_penetration
    return max(0.0, effective)


def rescale_mitigated(mitigated: float, met: float, meets: float) -> float:
    return mitigated * (apply_resistance(1.0, meets) / apply_resistance(1.0, met))
