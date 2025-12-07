#!/usr/bin/env python3
"""kursy.py — jednorazowy kalkulator USDT->SOL->(transfer)->Bitvavo->EUR

Wersja *bez* przelicznika EUR/USDT. Skrypt:
- pobiera best ask z Bitget (SOL/USDT)
- pobiera best bid z Bitvavo (SOL/EUR)
- przyjmuje wejściową kwotę w USDT (domyślnie 100 USDT)
- szacuje, ile EUR dostaniesz po pełnej ścieżce: USDT -> SOL (Bitget) -> wysyłka -> SOL->EUR (Bitvavo)
- uwzględnia: fee Bitget, fee Bitvavo, przyjęty slippage oraz stałą opłatę wypłaty SOL
- drukuje efektywny przelicznik EUR/USDT *dla tej trasy* i kolorową rekomendację progu

Użycie:
  pip install requests colorama
  python3 kursy.py --usdt 150           # policz dla 150 USDT
  python3 kursy.py --target-eur 100     # policz, ile USDT potrzeba na ~100 EUR (przy obecnych kursach)

Uwaga: wynik jest orientacyjny; kursy się zmieniają; zawsze sprawdź orderbooki przed transferem.
"""

from __future__ import annotations
import argparse
import sys
from typing import Optional, Dict
import requests

try:
    from colorama import init as colorama_init, Fore, Style
    colorama_init()
except Exception:
    class _Dummy:
        def __getattr__(self, _):
            return ""
    Fore = Style = _Dummy()

# ===================== KONFIGURACJA (edytuj wg siebie) =====================
BITGET_SYMBOL = "SOLUSDT"      # kupujesz SOL za USDT na Bitget
BITVAVO_MARKET = "SOL-EUR"     # sprzedajesz SOL za EUR na Bitvavo

# Opłaty / założenia (orientacyjne)
BITGET_TRADE_FEE   = 0.001    # 0.10% (taker). Dla maker ustaw 0.000.
BITVAVO_TRADE_FEE  = 0.0025   # 0.25%
ASSUMED_SLIPPAGE   = 0.001    # 0.10% łączny zapas na egzekucję (po obu stronach)
WITHDRAW_FEE_SOL   = 0.005    # stała opłata wypłaty SOL z Bitget (z UI)
NETWORK_FEE_SOL    = 0.0005   # opłata sieci SOL
THRESHOLD_EUR_PER_100USDT = 95.0  # próg orientacyjny: ile EUR z 100 USDT uznajesz za OK (edytowalne)

HEADERS = {"User-Agent": "kursy-once/2.0 (+you@example.com)"}
TIMEOUT = 9

# ======================== POBIERANIE KURSÓW ===============================

def get_bitget_best(symbol: str = BITGET_SYMBOL) -> Dict[str, Optional[float]]:
    try:
        url = (
            "https://api.bitget.com/api/v2/spot/market/orderbook"
            f"?symbol={symbol}&type=step0&limit=5"
        )
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json() or {}
        data = j.get("data") or {}
        asks = data.get("asks") or []
        bids = data.get("bids") or []
        best_ask = float(asks[0][0]) if asks else None
        best_bid = float(bids[0][0]) if bids else None
        return {"bid": best_bid, "ask": best_ask}
    except Exception as e:
        return {"bid": None, "ask": None, "error": str(e)}


def get_bitvavo_best(market: str = BITVAVO_MARKET) -> Dict[str, Optional[float]]:
    # próba 1: /v2/ticker/book
    try:
        url = f"https://api.bitvavo.com/v2/ticker/book?market={market}"
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json() or {}
        if isinstance(j, dict):
            bid = j.get("bid")
            ask = j.get("ask")
            if bid and ask:
                return {"bid": float(bid), "ask": float(ask)}
    except Exception:
        pass
    # próba 2: /v2/{market}/book
    try:
        url = f"https://api.bitvavo.com/v2/{market}/book"
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json() or {}
        bids = j.get("bids") or []
        asks = j.get("asks") or []
        bid = float(bids[0][0]) if bids else None
        ask = float(asks[0][0]) if asks else None
        return {"bid": bid, "ask": ask}
    except Exception as e:
        return {"bid": None, "ask": None, "error": str(e)}

# ============================ OBLICZENIA ==================================

def estimate_eur_from_usdt(usdt_in: float, bg_ask: float, bv_bid: float) -> Dict[str, float]:
    """Policz, ile EUR otrzymasz z zadanej kwoty USDT przy bieżących kursach."""
    # Kupno SOL na Bitget po ask
    sol_bought = (usdt_in / bg_ask) * (1 - BITGET_TRADE_FEE) * (1 - ASSUMED_SLIPPAGE)
    # Opłaty stałe SOL
    sol_after_withdraw = sol_bought - (WITHDRAW_FEE_SOL + NETWORK_FEE_SOL)
    if sol_after_withdraw < 0:
        sol_after_withdraw = 0.0
    # Sprzedaż SOL na Bitvavo po bid
    eur_out = sol_after_withdraw * bv_bid * (1 - BITVAVO_TRADE_FEE) * (1 - ASSUMED_SLIPPAGE)
    eur_per_usdt = eur_out / usdt_in if usdt_in > 0 else 0.0
    return {
        "sol_bought": sol_bought,
        "sol_after_withdraw": sol_after_withdraw,
        "eur_out": eur_out,
        "eur_per_usdt": eur_per_usdt,
    }


def estimate_usdt_for_target_eur(target_eur: float, bg_ask: float, bv_bid: float) -> float:
    """Odwrotne liczenie: ile USDT potrzeba, by uzyskać target EUR (przy obecnych kursach i fee)."""
    # eur_out = (usdt_in / bg_ask)*(1-a)*(1-s) - feesSOL -> * bv_bid * (1-b)*(1-s)
    # Rozwiąż dla usdt_in: usdt_in = (target_eur / (C)) + korekta dla stałego fee w SOL
    a = BITGET_TRADE_FEE
    b = BITVAVO_TRADE_FEE
    s = ASSUMED_SLIPPAGE

    coef_per_usdt = (1 - a) * (1 - s) * (bv_bid) * (1 - b) * (1 - s) / bg_ask
    # Stały ubytek SOL (withdraw/network) -> ile EUR zabiera niezależnie od USDT:
    eur_loss_fixed = (WITHDRAW_FEE_SOL + NETWORK_FEE_SOL) * bv_bid * (1 - b) * (1 - s)

    if coef_per_usdt <= 0:
        return float('inf')

    # target_eur = usdt_in * coef_per_usdt - eur_loss_fixed  => usdt_in = (target + eur_loss_fixed)/coef
    usdt_needed = (target_eur + eur_loss_fixed) / coef_per_usdt
    return usdt_needed

# ============================ NARZĘDZIA ===================================

def colorize(text: str, kind: str) -> str:
    if kind == "good":
        return Fore.GREEN + text + Style.RESET_ALL
    if kind == "warn":
        return Fore.YELLOW + text + Style.RESET_ALL
    if kind == "bad":
        return Fore.RED + text + Style.RESET_ALL
    return text

# ============================ GŁÓWNY PRZEBIEG =============================

def main():
    parser = argparse.ArgumentParser(description="USDT->SOL->(Bitvavo)->EUR jednorazowy kalkulator (bez EUR/USDT)")
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--usdt", type=float, default=100.0, help="Kwota wejściowa w USDT (domyślnie 100)")
    g.add_argument("--target-eur", type=float, help="Cel w EUR — policz, ile USDT potrzeba")
    args = parser.parse_args()

    print("== Jednorazowe sprawdzenie: Bitget (kupno SOL za USDT) -> transfer -> Bitvavo (sprzedaż SOL za EUR) ==")

    bg = get_bitget_best()
    bv = get_bitvavo_best()
    print("Bitget (kupno SOL za USDT):", bg)
    print("Bitvavo (sprzedaż SOL za EUR):", bv)

    if bg.get("ask") is None or bv.get("bid") is None:
        print(colorize("[BŁĄD] Brak danych ask/bid do porównania. Sprawdź ręcznie orderbooki.", "bad"))
        sys.exit(1)

    bg_ask = bg["ask"]
    bv_bid = bv["bid"]

    if args.target_eur is not None:
        need = estimate_usdt_for_target_eur(args.target_eur, bg_ask, bv_bid)
        print(f"Aby uzyskać około {args.target_eur:.2f} EUR, przy tych kursach potrzebujesz ~{need:.2f} USDT")
        res = estimate_eur_from_usdt(need, bg_ask, bv_bid)
        print(f"Kontrola: z {need:.2f} USDT uzyskasz ok. {res['eur_out']:.2f} EUR (efektywnie {res['eur_per_usdt']*100:.2f}% EUR / 100 USDT)")
    else:
        res = estimate_eur_from_usdt(args.usdt, bg_ask, bv_bid)
        print(f"Z {args.usdt:.2f} USDT uzyskasz około {res['eur_out']:.2f} EUR")
        print(f"Efektywny przelicznik: {res['eur_per_usdt']:.4f} EUR za 1 USDT (czyli {res['eur_per_usdt']*100:.2f} EUR za 100 USDT)")

    # Prosta, subiektywna rekomendacja (bez EUR/USDT):
    # Jeżeli z 100 USDT wychodzi mniej niż THRESHOLD_EUR_PER_100USDT EUR, to raczej słabo.
    probe = estimate_eur_from_usdt(100.0, bg_ask, bv_bid)
    eur_per_100 = probe['eur_per_usdt'] * 100
    print(f"Próba (100 USDT): ~{eur_per_100:.2f} EUR / 100 USDT")

    if eur_per_100 >= THRESHOLD_EUR_PER_100USDT + 1.0:
        print(colorize("REKOMENDACJA: korzystnie (powyżej Twojego progu).", "good"))
    elif eur_per_100 >= THRESHOLD_EUR_PER_100USDT:
        print(colorize("REKOMENDACJA: na granicy opłacalności (około progu).", "warn"))
    else:
        print(colorize("REKOMENDACJA: niekorzystnie (poniżej Twojego progu) — lepiej poczekać.", "bad"))

if __name__ == "__main__":
    main()

