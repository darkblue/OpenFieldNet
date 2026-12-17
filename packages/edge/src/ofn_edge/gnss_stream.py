"""Passive, bounded wire decoding. No receiver configuration or transmission."""

import math
import struct
from datetime import date

from .gnss import coordinate, sentence
from .nmea_history import day_second, decode, number

SYNC = b"\xb5\x62"
SYSTEMS = ("GPS", "SBAS", "Galileo", "BeiDou", "IMES", "QZSS", "GLONASS", "NavIC")
NAV = {
    1: "POSECEF",
    2: "POSLLH",
    3: "STATUS",
    4: "DOP",
    6: "SOL",
    7: "PVT",
    0x12: "VELNED",
    0x20: "TIMEGPS",
    0x21: "TIMEUTC",
    0x22: "CLOCK",
    0x30: "SVINFO",
    0x32: "SBAS",
    0x35: "SAT",
}
MON = {4: "VER", 9: "HW", 0x38: "RF"}


def checksum(body):
    a = b = 0
    for byte in body:
        a = (a + byte) & 255
        b = (b + a) & 255
    return bytes([a, b])


def constellation(code):
    return SYSTEMS[code] if code < len(SYSTEMS) else "UNKNOWN"


def utc(p, offset):
    year, month, day, h, m, s = struct.unpack_from("<H5B", p, offset)
    date(year, month, day)
    if h > 23 or m > 59 or s > 60:
        raise ValueError("invalid UTC")
    return f"{year:04}-{month:02}-{day:02}T{h:02}:{m:02}:{s:02}Z"


def ubx(cls, mid, p):
    def field(fmt, pos):
        return struct.unpack_from("<" + fmt, p, pos)[0]

    def byte(pos):
        return field("B", pos)

    def signed(pos):
        return field("i", pos)

    def word(pos):
        return field("I", pos)

    t = (NAV if cls == 1 else MON if cls == 10 else {}).get(mid)
    if not t or t == "POSECEF":
        return f"UBX-{cls:02X}-{mid:02X}", {"unknown": True}
    out: dict = {}
    if cls == 1:
        out["itow_ms"] = word(0)
    length = {
        "PVT": (84, 92),
        "POSLLH": (28,),
        "STATUS": (16,),
        "DOP": (18,),
        "TIMEGPS": (16,),
        "TIMEUTC": (20,),
        "CLOCK": (20,),
        "SOL": (52,),
        "VELNED": (36,),
        "HW": (60, 68),
    }
    if t in length and len(p) not in length[t]:
        raise ValueError("payload size")
    if t in ("PVT", "POSLLH"):
        i = 24 if t == "PVT" else 4
        out.update(
            lon=signed(i) * 1e-7,
            lat=signed(i + 4) * 1e-7,
            ellipsoid_m=signed(i + 8) / 1000,
            msl_m=signed(i + 12) / 1000,
            hacc_m=word(i + 16) / 1000,
            vacc_m=word(i + 20) / 1000,
        )
        if abs(out["lat"]) > 90 or abs(out["lon"]) > 180:
            raise ValueError("coordinates")
    if t in ("PVT", "STATUS", "SOL"):
        i = {"PVT": 20, "STATUS": 4, "SOL": 10}[t]
        fix, flags = byte(i), byte(i + 1)
        out.update(
            fix=fix, flags=flags, valid=bool(flags & 1) and fix in (2, 3, 4), dgnss=bool(flags & 2)
        )
    if t == "PVT":
        out.update(
            satellites_used=byte(23),
            ground_mps=signed(60) / 1000,
            course_deg=signed(64) * 1e-5,
            pdop=field("H", 76) * 0.01,
        )
        if len(p) == 92 and byte(78) & 1:
            out["valid"] = False
    if t in ("PVT", "TIMEUTC"):
        flag = byte(11 if t == "PVT" else 19)
        ok = (flag & 7) == 7
        out.update(
            time_flags=flag,
            receiver_time_validity=ok,
            receiver_time=utc(p, 4 if t == "PVT" else 12) if ok else None,
            time_accuracy_ns=word(12 if t == "PVT" else 4),
            nano=signed(16 if t == "PVT" else 8),
        )
    if t == "TIMEGPS":
        f = byte(11)
        out.update(
            gps_week=field("h", 8),
            fraction_ns=signed(4),
            leap_seconds=field("b", 10) if f & 4 else None,
            time_flags=f,
            receiver_time_validity=(f & 3) == 3,
            time_accuracy_ns=word(12),
        )
    elif t == "CLOCK":
        out.update(
            bias_ns=signed(4),
            drift_ns_s=signed(8),
            time_accuracy_ns=word(12),
            frequency_accuracy_ps_s=word(16),
        )
    elif t == "DOP":
        out.update({k + "dop": field("H", 4 + 2 * i) * 0.01 for i, k in enumerate("gptvhne")})
    elif t == "VELNED":
        out.update(
            north_mps=signed(4) / 100,
            east_mps=signed(8) / 100,
            down_mps=signed(12) / 100,
            ground_mps=word(20) / 100,
            course_deg=signed(24) * 1e-5,
        )
    elif t == "SOL":
        out.update(
            gps_week=field("h", 8),
            satellites_used=byte(47),
            pdop=field("H", 44) * 0.01,
            ecef_m=[signed(i) / 100 for i in (12, 16, 20)],
        )
    elif t in ("SAT", "SVINFO", "SBAS"):
        legacy = t == "SVINFO"
        start, n = (12, byte(8)) if t == "SBAS" else (8, byte(4 if legacy else 5))
        if len(p) != start + n * 12 or (t == "SAT" and byte(4) != 1):
            raise ValueError("satellite block version or count")
        sats = []
        for j in range(start, len(p), 12):
            if t == "SBAS":
                sats.append(
                    {
                        "satellite": byte(j),
                        "flags": byte(j + 1),
                        "service": byte(j + 4),
                        "prc_m": field("h", j + 6) / 100,
                        "ic_m": field("h", j + 10) / 100,
                    }
                )
                continue
            f = byte(j + 2) if legacy else word(j + 8)
            sats.append(
                {
                    "constellation": "UNKNOWN" if legacy else constellation(byte(j)),
                    "satellite": byte(j + 1),
                    "used": bool(f & (1 if legacy else 8)),
                    "cn0_dbhz": byte(j + 4 if legacy else j + 2),
                    "elevation_deg": field("b", j + 5 if legacy else j + 3),
                    "azimuth_deg": field("h", j + 6 if legacy else j + 4),
                    "flags": f,
                }
            )
        if t == "SBAS":
            out.update(
                sbas_geo=byte(4), sbas_mode=byte(5), sbas_system=field("b", 6), sbas_service=byte(7)
            )
        out["satellites"] = sats
    elif t == "VER":
        if len(p) < 40 or (len(p) - 40) % 30:
            raise ValueError("version size")
        out.update(
            software=p[:30].rstrip(b"\0").decode("ascii"),
            hardware=p[30:40].rstrip(b"\0").decode("ascii"),
            extensions=[p[i : i + 30].rstrip(b"\0").decode("ascii") for i in range(40, len(p), 30)],
        )
    elif t == "HW":
        out.update(
            noise=field("H", 16),
            agc=field("H", 18),
            antenna_status=byte(20),
            flags=byte(22),
            jam_indicator=byte(45 if len(p) == 60 else 53),
        )
    elif t == "RF":
        if byte(0) != 0 or len(p) != 4 + byte(1) * 24:
            raise ValueError("RF version or count")
        out["rf"] = [
            {
                "block": byte(j),
                "flags": byte(j + 1),
                "antenna_status": byte(j + 2),
                "noise": field("H", j + 12),
                "agc": field("H", j + 14),
                "jam_indicator": byte(j + 16),
            }
            for j in range(4, len(p), 24)
        ]
    return ("NAV-" if cls == 1 else "MON-") + t, out


def nmea(line):
    f = sentence(line)
    t, rows = decode(line, 0)
    out = rows[0].copy() if rows else {}
    out.pop("raw_index", None)
    out.pop("t", None)
    out["talker"] = f[0][:2]
    if t in ("GSV", "GSA"):
        out = {
            k: v
            for k, v in out.items()
            if k not in ("satellite", "cn0_dbhz", "elevation_deg", "azimuth_deg")
        }
        out["satellites"] = [
            {
                k: r[k]
                for k in (
                    "satellite",
                    "cn0_dbhz",
                    "elevation_deg",
                    "azimuth_deg",
                    "signal_id",
                    "constellation",
                )
                if k in r
            }
            for r in rows
            if "satellite" in r
        ]
        for sat in out["satellites"]:
            if out["talker"] == "GP" and 33 <= int(sat["satellite"]) <= 64:
                sat["constellation"] = "SBAS"
            if t == "GSA":
                sat["used"] = True
        if t == "GSV":
            out.update(parts=int(f[1]), part=int(f[2]))
            if not 1 <= out["part"] <= out["parts"] <= 32:
                raise ValueError("invalid GSV ordinal")
    elif t == "GGA":
        out.update(msl_m=out.get("altitude_m"), dgnss=f[6] == "2" if f[6] else None)
    elif t == "VTG":
        kmh = number(f[7])
        out.update(
            course_deg=number(f[1]),
            ground_mps=kmh / 3.6 if kmh is not None else None,
            mode=f[9] if len(f) > 9 else None,
        )
    elif t == "ZDA":
        out.update(receiver_date=date(int(f[4]), int(f[3]), int(f[2])).isoformat(), timestamp=f[1])
    elif t in ("GNS", "GLL"):
        gns = t == "GNS"
        i = 2 if gns else 1
        mode = f[6]
        valid = any(x in "ADPRF" for x in mode) if gns else mode == "A"
        out.update(timestamp=f[1 if gns else 5], fix=mode, valid=valid)
        if valid and all(f[i : i + 4]):
            out.update(
                lat=coordinate(f[i], f[i + 1], "NS", 90),
                lon=coordinate(f[i + 2], f[i + 3], "EW", 180),
            )
        if gns:
            out.update(
                satellites_used=int(f[7]) if f[7] else None,
                hdop=number(f[8]),
                msl_m=float(f[9]) if f[9] else None,
                dgnss="D" in mode,
            )
            if out["msl_m"] is not None and not math.isfinite(out["msl_m"]):
                raise ValueError("height")
    elif not rows:
        return "NMEA-UNKNOWN", {"unknown": True}
    if out.get("timestamp") and t != "UNTIMED":
        out.update(
            receiver_time=out["timestamp"],
            utc_day_s=day_second(out["timestamp"]),
            receiver_time_validity=None,
        )
    return t, out


class Stream:
    """Absolute offsets in a contiguous byte stream. One instance per connection."""

    def __init__(self):
        self.buf = b""
        self.offset = 0
        self.cycles: dict = {}
        self.previous: dict = {}

    def evidence(self, t, d, ns):
        if t == "GSV":
            key = (d["talker"], d.get("signal_id"))
            old = self.cycles.pop(key, None)
            part = d["part"]
            if part == 1:
                if old:
                    d["missing_previous"] = True
                combined = []
            elif old and old[:2] == (d["parts"], part) and 0 <= ns - old[2] <= 2_000_000_000:
                combined = old[3]
            else:
                d["missing_parts"] = True
                return
            combined += d["satellites"]
            if d["parts"] == part:
                d["cycle_complete"] = True
                d["cycle_count"] = len(combined)
                d["cycle_satellites"] = combined
            elif len(self.cycles) < 64:
                self.cycles[key] = (d["parts"], part + 1, ns, combined)
        for dimension in ("utc_day_s", "itow_ms", "gps_week"):
            if d.get(dimension) is None:
                continue
            prev = self.previous.get(dimension)
            if prev is not None and d[dimension] < prev:
                d["clock_event"] = (
                    "MIDNIGHT_POSSIBLE"
                    if dimension == "utc_day_s" and prev > 86000 and d[dimension] < 400
                    else "WEEK_ROLLOVER_OR_RESET"
                    if dimension != "utc_day_s"
                    else "TIME_BACKSTEP"
                )
            self.previous[dimension] = d[dimension]

    def feed(self, data, ns=0, final=False):
        self.buf += data
        pos = 0
        while pos < len(self.buf):
            b = self.buf
            start = pos
            binary = b.startswith(SYNC, pos)
            if b[pos] == 36:
                end = b.find(b"\n", pos, pos + 132)
                if end < 0 and len(b) - pos < 132 and not final and b.find(SYNC, pos) < 0:
                    break
                end = end + 1 if end >= 0 else pos + 1
            elif binary:
                if len(b) - pos < 6 and not final:
                    break
                size = int.from_bytes(b[pos + 4 : pos + 6], "little")
                end = pos + size + 8
                if size <= 4096 and end > len(b) and not final:
                    break
                if size > 4096 or end > len(b):
                    end = pos + 1
            else:
                if b[pos] == 181 and pos + 1 == len(b) and not final:
                    break
                pos += 1
                continue
            frame = b[pos:end]
            status = "FAILED"
            topic = "UBX" if binary else "NMEA"
            fields = {}
            try:
                if binary:
                    if len(frame) < 8 or checksum(frame[2:-2]) != frame[-2:]:
                        raise ValueError("checksum")
                    status = "OK"
                    topic, fields = ubx(frame[2], frame[3], frame[6:-2])
                else:
                    sentence(frame)
                    status = "OK"
                    topic, fields = nmea(frame)
                self.evidence(topic, fields, ns)
            except (IndexError, ValueError, OverflowError, struct.error):
                fields = {"invalid": True}
            pos = end if status == "OK" else start + 1
            yield self.offset + start, len(frame), topic, status, fields
        self.offset += pos
        self.buf = self.buf[pos:]
