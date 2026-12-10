"""Verify the private broker denies cross-identity and control-subject writes."""

from ofn_protocol.operations import channel
from ofn_transport import topic
from ofn_transport.mqtt import MqttTransport


def main():
    destinations = [topic("sim-02"), channel("sim-01", "request"), channel("sim-02", "receipt")]
    results = MqttTransport("sim-01").probe_denial(destinations)
    for destination, reason in zip(destinations, results, strict=True):
        assert reason == 135, f"Broker failed to deny {destination}"
        print(f"Denied {destination} (MQTT 5 reason {reason})")


if __name__ == "__main__":
    main()
