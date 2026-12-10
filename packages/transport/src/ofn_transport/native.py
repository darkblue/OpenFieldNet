"""One-pair loopback reference transports for passive packet experiments."""

import socket
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from threading import Event, Thread
from typing import Literal

from . import Capabilities, ConnectionListener, Frame, QoS, Receiver

MAX_PAYLOAD = 8192


class LoopbackReference:
    def __init__(
        self,
        mode: Literal["udp", "tcp"],
        topic: str,
        deframe: Callable[[bytes], Iterable[bytes]] | None = None,
    ):
        if mode == "tcp" and deframe is None:
            raise ValueError("TCP requires the source format's existing stream decoder")
        self.mode = mode
        self.topic = topic
        self.deframe = deframe
        self.capabilities = Capabilities(
            mode, "IPv4", "datagrams" if mode == "udp" else "ordered byte stream", "loopback only"
        )
        self.errors: Counter[str] = Counter()
        self.connected = False
        self.stop_event = Event()
        self.sockets: list[socket.socket] = []
        self.worker: Thread | None = None
        self.ready: ConnectionListener | None = None

    def start(
        self,
        subscriptions: Iterable[tuple[str, QoS]],
        receive: Receiver,
        on_ready: ConnectionListener,
    ) -> None:
        if self.sockets or list(subscriptions) != [(self.topic, 0)]:
            raise ValueError("Reference transport accepts exactly one loopback topic without QoS")
        self.stop_event.clear()
        kind = socket.SOCK_STREAM if self.mode == "tcp" else socket.SOCK_DGRAM
        listener = socket.socket(socket.AF_INET, kind)
        sender = socket.socket(socket.AF_INET, kind)
        self.sockets.extend((sender, listener))
        self.ready = on_ready
        try:
            listener.bind(("127.0.0.1", 0))
            if self.mode == "tcp":
                listener.listen(1)
                sender.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sender.settimeout(1)
            sender.connect(listener.getsockname())
            receiver = listener.accept()[0] if self.mode == "tcp" else listener
            if receiver is not listener:
                self.sockets.append(receiver)
            receiver.settimeout(0.1)
        except OSError:
            self.stop()
            raise

        def read() -> None:
            while not self.stop_event.is_set():
                try:
                    chunk = receiver.recv(65536)
                except TimeoutError:
                    continue
                except OSError:
                    self.errors["receive_failed"] += 1
                    break
                if not chunk:
                    break
                received = datetime.now(UTC)
                for payload in self.deframe(chunk) if self.deframe else (chunk,):
                    if len(payload) <= MAX_PAYLOAD:
                        receive(Frame(self.topic, payload, received, qos=None))
                    else:
                        self.errors["payload_too_large"] += 1

        self.connected = True
        self.worker = Thread(target=read, name=f"{self.mode}-reference", daemon=True)
        self.worker.start()
        on_ready(True)

    def publish(self, destination: str, payload: bytes, qos: QoS = 0) -> bool:
        if (
            not self.connected
            or destination != self.topic
            or qos != 0
            or len(payload) > MAX_PAYLOAD
        ):
            self.errors["publish_rejected"] += 1
            return False
        try:
            self.sockets[0].sendall(payload)
        except OSError:
            self.errors["send_failed"] += 1
            return False
        return True

    def stop(self) -> None:
        self.stop_event.set()
        if self.worker is not None:
            self.worker.join()
            self.worker = None
        for channel in self.sockets:
            channel.close()
        self.sockets.clear()
        if self.connected and self.ready is not None:
            self.ready(False)
        self.connected = False
