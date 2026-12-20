"""Local recorder identities shared by the Edge runtime and serial configuration."""

SERIAL_PROTOCOLS = ("gnss", "crsf", "mavlink")
PROTOCOLS = (*SERIAL_PROTOCOLS, "remoteid")
