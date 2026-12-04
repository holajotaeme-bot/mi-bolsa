"""Descarga cotizaciones de Yahoo Finanzas y regenera data.txt para el panel Mi bolsa.

Se ejecuta en GitHub Actions (ver .github/workflows/update.yml). Si un valor falla,
se conserva su bloque anterior de data.txt, así la web nunca se queda vacía.
"""
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data.txt"

TICKERS = [
    ("^IBEX", "IBEX 35"),
    ("BBVA.MC", "Banco Bilbao Vizcaya Argentaria"),
    ("SAN.MC", "Banco Santander"),
    ("ITX.MC", "Inditex"),
    ("ACS.MC", "ACS"),
    ("IDR.MC", "Indra"),
    ("BKT.MC", "Bankinter"),
    ("REP.MC", "Repsol"),
    ("NVDA", "NVIDIA"),
    ("VRSN", "VeriSign"),
    ("FTNT", "Fortinet"),
    ("ATEN", "A10 Networks"),
    ("GC=F", "Oro (onza, futuro COMEX)"),
    ("0P00006TV8.F", "Vanguard U.S. 500 Stock Index EUR Hedged Acc"),
    ("^GSPC", "S&P 500"),
]

IBEX35 = ["ACS", "ACX", "AENA", "AMS", "ANA", "ANE", "BBVA", "BKT", "CABK", "CLNX", "COL",
          "ELE", "ENG", "FDR", "FER", "GRF", "IAG", "IBE", "IDR", "ITX", "LOG", "MAP", "MRL",
          "MTS", "NTGY", "PUIG", "RED", "REP", "ROVI", "SAB", "SAN", "SCYR", "SLR", "TEF", "UNI"]

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}


def chart(sym, rng, interval):
    q = urllib.parse.quote(sym, safe="")
    last = None
    for host in ("query1", "query2"):
        url = f"https://{host}.finance.yahoo.com/v8/finance/chart/{q}?range={rng}&interval={interval}"
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=20) as r:
                    j = json.load(r)
                return j["chart"]["result"][0]
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1.5)
    raise RuntimeError(f"{sym} {rng}: {last}")


def fmt(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    v = float(f"{x:.4g}")
    return str(int(v)) if v.is_integer() else repr(v)


def raw(x):
    if x is None:
        return ""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def rows(res, with_vol=False):
    q = res["indicators"]["quote"][0]
    out = []
    for k, t in enumerate(res.get("timestamp") or []):
        c = q["close"][k]
        if c is None:
            continue
        d = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        if with_vol:
            out.append((d, c, q["volume"][k] or 0))
        else:
            out.append((d, c))
    # keep the last value per date (Yahoo can repeat today's bar)
    dedup = {}
    for r in out:
        dedup[r[0]] = r
    return [dedup[k] for k in sorted(dedup)]


def pack(arr):
    def days(a, b):
        return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days
    parts, prev = [], arr[0][0]
    for i, r in enumerate(arr):
        g = days(prev, r[0]) if i else 0
        prev = r[0]
        parts.append(("" if g == 1 else str(g)) + ":" + fmt(r[1]))
    return arr[0][0] + "~" + " ".join(parts)


def avg(a):
    return sum(a) / len(a) if a else 0


def block(sym, name):
    d = chart(sym, "1y", "1d")
    m = chart(sym, "10y", "1mo")
    meta = d["meta"]
    dr = rows(d, True)
    mr = rows(m)
    p = meta.get("regularMarketPrice") or dr[-1][1]
    mt = meta.get("regularMarketTime")
    if dr and mt:
        today = datetime.fromtimestamp(mt, timezone.utc).strftime("%Y-%m-%d")
        if dr[-1][0] == today:
            dr[-1] = (today, p, dr[-1][2])
        elif dr[-1][0] < today:
            dr.append((today, p, meta.get("regularMarketVolume") or 0))
    c = [r[1] for r in dr]
    vol = [r[2] for r in dr]
    ma = lambda n: avg(c[-n:]) if len(c) >= n else None  # noqa: E731
    g = l = 0.0
    for i in range(len(c) - 14, len(c)):
        diff = c[i] - c[i - 1]
        if diff > 0:
            g += diff
        else:
            l -= diff
    rsi = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    fields = [sym.replace("=", "_"), name, meta.get("currency", ""), raw(p), raw(meta.get("chartPreviousClose")),
              raw(meta.get("fiftyTwoWeekHigh")), raw(meta.get("fiftyTwoWeekLow")),
              raw(meta.get("regularMarketDayHigh")), raw(meta.get("regularMarketDayLow")),
              raw(meta.get("regularMarketVolume")), str(meta.get("regularMarketTime", "")),
              fmt(ma(50)), fmt(ma(200)), str(round(rsi)),
              str(round(avg(vol[-21:-1]))), str(round(avg(vol[-51:-1])))]
    v_line = " ".join(str(round(x / 1000)) for x in vol[-60:]) if any(vol) else "0"
    return "\n".join(["#" + "|".join(fields), "D " + pack(dr), "V " + v_line, "M " + pack(mr)])


def turnover():
    tot = {}
    ok = 0
    for c in IBEX35:
        try:
            res = chart(c + ".MC", "1y", "1d")
        except Exception as e:  # noqa: BLE001
            print("turnover skip", c, e)
            continue
        ok += 1
        for d, close, v in rows(res, True):
            tot[d] = tot.get(d, 0) + close * v
    if ok < 30:
        raise RuntimeError(f"turnover: only {ok} constituents")
    arr = [(d, tot[d] / 1e6) for d in sorted(tot)]
    return "#TURNOVER\nD " + pack(arr)


def old_blocks():
    blocks, key = {}, None
    if not DATA.exists():
        return blocks
    for line in DATA.read_text().splitlines():
        if line.startswith("#GEN|"):
            continue
        if line.startswith("#FX|"):
            blocks["FX"] = line
            key = None
            continue
        if line.startswith("#"):
            key = "TURNOVER" if line == "#TURNOVER" else line[1:].split("|")[0]
            blocks[key] = line
            continue
        if key:
            blocks[key] += "\n" + line
    return blocks


def main():
    old = old_blocks()
    out, fails = [], 0
    for sym, name in TICKERS:
        key = sym.replace("=", "_")
        try:
            out.append(block(sym, name))
        except Exception as e:  # noqa: BLE001
            fails += 1
            print("FAIL", sym, e)
            if key in old:
                out.append(old[key])
    try:
        out.append(turnover())
    except Exception as e:  # noqa: BLE001
        fails += 1
        print("FAIL turnover", e)
        if "TURNOVER" in old:
            out.append(old["TURNOVER"])
    try:
        fx = chart("EURUSD=X", "5d", "1d")["meta"]["regularMarketPrice"]
        out.append(f"#FX|{fx}")
    except Exception as e:  # noqa: BLE001
        print("FAIL fx", e)
        out.append(old.get("FX", "#FX|1.08"))
    if fails == len(TICKERS) + 1:
        raise SystemExit("Yahoo no respondió: se conserva data.txt")
    out.insert(0, f"#GEN|{int(time.time())}")
    DATA.write_text("\n".join(out) + "\n")
    print("ok, fallos:", fails)


if __name__ == "__main__":
    main()
