def shipping(total, express=False):
    if express:
        return 12
    if total >= 50:
        return 0
    return 5
