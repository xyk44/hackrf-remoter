"""Örnek 3: ISM 433 MHz Hızlı Kontrol ve Anlık Görüntü.

430-440 MHz aralığına ayarlar, birkaç tarama sonrası en güçlü
sinyali işaretler ve spektrum CSV çıktısını kaydeder.
"""

from pathlib import Path

rf.clear_markers()
rf.set_range(430.0, 440.0, bin_width_hz=50_000)
rf.set_gain(lna=24, vga=24, amp=False)
rf.start()
rf.sleep(0.5)

rf.wait_sweep(timeout=5.0)
bant = rf.measure_band(433.05, 434.79)
if bant:
    print(
        f"ISM 433.05-434.79 MHz -> Pik: {bant['peak_mhz']:.3f} MHz "
        f"({bant['peak_db']:.1f} dB), SNR: {bant['snr_db']:.1f} dB"
    )
    rf.add_marker(bant["peak_mhz"], "ISM433 Pik", color="#00e5ff")

hedef = Path.home() / "ism433_snapshot.csv"
rf.save_csv(str(hedef))
