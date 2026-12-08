"""'Needs your attention' items for the home page: renewals that are due and conditions still open."""

from datetime import date

from app.engine.renewal import renewal_status
from app.models import Alert, CustomerPolicy, RenewalInput, SavedPolicy

ORDER = {"bad": 0, "warn": 1, "info": 2, "good": 3}
DUE_DAYS = 30


def build_alerts(health: list[SavedPolicy], customers: list[CustomerPolicy], today: date | None = None) -> list[Alert]:
    today = today or date.today()
    out: list[Alert] = []
    for p in health:
        r = renewal_status(RenewalInput(terms=p.terms), today)
        if r.status in ("due_soon", "grace", "lapsed"):
            out.append(Alert(level="warn" if r.status == "due_soon" else "bad", title=f"{p.name}: renewal",
                             text=r.headline, tab="policies"))
    for p in customers:
        if p.status != "in_force":
            continue
        name = f"{p.product_name} {p.number}"
        days = (p.period_end - today).days
        if p.line != "travel" and 0 <= days <= DUE_DAYS:
            out.append(Alert(level="warn", title=f"{name}: renewal due",
                             text=f"{p.holder}'s policy ends on {p.period_end:%d %b %Y}, in {days} days.", tab="policies"))
        elif p.line != "travel" and days < 0:
            out.append(Alert(level="bad", title=f"{name}: ended",
                             text=f"It ended on {p.period_end:%d %b %Y}: renew it to stay covered.", tab="policies"))
        out += [Alert(level="info", title=f"{name}: open condition", text=c, tab="policies") for c in p.conditions]
    return sorted(out, key=lambda a: ORDER[a.level])
