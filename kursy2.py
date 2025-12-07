#!/usr/bin/env python3
"""
kursy2.py — porównanie SOL: Bitget (SOL/USDT) vs Bitvavo (SOL/EUR)
+ szacunek wyniku po opłatach dla kwot 100 / 200 / 300 / 500 / 700 / 900 EUR
"""

import argparse, requests
from colorama import init, Fore, Style
init(autoreset=True)

BITGET_SYMBOL = "SOLUSDT"
BITVAVO_SOLEUR = "SOL-EUR"
HEADERS = {"User-Agent": "kursy2/clean"}
TIMEOUT = 9

BITGET_TRADE_FEE = 0.001
BITVAVO_TRADE_FEE = 0.0025
ASSUMED_SLIPPAGE = 0.001
WITHDRAW_FEE_SOL = 0.0055
NETWORK_FEE_SOL = 0.0005
AMOUNTS_EUR = [100, 200, 300, 500, 700, 900]

def get_bitget_best():
    try:
        url = "https://api.bitget.com/api/v2/spot/market/orderbook?symbol=SOLUSDT&type=step0&limit=5"
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT).json()
        bids, asks = r["data"]["bids"], r["data"]["asks"]
        return float(bids[0][0]), float(asks[0][0])
    except Exception as e:
        print("Błąd Bitget:", e)
        return None, None

def get_bitvavo_best():
    try:
        url = "https://api.bitvavo.com/v2/ticker/book?market=SOL-EUR"
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT).json()
        return float(r["bid"]), float(r["ask"])
    except Exception as e:
        print("Błąd Bitvavo:", e)
        return None, None

def fetch_eurusdt(manual=None):
    if manual:
        return float(manual), "manual"
    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=EURUSDT", timeout=TIMEOUT).json()
        return float(r["price"]), "binance:EURUSDT"
    except Exception:
        pass
    try:
        r = requests.get("https://api.kraken.com/0/public/Ticker?pair=USDTEUR", timeout=TIMEOUT).json()
        data = r["result"]; key = list(data.keys())[0]
        eur = 1 / float(data[key]["c"][0])
        return eur, "kraken:USDTEUR(invert)"
    except Exception:
        pass
    try:
        r = requests.get("https://www.bitstamp.net/api/v2/ticker/usdteur/", timeout=TIMEOUT).json()
        eur = 1 / float(r["last"])
        return eur, "bitstamp:usdteur(invert)"
    except Exception:
        pass
    try:
        r = requests.get("https://api.exchange.coinbase.com/products/USDT-EUR/ticker", timeout=TIMEOUT).json()
        eur = 1 / float(r["price"])
        return eur, "coinbase:USDT-EUR(invert)"
    except Exception:
        pass
    raise RuntimeError("Brak kursu EUR→USDT — użyj -e.")

def colorize(txt, kind):
    if kind == "good": return Fore.LIGHTGREEN_EX + txt + Style.RESET_ALL
    if kind == "warn": return Fore.LIGHTYELLOW_EX + txt + Style.RESET_ALL
    if kind == "bad": return Fore.CYAN + txt + Style.RESET_ALL
    return txt

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-e", "--eurusdt", type=float, help="ręczny kurs EUR→USDT (np. 1.17)")
    args = ap.parse_args()

    bg_bid, bg_ask = get_bitget_best()
    bv_bid_eur, bv_ask_eur = get_bitvavo_best()
    if None in (bg_bid, bg_ask, bv_bid_eur, bv_ask_eur):
        print(colorize("Brak danych z API.", "bad"))
        return

    eurusdt, src = fetch_eurusdt(args.eurusdt)
    bv_bid_usdt = bv_bid_eur * eurusdt
    bv_ask_usdt = bv_ask_eur * eurusdt

    print(f"EUR→USDT: {eurusdt:.6f}  źródło: {src}")
    print(f"Bitget  SOL/USDT bid/ask: {bg_bid:.4f} / {bg_ask:.4f}")
    print(f"Bitvavo SOL/EUR→USDT bid/ask: {bv_bid_usdt:.4f} / {bv_ask_usdt:.4f}")

    diff_pct = (bv_bid_usdt / bg_ask - 1) * 100
    sign = "good" if diff_pct > 0 else ("bad" if diff_pct < 0 else "warn")
    print(colorize(f"Różnica brutto: {diff_pct:.3f}%", sign))

    fees_pct_total = (BITGET_TRADE_FEE + BITVAVO_TRADE_FEE + ASSUMED_SLIPPAGE) * 100
    net_pct = diff_pct - fees_pct_total
    sol_eur = bg_ask / eurusdt
    fixed_eur = (WITHDRAW_FEE_SOL + NETWORK_FEE_SOL) * sol_eur

    print(f"Założone fee %: razem {fees_pct_total:.2f}%")
    print(f"Stała opłata wypłaty: ~{WITHDRAW_FEE_SOL+NETWORK_FEE_SOL:.6f} SOL ≈ {fixed_eur:.2f} EUR")

    print("\nSzacunek po opłatach:")
    print(f"{'Kwota EUR':>10} | {'Brutto %':>8} | {'Netto %':>8} | {'Netto EUR':>10}")
    print("-" * 45)

    for amt in AMOUNTS_EUR:
        gross = amt * diff_pct / 100
        net = amt * net_pct / 100 - fixed_eur
        kind = "good" if net > 0.5 else ("warn" if -0.5 <= net <= 0.5 else "bad")
        print(colorize(f"{amt:>10} | {diff_pct:>8.3f} | {net_pct:>8.3f} | {net:>10.2f}", kind))
    input ("enter...")
if __name__ == "__main__":
    main()

