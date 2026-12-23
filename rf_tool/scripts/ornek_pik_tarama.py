"""Örnek 1: Pik Tarama ve Grafik İşaretleyici.

Aktif spektrumda belirlenen eşiğin üzerindeki en güçlü tepeleri bulur,
konsola yazdırır ve canlı spektrum grafiğine sarı işaretçiler ekler.
"""

rf.clear_markers()
durum = rf.status()
print(f"Aktif mod: {durum['mode']} | Aralık: {durum['start_mhz']:.2f} - {durum['stop_mhz']:.2f} MHz")

if not durum["running"]:
    rf.start()
    rf.sleep(0.4)

# Yeni bir tarama karesi bekle
freqs, powers = rf.wait_sweep(timeout=5.0)
taban = float(np.percentile(powers, 30))
esik = taban + 12.0
print(f"Tahmini gürültü tabanı: {taban:.1f} dB | Pik eşiği: {esik:.1f} dB")

pikler = rf.find_peaks(threshold_db=esik, max_peaks=8, min_sep_mhz=0.3)
if not pikler:
    print("Eşik üzerinde sinyal bulunamadı.")
else:
    print(f"{len(pikler)} sinyal tespit edildi:")
    for i, p in enumerate(pikler, start=1):
        print(f"  {i}. {p['freq_mhz']:.3f} MHz  ->  {p['power_db']:.1f} dB")
        rf.add_marker(p["freq_mhz"], f"P{i} ({p['power_db']:.0f} dB)")
