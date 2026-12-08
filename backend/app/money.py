"""Rupee formatting with Indian digit grouping."""


def inr(value: float) -> str:
    """500000 -> 'Rs 5,00,000'; negative amounts keep their sign: -1500 -> '-Rs 1,500'."""
    whole = int(round(value))
    sign, s = ("-" if whole < 0 else ""), str(abs(whole))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return f"{sign}Rs {s}"
