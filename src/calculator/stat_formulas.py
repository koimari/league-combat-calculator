MAX_LEVEL = 20


def growth_multiplier(level: int) -> float:
    if level < 1 or level > MAX_LEVEL:
        raise ValueError(f"Level must be between 1 and {MAX_LEVEL}, got {level}")
    return 0.7025 + 0.0175 * (level - 1)


def growth_stat(base: float, growth: float, level: int) -> float:
    return base + growth * (level - 1) * growth_multiplier(level)


ATTACK_SPEED_CAP = 3.003


def calculate_attack_speed(base_attack_speed: float, attack_speed_ratio: float, bonus_percent: float) -> float:
    return base_attack_speed + attack_speed_ratio * (bonus_percent / 100.0)


def resolve_move_speed(flat_total: float, percent_total: float) -> float:
    return apply_movement_speed_soft_caps(flat_total * (1.0 + percent_total / 100.0))


def apply_movement_speed_soft_caps(raw_speed: float) -> float:
    if raw_speed > 490:
        return raw_speed * 0.5 + 230
    if raw_speed > 415:
        return raw_speed * 0.8 + 83
    if raw_speed < 220:
        return raw_speed * 0.5 + 110
    return raw_speed


def effective_cooldown(base_cooldown: float, ability_haste: float) -> float:
    if base_cooldown <= 0:
        return 0.0
    return base_cooldown * (100.0 / (100.0 + ability_haste))
