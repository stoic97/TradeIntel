"""Made-up Dhan Global Transactions rows of every kind: an option, a future, a held ETF, a share
in and out the day, a share day that can't say what was held, and an MCX name in no known form.

Laid out by ``scripts/make_dhan_global_fixture.build(rows=...)``. Each figure is worked by hand
beside its row, before the reader was run.
"""

from __future__ import annotations

ETF, STEEL, POWER = "Made Up Nifty 50 ETF", "Made Up Steel Ltd", "Made Up Power Ltd"
NO_CHARGE = ("0.00",) * 7

# (day, scrip, exchange, bill, buy qty, buy value, sell qty, sell value,
#  brokerage, gst, stt, sebi, stamp, txn, other, gross amount)
OPTION = (
    "06 Apr 2026 00:00:00",
    "OPT NIFTY 09 Apr 2026 23000 CE",
    "NSE",
    "900001",
    "65",
    "6500.00",
    "65",
    "7150.00",
    "40.00",
    "7.20",
    "7.15",
    "0.01",
    "0.20",
    "2.44",
    "0.00",
    "593.00",
)
# A future (one lot of 65), bought on 6 Apr for 1495000.00 and sold for 1498250.00. Gross
# 1498250.00 - 1495000.00 = 3250.00.
FUTURE = (
    "06 Apr 2026 00:00:00",
    "FUT NIFTY 28 Apr 2026",
    "NSE",
    "900001",
    "65",
    "1495000.00",
    "65",
    "1498250.00",
    *NO_CHARGE,
    "3250.00",
)
# The ETF, bought on two days and sold on a third, as the real rows are: one side a day.
#   6 Apr: bought 10 for 2500.00 (250 each); charges 0.02 (transaction only)
#   7 Apr: bought 20 for 5100.00 (255 each); charges 0.04
#   9 Apr: sold 25 for 6500.00 (260 each); charges 0.01 GST + 0.01 SEBI + 0.05 txn
#          + 0.01 other = 0.08
# Oldest first, the sale takes 6 Apr's 10 (2500.00) and 15 of 7 Apr's 20 (5100.00 x 15/20 =
# 3825.00): one held trip of 25, from 6 Apr to 9 Apr, gross 6500.00 - 6325.00 = 175.00.
# 5 bought on 7 Apr are still held when the file ends: an open position, never a trade.
ETF_DAY_1 = (
    "06 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900011",
    "10",
    "2500.00",
    "0",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.02",
    "0.00",
    "-2500.02",
)
ETF_DAY_2 = (
    "07 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900012",
    "20",
    "5100.00",
    "0",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.00",
    "0.04",
    "0.00",
    "-5100.04",
)
ETF_DAY_3 = (
    "09 Apr 2026 00:00:00",
    ETF,
    "NSE",
    "900013",
    "0",
    "0.00",
    "25",
    "6500.00",
    "0.00",
    "0.01",
    "0.00",
    "0.01",
    "0.00",
    "0.05",
    "0.01",
    "6499.92",
)
# A share on BSE, 4 bought for 4000.00 and 4 sold for 4100.00 on 8 Apr: in and out the same
# day, gross 100.00. Charges 1.00 + 0.18 + 1.03 + 0.00 + 0.12 + 0.13 + 0.00 = 2.46.
STEEL_DAY = (
    "08 Apr 2026 00:00:00",
    STEEL,
    "BSE",
    "900014",
    "4",
    "4000.00",
    "4",
    "4100.00",
    "1.00",
    "0.18",
    "1.03",
    "0.00",
    "0.12",
    "0.13",
    "0.00",
    "97.54",
)
# 10 bought and 4 sold on one day: the file can't say whether the 4 sold were bought that day
# or held from before, so which 6 were kept overnight is not known.
POWER_DAY = (
    "08 Apr 2026 00:00:00",
    POWER,
    "NSE",
    "900015",
    "10",
    "1000.00",
    "4",
    "420.00",
    "0.00",
    "0.01",
    "0.00",
    "0.00",
    "0.00",
    "0.03",
    "0.00",
    "-580.04",
)
# A commodity's row in no form the reader knows: still not read (MCX trades no shares).
MCX_UNKNOWN = (
    "08 Apr 2026 00:00:00", "Made Up Gold Spot", "MCX", "900016", "1", "7000.00", "0", "0.00",
    *NO_CHARGE, "-7000.00",
)  # fmt: skip

ALL_KINDS = [OPTION, FUTURE, ETF_DAY_1, ETF_DAY_2, STEEL_DAY, ETF_DAY_3]
