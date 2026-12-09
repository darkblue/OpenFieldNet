"""Run inside the simulator container against its private demonstration broker."""

import threading

from ofn_protocol.operations import channel
from ofn_transport import client, start, stop, topic


def main() -> None:
    # Mosquitto binds client IDs to certificate identities. The sim-01 client
    # briefly reconnects when this acceptance probe takes its identity.
    probe = client("sim-01")
    connected = threading.Event()
    complete = threading.Event()
    codes: list[int] = []

    def on_connect(c, userdata, flags, reason, properties):
        if not reason.is_failure:
            connected.set()

    def on_publish(c, userdata, mid, reason, properties):
        codes.append(reason.value)
        complete.set()

    probe.on_connect = on_connect
    probe.on_publish = on_publish
    start(probe)
    try:
        assert connected.wait(5), "MQTT TLS handshake failed"
        for destination in [
            topic("sim-02"),
            channel("sim-01", "request"),
            channel("sim-02", "receipt"),
        ]:
            complete.clear()
            probe.publish(destination, b"{}", qos=1, retain=False)
            assert complete.wait(4), "No MQTT 5 PUBACK"
            assert codes.pop() == 135, f"Broker failed to deny {destination}"
            print(f"Denied {destination} (MQTT 5 reason 135)")
    finally:
        stop(probe)


if __name__ == "__main__":
    main()
