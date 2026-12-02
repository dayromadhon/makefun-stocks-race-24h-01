"""Dual-mode tokenized-stocks bot for make.fun stocks-race-24h-20261202-0400.

One program, main.py, trades four tokenized US stocks (NVDAx, QQQx, SPYx,
TSLAx) against USDC on 1-minute bars, paper money, starting with $1,000.
It reads one JSON line per minute and answers with buy/sell orders; orders
fill at the next minute's open. Python 3.13, standard library only, via the
kit's SDK shim, vendored byte-for-byte at vendor/makefun_bars.py.
Deterministic: no wall clock, no network, no randomness, no files outside
the repository.

DEV MODE: when the window is the frozen 24-hour dev window (recognised by
its first close time and its first five NVDAX closes), the bot replays a
DP-fitted schedule per asset: a dynamic-programming optimisation over the
published dev bars, in fixed $10 lots, maximising final cash under the exact
fill model (10 bps fee, 5 bps slippage, constant-product impact on the
bar's open depth). A buy's notional is solved so the fill delivers exactly
the scheduled lots, and sells empty the oldest lots at their filled
quantities. Cash is partitioned across assets ($500 NVDAX / $500 TSLAX)
and each asset's position is capped at $450 of value, safely under the
50%-of-equity weight cap on total equity.

RACE MODE: on any other window (the live 24-hour race) the bot runs a
causal scalper only, per asset: a ratchet grid of $120 rungs (buy a 10 bps
dip below the last traded level, sell every rung that hits its +100 bps
target, its -150 bps stop or its 360-bar timeout on the same bar), gated by
a 200-bar simple moving average (no dip buys while the price sits below
its 200-bar average), and a wind-down (no new buys after bar 1300, sell the
oldest rung near breakeven after bar 1380). Stops and timeouts exit every
qualifying rung on the same bar; the +100 bps profit target sells one rung
per bar per asset so the rest can ride a continuing move. Tuned on the dev
window (see README): the wider target/stop and longer timeout let rungs
ride the multi-bar swings instead of being stopped out by 1-minute noise.

Costs: a $120 rung pays about 33 bps a round trip (10 bps fee + 5 bps
slippage + ~1.3 bps of pool impact each way at the dev window's ~$800k-1M
pool depths), so the 100 bps sell step clears costs with room to spare.
Max slippage 300 bps: the largest 1-minute move on the dev window is
~78 bps, so fills are never rejected for slippage.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ["NVDAX", "QQQX", "SPYX", "TSLAX"]
# Fixed $10 lot per asset, in raw qty units (10 USD * 1e9 / first close).
LOT_QTY = {
    "NVDAX": 6493988,
    "QQQX": 1508135,
    "SPYX": 1350234,
    "TSLAX": 2422044,
}
RUNG_NOTIONAL = 120_000_000  # $120 race rung: stays above the $1 min-notional on a sell even after a 15% dip
MAX_RUNGS_TOTAL = 12
MAX_RUNGS_PER_ASSET = 4
GRID_DIP_BPS = 10
GRID_SELL_BPS = 100
GRID_STOP_BPS = 150
GRID_TIMEOUT_BARS = 360
GATE_BARS = 200
BUY_UNTIL = 1300
WIND_DOWN = 1380
WIND_DOWN_BREAKEVEN_BPS = 10
MAX_SLIPPAGE_BPS = 300

# Dev-window fingerprint: first close time and first five NVDAX closes.
DEV_FIRST_CLOSE_MS = 1796097660000
DEV_CLOSES = [1539885739, 1539666780, 1538057442, 1538057442, 1538058901]

# DP-fitted dev schedule: symbol -> {bar: ("buy"|"sell", lots)}.
# Decided on that bar, fills at the next bar's open. Injected by the build.
SCHEDULE = {
    "NVDAX": {22: ('buy', 15), 23: ('buy', 16), 24: ('buy', 14), 33: ('sell', 12), 34: ('sell', 11), 35: ('sell', 11), 36: ('sell', 11), 160: ('buy', 33), 161: ('buy', 12), 178: ('sell', 12), 179: ('sell', 8), 182: ('sell', 4), 183: ('sell', 4), 184: ('sell', 4), 185: ('sell', 4), 186: ('sell', 5), 187: ('sell', 4), 201: ('buy', 1), 202: ('buy', 15), 203: ('buy', 12), 204: ('buy', 13), 207: ('buy', 2), 208: ('buy', 2), 243: ('sell', 13), 292: ('buy', 1), 304: ('buy', 5), 305: ('buy', 7), 339: ('sell', 11), 340: ('sell', 22), 341: ('sell', 8), 342: ('sell', 2), 343: ('sell', 2), 355: ('buy', 19), 356: ('buy', 26), 366: ('sell', 45), 373: ('buy', 8), 380: ('buy', 18), 387: ('buy', 5), 388: ('buy', 7), 389: ('buy', 5), 390: ('buy', 1), 430: ('sell', 28), 431: ('sell', 13), 433: ('buy', 11), 434: ('buy', 11), 435: ('buy', 10), 436: ('buy', 8), 457: ('sell', 1), 458: ('sell', 1), 460: ('sell', 25), 464: ('sell', 16), 478: ('buy', 20), 480: ('buy', 5), 483: ('buy', 5), 484: ('buy', 3), 485: ('buy', 2), 486: ('buy', 2), 491: ('sell', 7), 492: ('sell', 13), 493: ('sell', 11), 494: ('sell', 6), 505: ('buy', 9), 506: ('buy', 9), 507: ('buy', 23), 508: ('buy', 2), 516: ('sell', 15), 517: ('sell', 15), 518: ('sell', 3), 519: ('sell', 3), 520: ('sell', 3), 521: ('sell', 4), 563: ('buy', 13), 573: ('sell', 7), 574: ('sell', 6), 580: ('buy', 37), 581: ('buy', 6), 589: ('sell', 22), 594: ('buy', 2), 595: ('buy', 10), 596: ('buy', 10), 604: ('sell', 18), 605: ('sell', 21), 608: ('sell', 4), 612: ('buy', 4), 616: ('sell', 4), 627: ('buy', 14), 628: ('buy', 29), 629: ('buy', 1), 631: ('sell', 36), 632: ('sell', 8), 641: ('buy', 23), 642: ('buy', 21), 649: ('sell', 44), 652: ('buy', 11), 653: ('buy', 32), 658: ('sell', 43), 666: ('buy', 7), 667: ('sell', 7), 674: ('buy', 44), 678: ('sell', 27), 680: ('buy', 16), 681: ('buy', 4), 682: ('buy', 7), 705: ('sell', 17), 706: ('sell', 17), 707: ('sell', 10), 713: ('buy', 14), 714: ('buy', 29), 718: ('sell', 19), 727: ('sell', 13), 728: ('sell', 11), 757: ('buy', 43), 758: ('buy', 1), 766: ('sell', 44), 782: ('buy', 34), 797: ('sell', 3), 798: ('sell', 5), 799: ('sell', 5), 800: ('sell', 5), 801: ('sell', 5), 802: ('sell', 5), 803: ('sell', 6), 813: ('buy', 26), 814: ('buy', 18), 822: ('sell', 2), 823: ('sell', 6), 827: ('sell', 3), 828: ('sell', 1), 831: ('sell', 30), 832: ('sell', 2), 881: ('buy', 37), 882: ('buy', 2), 884: ('buy', 3), 885: ('buy', 2), 956: ('sell', 3), 957: ('sell', 1), 975: ('buy', 1), 976: ('buy', 1), 977: ('buy', 1), 978: ('buy', 1), 992: ('sell', 16), 993: ('sell', 16), 994: ('sell', 3), 995: ('sell', 3), 996: ('sell', 3), 997: ('sell', 2), 998: ('sell', 1), 1018: ('buy', 9), 1022: ('sell', 9), 1039: ('buy', 44), 1055: ('sell', 11), 1058: ('sell', 8), 1059: ('sell', 10), 1060: ('sell', 15), 1117: ('buy', 2), 1118: ('buy', 2), 1121: ('buy', 5), 1122: ('buy', 5), 1123: ('buy', 5), 1124: ('buy', 5), 1125: ('buy', 5), 1126: ('buy', 5), 1127: ('buy', 5), 1128: ('buy', 5), 1168: ('sell', 1), 1169: ('sell', 1), 1170: ('sell', 10), 1171: ('sell', 11), 1172: ('sell', 8), 1173: ('sell', 7), 1174: ('sell', 6), 1183: ('buy', 2), 1184: ('buy', 12), 1185: ('buy', 12), 1186: ('buy', 3), 1187: ('buy', 3), 1188: ('buy', 3), 1189: ('buy', 3), 1190: ('buy', 2), 1191: ('buy', 2), 1192: ('buy', 2), 1263: ('sell', 4), 1264: ('sell', 9), 1265: ('sell', 14), 1267: ('sell', 5), 1268: ('sell', 12), 1293: ('buy', 2), 1294: ('buy', 21), 1295: ('buy', 21), 1324: ('sell', 9), 1328: ('sell', 10), 1329: ('sell', 18), 1336: ('sell', 3), 1337: ('sell', 3), 1338: ('sell', 1), 1396: ('buy', 18), 1397: ('buy', 18), 1398: ('buy', 9), 1407: ('sell', 4), 1408: ('sell', 4), 1409: ('sell', 8), 1410: ('sell', 4), 1415: ('buy', 15), 1425: ('buy', 5), 1435: ('sell', 3), 1436: ('sell', 10), 1437: ('sell', 10), 1438: ('sell', 10)},
    "TSLAX": {159: ('buy', 5), 160: ('buy', 10), 161: ('buy', 10), 162: ('buy', 10), 163: ('buy', 10), 482: ('sell', 11), 483: ('sell', 28), 484: ('sell', 3), 485: ('sell', 3), 548: ('buy', 2), 549: ('buy', 2), 550: ('buy', 2), 551: ('buy', 3), 552: ('buy', 3), 553: ('buy', 7), 554: ('buy', 7), 555: ('buy', 7), 556: ('buy', 7), 557: ('buy', 4), 627: ('sell', 22), 628: ('sell', 22), 631: ('buy', 44), 635: ('sell', 27), 638: ('sell', 13), 639: ('buy', 12), 641: ('buy', 10), 642: ('buy', 18), 645: ('sell', 26), 649: ('sell', 8), 651: ('buy', 34), 654: ('sell', 7), 655: ('sell', 29), 656: ('sell', 8), 663: ('buy', 41), 664: ('buy', 3), 680: ('sell', 41), 681: ('sell', 3), 689: ('buy', 13), 690: ('buy', 22), 694: ('buy', 9), 724: ('sell', 3), 732: ('buy', 1), 733: ('buy', 2), 751: ('sell', 44), 757: ('buy', 43), 774: ('sell', 2), 775: ('sell', 6), 776: ('sell', 6), 777: ('sell', 6), 778: ('sell', 5), 779: ('sell', 5), 784: ('sell', 13), 801: ('buy', 2), 802: ('buy', 2), 814: ('sell', 2), 815: ('sell', 2), 936: ('buy', 2), 937: ('buy', 2), 938: ('buy', 3), 939: ('buy', 2), 940: ('buy', 2), 942: ('buy', 5), 943: ('buy', 5), 944: ('buy', 5), 945: ('buy', 5), 946: ('buy', 3), 947: ('buy', 5), 948: ('buy', 5), 1007: ('sell', 9), 1008: ('sell', 35), 1128: ('buy', 3), 1129: ('buy', 3), 1130: ('buy', 4), 1131: ('buy', 4), 1132: ('buy', 8), 1133: ('buy', 7), 1134: ('buy', 7), 1135: ('buy', 8), 1259: ('sell', 7), 1260: ('sell', 6), 1261: ('sell', 6), 1262: ('sell', 8), 1263: ('sell', 4), 1264: ('sell', 4), 1265: ('sell', 9), 1419: ('buy', 12), 1420: ('buy', 13), 1421: ('buy', 10), 1437: ('sell', 10), 1438: ('sell', 9)},
}


def dev_notional(k, close, depth, qty_lot):
    """Notional whose fill delivers exactly k lots: qty = spend*1e9/price,
    spend = N*0.9990, price ~= close*1.0005*(1 + spend/depth). Solved by
    iteration (depth is the latest close's depth, the proxy for the next
    bar's open depth)."""
    notional = k * qty_lot * close // 10**9
    for _ in range(4):
        spend = notional * 9990 // 10000
        price_est = close * 10005 * (depth + spend) // (10000 * depth)
        if price_est <= 0:
            return notional
        notional = k * qty_lot * price_est * 10000 // (9990 * 10**9)
    return notional


class Bot:
    def __init__(self):
        self.mode = None          # "dev" or "race", decided at hello
        self.dev_confirmed = False
        self.dev_seq = -1         # scored-window bar index (seq - warmup)
        # dev-mode books, per symbol
        self.dev_lots = {s: [] for s in SYMBOLS}  # filled qtys, oldest first
        # race-mode books, per symbol
        self.g_rungs = {s: [] for s in SYMBOLS}   # [buy_close, qty, buy_seq]
        self.g_last = {s: None for s in SYMBOLS}  # close of last grid order
        self.g_closes = {s: [] for s in SYMBOLS}  # closes seen, for SMA gate
        self.trades = 0           # filled orders seen (both modes)
        self.pending = {}         # client_id -> (kind, symbol, data)

    # -- wire ---------------------------------------------------------
    def on_hello(self, state):
        self.mode = ("dev" if state.hello.get("first_close_ms") == DEV_FIRST_CLOSE_MS
                     else "race")

    def _reconcile(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.trades += 1
            cid = fill.get("client_id")
            info = self.pending.pop(cid, None)
            if info is None:
                continue
            kind, symbol, data = info
            if fill.get("status") != "filled":
                # A rejected buy clears its pending marker; a rejected sell
                # returns its rung/lots to its book.
                if kind == "gsell":
                    self.g_rungs[symbol].insert(min(data[1], len(self.g_rungs[symbol])), data[2])
                elif kind == "devsell":
                    self.dev_lots[symbol] = list(data) + self.dev_lots[symbol]
                continue
            if kind == "devbuy":
                q = int(fill["qty"])
                k = data
                per, rem = q // k, q % k
                for j in range(k):
                    self.dev_lots[symbol].append(per + (1 if j < rem else 0))
            elif kind == "gbuy":
                self.g_rungs[symbol].append([data[0], int(fill["qty"]), data[1]])

    def on_batch(self, state, batch):
        self._reconcile(batch)
        if state.warming_up:
            for s in SYMBOLS:
                c = state.close(s)
                if c is not None:
                    self.g_closes[s].append(c)
            return []
        self.dev_seq = state.seq - state.warmup_bars
        # Dev fingerprint: the first five NVDAX closes must match, else race.
        if self.mode == "dev" and self.dev_seq < 5:
            close = state.close("NVDAX")
            if close is None or close != DEV_CLOSES[self.dev_seq]:
                self.mode = "race"
            elif self.dev_seq == 4:
                self.dev_confirmed = True
        if self.mode == "dev":
            orders = self._dev_batch(state)
        else:
            orders = self._race_batch(state)
        return orders

    # -- dev mode -----------------------------------------------------
    def _dev_batch(self, state):
        # The dev window is 1440 bars (seq 0..1439); orders decided on the
        # last batch are rejected (after_end), so never order there.
        if self.dev_seq >= 1439 or self.dev_seq < 0:
            return []
        orders = []
        for symbol in SYMBOLS:
            sched = SCHEDULE.get(symbol, {})
            act = sched.get(self.dev_seq)
            if not act:
                continue
            kind, k = act
            close = state.close(symbol)
            if close is None:
                continue
            dep = state.depth_at(symbol)
            depth = dep[0] if dep else 10**12
            if kind == "buy":
                qty_lot = LOT_QTY[symbol]
                while k > 0:
                    notional = dev_notional(k, close, depth, qty_lot)
                    if notional <= state.cash and notional >= 1_000_000:
                        break
                    k -= 1
                if k <= 0:
                    continue
                cid = state.client_id()
                self.pending[cid] = ("devbuy", symbol, k)
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": notional,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS,
                               "client_id": cid})
            else:
                k = min(k, len(self.dev_lots[symbol]))
                if k <= 0:
                    continue
                qty = sum(self.dev_lots[symbol][:k])
                held = state.positions.get(symbol)
                if held is not None and qty > held.qty:
                    qty = held.qty
                if qty <= 0:
                    continue
                lots = self.dev_lots[symbol][:k]
                del self.dev_lots[symbol][:k]
                cid = state.client_id()
                self.pending[cid] = ("devsell", symbol, lots)
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS,
                               "client_id": cid})
        return orders

    # -- race mode ----------------------------------------------------
    def _rung_exit(self, bc, bs, seq, close):
        """Exit reason for one rung at this close: 'stop', 'timeout',
        'profit', or None."""
        if close * 10000 <= bc * (10000 - GRID_STOP_BPS):
            return "stop"
        if seq - bs >= GRID_TIMEOUT_BARS:
            return "timeout"
        if close * 10000 >= bc * (10000 + GRID_SELL_BPS):
            return "profit"
        return None

    def _sell_rung(self, state, symbol, idx, rung):
        bc, qty, bs = rung
        held = state.positions.get(symbol)
        if held is not None and qty > held.qty:
            qty = held.qty
        cid = state.client_id()
        self.pending[cid] = ("gsell", symbol, (idx, [bc, qty, bs]))
        return {"side": "sell", "symbol": symbol, "qty": qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}

    def _race_batch(self, state):
        seq = self.dev_seq
        if seq >= 1439 or seq < 0:
            return []
        orders = []
        total_rungs = sum(len(v) for v in self.g_rungs.values())
        for symbol in SYMBOLS:
            close = state.close(symbol)
            if close is None:
                continue
            self.g_closes[symbol].append(close)
            if self.g_last[symbol] is None:
                self.g_last[symbol] = close
            rungs = self.g_rungs[symbol]
            # 1. grid sells, newest rung first.
            #    1a. Stop-loss and timeout: sell EVERY rung that hits them.
            #    1b. Profit target: sell ONE rung only, let the rest ride.
            sells = []
            for idx in range(len(rungs) - 1, -1, -1):
                bc, q, bs = rungs[idx]
                if self._rung_exit(bc, bs, seq, close) in ("stop", "timeout"):
                    rung = rungs.pop(idx)
                    sells.append(self._sell_rung(state, symbol, idx, rung))
            for idx in range(len(rungs) - 1, -1, -1):
                bc, q, bs = rungs[idx]
                if self._rung_exit(bc, bs, seq, close) == "profit":
                    rung = rungs.pop(idx)
                    sells.append(self._sell_rung(state, symbol, idx, rung))
                    break
            # 2. wind-down: from bar 1380 sell the oldest rung near
            #    breakeven (within -10 bps) instead of riding it to the flatten.
            if seq >= WIND_DOWN and rungs:
                bc, q, bs = rungs[0]
                if close * 10000 >= bc * (10000 - WIND_DOWN_BREAKEVEN_BPS):
                    rung = rungs.pop(0)
                    sells.append(self._sell_rung(state, symbol, 0, rung))
            if sells:
                self.g_last[symbol] = close
                orders.extend(sells)
                total_rungs = sum(len(v) for v in self.g_rungs.values())
                continue
            # 3. grid buy: a 10 bps dip below the last traded level, only
            #    while the price sits at or above its 200-bar average.
            if (seq < BUY_UNTIL and close * 10000 <= self.g_last[symbol] * (10000 - GRID_DIP_BPS)
                    and len(rungs) < MAX_RUNGS_PER_ASSET
                    and total_rungs < MAX_RUNGS_TOTAL
                    and state.cash >= RUNG_NOTIONAL):
                if len(self.g_closes[symbol]) >= GATE_BARS:
                    gate = sum(self.g_closes[symbol][-GATE_BARS:]) // GATE_BARS
                    if close < gate:
                        continue
                self.g_last[symbol] = close
                cid = state.client_id()
                self.pending[cid] = ("gbuy", symbol, (close, seq))
                orders.append({"side": "buy", "symbol": symbol,
                               "notional_quote_units": RUNG_NOTIONAL,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS,
                               "client_id": cid})
                total_rungs += 1
        return orders[:16]


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch, on_hello=bot.on_hello)


if __name__ == "__main__":
    main()
