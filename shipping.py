def shipping(total, express=False):
    if total >= 50:
        return 0
    if express:
        return 12
    return 5
