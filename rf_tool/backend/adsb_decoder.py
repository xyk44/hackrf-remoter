from __future__ import annotations

import math
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QThread, Signal

from .hackrf_driver import (
    _creation_flags,
    _subprocess_env,
    build_iq_command,
    find_hackrf_tool,
    format_command,
)
from .models import RFConfig

_CHARSET = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ##### ###############0123456789######"
_CRC_POLY = 0xFFF409


def _crc24(msg_bytes: bytes) -> int:
    crc = 0
    for b in msg_bytes[:-3]:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1000000 | _CRC_POLY
    rem = int.from_bytes(msg_bytes[-3:], "big")
    return (crc ^ rem) & 0xFFFFFF


def _cpr_nl(lat: float) -> int:
    if abs(lat) >= 87.0:
        return 1
    if lat == 0.0:
        return 59
    nz = 15.0
    num = 1.0 - math.cos(math.pi / (2.0 * nz))
    den = math.cos(math.radians(abs(lat))) ** 2
    val = 1.0 - num / max(den, 1e-12)
    if val <= -1.0:
        return 1
    if val >= 1.0:
        return 59
    return max(1, int(math.floor(2.0 * math.pi / math.acos(val))))


def _decode_cpr_local(lat_cpr: int, lon_cpr: int, fflag: int, ref_lat: float, ref_lon: float) -> Tuple[float, float]:
    dlat = 360.0 / (59.0 if fflag else 60.0)
    j = math.floor(ref_lat / dlat) + math.floor(0.5 + ((ref_lat % dlat) / dlat) - (lat_cpr / 131072.0))
    lat = dlat * (j + lat_cpr / 131072.0)

    nl = max(1, _cpr_nl(lat) - fflag)
    dlon = 360.0 / nl
    m = math.floor(ref_lon / dlon) + math.floor(0.5 + ((ref_lon % dlon) / dlon) - (lon_cpr / 131072.0))
    lon = dlon * (m + lon_cpr / 131072.0)
    return round(lat, 5), round(lon, 5)


@dataclass
class AircraftState:
    icao: str
    callsign: str = "—"
    altitude_ft: Optional[int] = None
    speed_kt: Optional[int] = None
    heading_deg: Optional[int] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    last_seen: float = 0.0
    trail: List[Tuple[float, float]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "icao": self.icao,
            "callsign": self.callsign,
            "altitude_ft": self.altitude_ft,
            "speed_kt": self.speed_kt,
            "heading_deg": self.heading_deg,
            "lat": self.lat,
            "lon": self.lon,
            "last_seen": self.last_seen,
            "trail": list(self.trail[-30:]),
        }


def decode_df17_frame(msg_bytes: bytes, aircraft_map: Dict[str, AircraftState], ref_lat: float, ref_lon: float) -> Optional[str]:
    if len(msg_bytes) != 14:
        return None
    df = (msg_bytes[0] >> 3) & 0x1F
    if df != 17:
        return None
    if _crc24(msg_bytes) != 0:
        return None

    icao = msg_bytes[1:4].hex().upper()
    me = msg_bytes[4:11]
    tc = (me[0] >> 3) & 0x1F
    now = time.time()

    ac = aircraft_map.get(icao)
    if ac is None:
        ac = AircraftState(icao=icao, last_seen=now)
        aircraft_map[icao] = ac
    ac.last_seen = now

    if 1 <= tc <= 4:
        bits = int.from_bytes(me[1:7], "big")
        chars = []
        for shift in range(42, -1, -6):
            idx = (bits >> shift) & 0x3F
            chars.append(_CHARSET[idx])
        cs = "".join(chars).strip().replace("#", "")
        if cs:
            ac.callsign = cs
    elif 9 <= tc <= 18:
        alt_code = ((me[1] << 4) | (me[2] >> 4)) & 0xFFF
        q_bit = (alt_code >> 4) & 1
        if q_bit:
            n = ((alt_code >> 5) << 4) | (alt_code & 0x0F)
            ac.altitude_ft = n * 25 - 1000
        fflag = (me[2] >> 2) & 1
        lat_cpr = ((me[2] & 0x03) << 15) | (me[3] << 7) | (me[4] >> 1)
        lon_cpr = ((me[4] & 0x01) << 16) | (me[5] << 8) | me[6]
        lat, lon = _decode_cpr_local(lat_cpr, lon_cpr, fflag, ref_lat, ref_lon)
        if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
            ac.lat = lat
            ac.lon = lon
            if not ac.trail or (abs(ac.trail[-1][0] - lat) > 0.0005 or abs(ac.trail[-1][1] - lon) > 0.0005):
                ac.trail.append((lat, lon))
    elif tc == 19:
        st = me[0] & 0x07
        if st in (1, 2):
            ew_sign = (me[1] >> 2) & 1
            ew_vel = (((me[1] & 0x03) << 8) | me[2]) - 1
            ns_sign = (me[3] >> 7) & 1
            ns_vel = (((me[3] & 0x7F) << 3) | (me[4] >> 5)) - 1
            if ew_vel >= 0 and ns_vel >= 0:
                vx = -ew_vel if ew_sign else ew_vel
                vy = -ns_vel if ns_sign else ns_vel
                spd = math.hypot(vx, vy)
                if st == 2:
                    spd *= 4.0
                hdg = math.degrees(math.atan2(vx, vy)) % 360.0
                ac.speed_kt = int(round(spd))
                ac.heading_deg = int(round(hdg))

    return icao


def extract_df17_from_iq(raw_bytes: bytes, aircraft_map: Dict[str, AircraftState], ref_lat: float, ref_lon: float) -> int:
    n_iq = len(raw_bytes) // 2
    if n_iq < 256:
        return 0
    samples = np.frombuffer(raw_bytes[: n_iq * 2], dtype=np.int8).astype(np.float32)
    mag = samples[0::2] ** 2 + samples[1::2] ** 2

    noise_med = float(np.median(mag))
    thr = max(noise_med * 3.5, 64.0)
    candidates = np.nonzero((mag[:-240] > thr) & (mag[2:-238] > thr) & (mag[7:-233] > thr) & (mag[9:-231] > thr))[0]

    decoded = 0
    last_idx = -240
    for idx in candidates:
        if idx - last_idx < 240:
            continue
        high_avg = (mag[idx] + mag[idx + 2] + mag[idx + 7] + mag[idx + 9]) * 0.25
        low_avg = (mag[idx + 1] + mag[idx + 3] + mag[idx + 4] + mag[idx + 5] + mag[idx + 6]) * 0.2
        if high_avg < low_avg * 1.7:
            continue

        msg = bytearray(14)
        p0 = idx + 16
        for b_idx in range(112):
            s0 = mag[p0 + b_idx * 2]
            s1 = mag[p0 + b_idx * 2 + 1]
            if s0 > s1:
                msg[b_idx >> 3] |= 1 << (7 - (b_idx & 7))
        if decode_df17_frame(bytes(msg), aircraft_map, ref_lat, ref_lon) is not None:
            decoded += 1
            last_idx = idx
    return decoded


class ADSBWorker(QThread):
    aircraft_updated = Signal(list)
    packet_count_changed = Signal(int)
    log_message = Signal(str, str)
    command_changed = Signal(str)
    finished_with_error = Signal(str)

    def __init__(self, config: RFConfig, ref_lat: float = 41.01, ref_lon: float = 28.98, parent=None) -> None:
        super().__init__(parent)
        self.config = config.sanitized()
        self.ref_lat = float(ref_lat)
        self.ref_lon = float(ref_lon)
        self._stop_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._aircraft: Dict[str, AircraftState] = {}
        self._total_packets: int = 0

    def set_reference(self, lat: float, lon: float) -> None:
        self.ref_lat = float(lat)
        self.ref_lon = float(lon)

    def stop(self) -> None:
        self._stop_event.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def run(self) -> None:
        if self.config.mode == "sim":
            self._run_sim()
        else:
            self._run_hackrf()

    def _emit_snapshot(self) -> None:
        now = time.time()
        stale = [k for k, v in self._aircraft.items() if now - v.last_seen > 60.0]
        for k in stale:
            del self._aircraft[k]
        payload = [ac.to_dict() for ac in sorted(self._aircraft.values(), key=lambda x: x.last_seen, reverse=True)]
        self.aircraft_updated.emit(payload)

    def _run_sim(self) -> None:
        self.command_changed.emit("# ADS-B 1090 MHz Simülasyon Modu")
        self.log_message.emit("info", "ADS-B 1090 MHz simülasyonu başlatıldı.")
        fleet = [
            ("4BA901", "THY1923", 34000, 445, 72, 0.14, -0.22),
            ("4BA8E2", "PGT412", 26500, 390, 145, -0.18, 0.08),
            ("4B9C10", "THY74K", 12400, 295, 310, 0.06, 0.25),
            ("3C66A4", "DLH1770", 38000, 475, 118, 0.28, -0.35),
            ("4CA7F3", "RYR881", 31000, 420, 235, -0.09, -0.15),
        ]
        t0 = time.monotonic()
        while not self._stop_event.is_set():
            dt_h = (time.monotonic() - t0) / 3600.0
            now = time.time()
            for icao, cs, alt, spd, hdg, dlat0, dlon0 in fleet:
                dist_deg = spd * 0.0166 * dt_h * 12.0
                rad = math.radians(hdg)
                lat = round(self.ref_lat + dlat0 + math.cos(rad) * dist_deg, 5)
                lon = round(self.ref_lon + dlon0 + math.sin(rad) * dist_deg / max(math.cos(math.radians(self.ref_lat)), 0.2), 5)
                ac = self._aircraft.get(icao)
                if ac is None:
                    ac = AircraftState(icao=icao)
                    self._aircraft[icao] = ac
                ac.callsign = cs
                ac.altitude_ft = alt
                ac.speed_kt = spd
                ac.heading_deg = hdg
                ac.lat = lat
                ac.lon = lon
                ac.last_seen = now
                if not ac.trail or abs(ac.trail[-1][0] - lat) > 0.002 or abs(ac.trail[-1][1] - lon) > 0.002:
                    ac.trail.append((lat, lon))
            self._total_packets += len(fleet)
            self.packet_count_changed.emit(self._total_packets)
            self._emit_snapshot()
            self._stop_event.wait(0.8)

    def _run_hackrf(self) -> None:
        exe = find_hackrf_tool("hackrf_transfer")
        if not exe:
            msg = "`hackrf_transfer` bulunamadı. ADS-B alımı için HackRF araçları gereklidir."
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        iq_cfg = RFConfig(
            mode="iq",
            serial=self.config.serial,
            center_mhz=1090.0,
            sample_rate_mhz=2.0,
            lna_gain=max(self.config.lna_gain, 40),
            vga_gain=max(self.config.vga_gain, 36),
            amp_enabled=self.config.amp_enabled,
        )
        cmd = build_iq_command(iq_cfg, output_path="-")
        self.command_changed.emit(format_command(cmd))
        self.log_message.emit("info", f"ADS-B 1090 MHz alımı başlatılıyor: {format_command(cmd)}")
        cmd[0] = exe

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=_subprocess_env(exe),
                creationflags=_creation_flags(),
            )
        except Exception as exc:
            msg = f"hackrf_transfer başlatılamadı: {exc}"
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        chunk_bytes = 524_288
        last_emit = 0.0
        try:
            stdout = self._proc.stdout
            assert stdout is not None
            while not self._stop_event.is_set():
                buf = stdout.read(chunk_bytes)
                if not buf:
                    break
                dec = extract_df17_from_iq(buf, self._aircraft, self.ref_lat, self.ref_lon)
                if dec > 0:
                    self._total_packets += dec
                now = time.monotonic()
                if now - last_emit >= 0.5:
                    last_emit = now
                    self.packet_count_changed.emit(self._total_packets)
                    self._emit_snapshot()
        finally:
            if self._proc is not None:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                self._proc = None
