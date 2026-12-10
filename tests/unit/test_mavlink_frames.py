import math
import socket
from datetime import UTC, datetime

import pytest
from ofn_mavlink.frames import RAW_TOPIC, decode_datagram, decode_frame, normalize
from ofn_mavlink.link import GCS_PORT, LOOPBACK, outbound
from ofn_transport import Frame
from pymavlink.dialects.v20 import common


def encoder(system=1):
    return common.MAVLink(None, srcSystem=system, srcComponent=1)


def heartbeat(source, **kwargs):
    return source.heartbeat_encode(2, 12, 0, 0, 3).pack(source, **kwargs)


def test_mavlink_v1_v2_signature_and_datagram_framing():
    sender = encoder()
    v1 = heartbeat(sender, force_mavlink1=True)
    v2 = heartbeat(sender)
    sender.signing.secret_key = b"x" * 32
    sender.signing.sign_outgoing = True
    signed = heartbeat(sender)
    frames, errors = decode_datagram(v1 + v2 + signed)
    assert errors == 0
    assert [frame.raw for frame in frames] == [v1, v2, signed]
    assert [frame.version for frame in frames] == [1, 2, 2]
    assert frames[-1].integrity == "crc_valid_signature_unverified"
    with pytest.raises(ValueError):
        decode_frame(v2[:-1] + bytes([v2[-1] ^ 1]))
    with pytest.raises(ValueError):
        decode_frame(v2 + v1)
    assert decode_datagram(signed[:-1]) == ([], 1)


def test_timing_and_navigation_units_are_not_interchangeable():
    sender = encoder()
    px = sender.global_position_int_encode(
        1550, 473977420, 85455940, 488120, 2345, 50, 101, -2, 65535
    )
    result = normalize(decode_frame(px.pack(sender)))
    assert result["boot_ms"] == 1550
    assert result["source_time_basis"] == "boot_ms"
    assert result["values"] == {
        "frame": "WGS84",
        "latitude_deg": 47.397742,
        "longitude_deg": 8.545594,
        "altitude_msl_m": 488.12,
        "relative_altitude_m": 2.345,
        "velocity_ned_mps": [0.5, 1.01, -0.02],
        "heading_deg": None,
        "validity": "reported_estimate",
    }
    gps = sender.gps_raw_int_encode(200, 1, 0, 0, 0, 65535, 65535, 65535, 65535, 0)
    fix = normalize(decode_frame(gps.pack(sender)))
    assert fix["source_time_basis"] == "boot_or_epoch_us"
    assert fix["values"]["latitude_deg"] is None
    attitude = sender.attitude_encode(300, math.pi / 2, math.nan, 0, 0, 0, 0)
    orientation = normalize(decode_frame(attitude.pack(sender)))
    assert orientation["values"]["roll_deg"] == pytest.approx(90)
    assert orientation["values"]["pitch_deg"] is None


def test_gateway_only_sends_allowlisted_bytes_to_loopback():
    sender = encoder()
    command = sender.command_long_encode(1, 1, 512, 0, 0, 0, 0, 0, 0, 0, 0).pack(sender)
    now = datetime.now(UTC)
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as output,
    ):
        sink.bind((LOOPBACK, GCS_PORT))
        sink.settimeout(0.05)
        assert not outbound(Frame(RAW_TOPIC, command, now), output)
        assert not outbound(Frame(RAW_TOPIC, heartbeat(encoder(2)), now), output)
        assert not outbound(Frame(RAW_TOPIC, heartbeat(sender), now, retained=True), output)
        assert not outbound(Frame(RAW_TOPIC + "/replay", heartbeat(sender), now), output)
        with pytest.raises(TimeoutError):
            sink.recv(280)
        raw = heartbeat(sender)
        assert outbound(Frame(RAW_TOPIC, raw, now), output)
        assert sink.recv(280) == raw
