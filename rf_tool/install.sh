#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "=== RF Tool Linux Kurulumu ==="

# HackRF sistem araçlarını kontrol et
if ! command -v hackrf_info >/dev/null 2>&1; then
    echo "[!] hackrf_info bulunamadı."
    echo "    Debian/Ubuntu/Kali için: sudo apt update && sudo apt install -y hackrf libhackrf-dev python3-venv"
    echo "    Arch Linux için:         sudo pacman -S hackrf python"
    echo "    Fedora için:             sudo dnf install hackrf hackrf-devel python3"
else
    echo "[OK] hackrf_info bulundu: $(command -v hackrf_info)"
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "[HATA] python3 bulunamadı. Lütfen Python 3.10+ kurun."
    exit 1
fi

# Sanal ortam oluştur
if [ ! -d ".venv" ]; then
    echo "[*] .venv oluşturuluyor..."
    python3 -m venv .venv
fi

echo "[*] Python bağımlılıkları kuruluyor..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

chmod +x run.sh main.py || true

echo ""
echo "[OK] Kurulum tamamlandı!"
echo "     HackRF kontrolü: ./run.sh --check"
echo "     GUI başlatma:    ./run.sh"
echo "     Canlı sweep:     ./run.sh --mode sweep --start 87.5 --stop 108 --autostart"
echo ""
echo "Not (USB erişim izni gerekirse):"
echo "  sudo usermod -aG plugdev \$USER   # ardından oturumu kapatıp açın"
