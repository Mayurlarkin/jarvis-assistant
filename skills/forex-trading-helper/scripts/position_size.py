"""Position-size calculator for the forex-trading-helper skill.

Example:
  python position_size.py --balance 1000 --risk-pct 1 --pair EURUSD --entry 1.1000 --stop 1.0950 --target 1.1100

It assumes a USD account unless you pass --pip-value (what 1 pip is worth, in your account
currency, for 1 standard lot of 100,000 units). The result is an approximation: always confirm
with your broker's own calculator before trading.
"""
import argparse
import math
import sys

UNITS_PER_LOT = 100_000


def main():
    p = argparse.ArgumentParser(description="How big should the position be so a stop-out loses only X% of the account?")
    p.add_argument("--balance", type=float, required=True, help="account balance")
    p.add_argument("--risk-pct", type=float, required=True, help="percent of the balance to risk, e.g. 1")
    p.add_argument("--entry", type=float, required=True, help="entry price")
    p.add_argument("--stop", type=float, required=True, help="stop-loss price")
    p.add_argument("--target", type=float, help="optional take-profit price (for reward:risk)")
    p.add_argument("--pair", default="", help="six-letter pair such as EURUSD or USDJPY")
    p.add_argument("--pip-size", type=float, help="price size of one pip (default 0.0001, or 0.01 for JPY pairs)")
    p.add_argument("--pip-value", type=float, help="value of one pip for one standard lot, in account currency")
    a = p.parse_args()

    if a.balance <= 0 or a.risk_pct <= 0 or a.risk_pct > 100 or a.entry <= 0 or a.stop <= 0:
        sys.exit("Error: balance, risk-pct, entry and stop must be positive numbers (risk-pct up to 100).")
    if a.entry == a.stop:
        sys.exit("Error: entry and stop are the same price, so there is no stop distance.")

    pair = a.pair.upper().replace("/", "")
    base, quote = (pair[:3], pair[3:]) if len(pair) == 6 else ("", "")

    pip_size = a.pip_size or (0.01 if quote == "JPY" else 0.0001)
    if a.pip_size is None and not quote:
        sys.exit("Error: give a six-letter --pair (like EURUSD) or pass --pip-size and --pip-value.")

    note = ""
    if a.pip_value is not None:
        pip_value = a.pip_value
    elif quote == "USD":
        pip_value = pip_size * UNITS_PER_LOT  # already in USD
        note = "assuming a USD account"
    elif base == "USD":
        pip_value = pip_size * UNITS_PER_LOT / a.entry  # converted to USD at the entry price
        note = "assuming a USD account, converted at the entry price"
    else:
        sys.exit(f"Error: for {pair or 'this instrument'} please pass --pip-value (value of 1 pip per standard lot in your account currency).")
    if pip_value <= 0:
        sys.exit("Error: pip value must be positive.")

    risk_amount = a.balance * a.risk_pct / 100
    stop_pips = abs(a.entry - a.stop) / pip_size
    lots = risk_amount / (stop_pips * pip_value)
    # Round DOWN to 0.01 lot so the real risk never exceeds the plan. The inner round() removes tiny
    # floating-point noise (otherwise 0.02 can come out as 0.0199999... and drop to 0.01).
    lots_rounded = math.floor(round(lots * 100, 6)) / 100
    actual_risk = lots_rounded * stop_pips * pip_value

    direction = "long (buy)" if a.stop < a.entry else "short (sell)"
    print(f"Direction implied by the stop: {direction}")
    print(f"Risk amount: {risk_amount:.2f} ({a.risk_pct:g}% of {a.balance:,.2f})")
    print(f"Stop distance: {stop_pips:.1f} pips")
    print(f"Pip value per standard lot: {pip_value:.4f}" + (f" ({note})" if note else ""))
    print(f"Exact size: {lots:.4f} lots")
    print(f"Position size (rounded down): {lots_rounded:.2f} lots ({int(lots_rounded * UNITS_PER_LOT):,} units)")
    if lots_rounded == 0:
        print("Warning: the exact size is below 0.01 lot, the usual minimum. The stop is too wide for this risk amount.")
    print(f"Risk if the stop is hit: about {actual_risk:.2f}")

    if a.target is not None:
        if (a.target > a.entry) != (a.stop < a.entry):
            print("Warning: the target is on the same side as the stop. Check your prices.")
        else:
            print(f"Reward:risk = {abs(a.target - a.entry) / abs(a.entry - a.stop):.2f} : 1")

    if a.risk_pct > 2:
        print("Note: risking more than 2% per trade is aggressive. Make sure that is part of your written plan.")
    print("Approximate: confirm the pip value with your broker's calculator before trading.")


if __name__ == "__main__":
    main()
