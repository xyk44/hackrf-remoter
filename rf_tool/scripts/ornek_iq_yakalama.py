from pathlib import Path

cihazlar = rf.devices()
if not cihazlar:
    print("Gerçek HackRF bulunamadı. Bu örnek bağlı bir HackRF cihazı gerektirir.")
else:
    print(f"Bulunan cihaz: {cihazlar[0]['board_id']} ({cihazlar[0]['serial']})")
    hedef_dosya = Path.home() / "iq_433_92mhz.iq"
    rf.stop()
    rf.sleep(0.5)
    ok = rf.capture_iq(
        str(hedef_dosya),
        freq_mhz=433.92,
        sample_rate_mhz=2.0,
        duration_s=1.0,
        lna_gain=24,
        vga_gain=24,
        amp_enabled=False,
    )
    print("Sonuç:", "BAŞARILI" if ok else "BAŞARISIZ")
