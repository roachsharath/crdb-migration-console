"""python -m acme report | workload [--rate N] [--seconds S]"""
import argparse
import random
import sys
import time

from acme import db
from acme.accounts import repository as accounts
from acme.audit import repository as audit
from acme.cards import repository as cards
from acme.crm import repository as crm
from acme.hr import repository as hr
from acme.inventory import repository as inventory
from acme.loans import repository as loans
from acme.orders import repository as orders
from acme.payments import repository as payments
from acme.reporting import repository as reporting


def report():
    """Every read path once; prints a line per domain."""
    checks = {
        "crm": lambda c: (crm.customer(c, 42), crm.by_segment(c), crm.contact_channels(c, 42)),
        "accounts": lambda c: (accounts.totals_by_type(c), accounts.largest(c)),
        "payments": lambda c: (payments.daily_volume(c)[:3], payments.failure_rate(c)),
        "loans": lambda c: (loans.portfolio(c), loans.monthly_payment(c, 7)),
        "cards": lambda c: (cards.card(c, 9), cards.top_merchants(c)[:3]),
        "orders": lambda c: (orders.revenue_by_region(c)[:3], orders.with_lines(c, 1)),
        "inventory": lambda c: (len(inventory.category_tree(c)), inventory.on_hand(c, 5)),
        "hr": lambda c: (len(hr.org_chart(c)), hr.current_salary(c, 3)),
        "audit": lambda c: (audit.by_action(c),),
        "reporting": lambda c: (reporting.kpis(c)[:2], reporting.revenue_pivot(c)),
    }
    for domain, fn in checks.items():
        with db.connect(domain) as c:
            print(f"{domain:10} {str(fn(c))[:150]}")


def workload(rate, seconds):
    """Live traffic on the online-path schemas only: new payments and orders, settlements, shipping."""
    p, o = db.connect("payments"), db.connect("orders")
    max_payee = db.one(p, "SELECT MAX(payee_id) FROM payees")[0]
    t_end, n = time.time() + seconds if seconds else float("inf"), 0
    while time.time() < t_end:
        t0 = time.time()
        for _ in range(rate):
            payments.create(p, random.randint(1, 800000), random.randint(1, max_payee), random.choice(["ACH", "WIRE", "CARD", "RTP"]),
                            round(random.uniform(5, 5000), 2), "USD", f"INV-{random.randint(1, 10**8)}")
            oid = orders.create(o, random.randint(1, 500000), random.choice(["us-east", "us-west", "eu-west", "ap-south"]))
            for line in range(1, random.randint(2, 4)):
                orders.add_line(o, oid, line, random.randint(1, 50000), random.randint(1, 5), round(random.uniform(2, 300), 2))
            n += 1
        for (pid,) in payments.oldest_pending(p)[:2]:
            payments.settle(p, pid)
        for (oid,) in orders.oldest_new(o)[:2]:
            orders.ship(o, oid)
        p.commit(); o.commit()
        if n % (rate * 10) == 0:
            print(f"{time.strftime('%H:%M:%S')} {n} payments + orders written", flush=True)
        time.sleep(max(0, 1 - (time.time() - t0)))


def main():
    ap = argparse.ArgumentParser(prog="acme")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("report")
    w = sp.add_parser("workload"); w.add_argument("--rate", type=int, default=5); w.add_argument("--seconds", type=int, default=0)
    a = ap.parse_args()
    report() if a.cmd == "report" else workload(a.rate, a.seconds)


if __name__ == "__main__":
    sys.exit(main())
