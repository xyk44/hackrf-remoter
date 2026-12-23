"""Örnek 2: Bant Doluluk İzleyici (CSV Loglama).

Belirtilen frekans bandını 10 döngü boyunca ölçer, SNR ve doluluk
oranını konsola yazar ve sonuçları CSV dosyasına kaydeder.
"""

import csv
from datetime import datetime
from pathlib import Path

LOW_MHZ = 87.5
HIGH_MHZ = 108.0
ITERASYON = 10
OUT_CSV = Path.home() / "rf_bant_log.csv"

rf.set_range(LOW_MHZ, HIGH_MHZ)
if not rf.status()["running"]:
    rf.start()
rf.sleep(0.4)

satirlar = []
for i in range(1, ITERASYON + 1):
    if rf.should_stop():
        break
    rf.wait_sweep(timeout=5.0)
    olcum = rf.measure_band(LOW_MHZ, HIGH_MHZ, occ_margin_db=8.0)
    if olcum:
        zaman = datetime.now().strftime("%H:%M:%S")
        satirlar.append([
            zaman,
            olcum["peak_mhz"],
            olcum["peak_db"],
            olcum["avg_db"],
            olcum["snr_db"],
            round(olcum["occupied_ratio"] * 100.0, 1),
        ])
        print(
            f"[{i:02d}/{ITERASYON}] {zaman} | Pik: {olcum['peak_mhz']:.3f} MHz "
            f"({olcum['peak_db']:.1f} dB) | SNR: {olcum['snr_db']:.1f} dB | "
            f"Doluluk: %{olcum['occupied_ratio']*100:.1f}"
        )
    rf.sleep(0.4)

if satirlar:
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["zaman", "peak_mhz", "peak_db", "avg_db", "snr_db", "doluluk_yuzde"])
        w.writerows(satirlar)
    print(f"Kayıt tamamlandı: {OUT_CSV}")
