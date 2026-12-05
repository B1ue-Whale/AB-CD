"""One established TCP connection that sends and receives whole protocol frames without blocking."""
import socket

from net.protocol import MAX_FRAME_SIZE, ProtocolError, decode_frames, encode_frame

MAX_UNSENT_BYTES = 4 * MAX_FRAME_SIZE  # a peer that falls this far behind on reading is dropped


class Connection:
	def __init__(self, sock: socket.socket):
		sock.setblocking(False)
		sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # small frames must not wait for Nagle
		self.error: str | None = None  # why the connection died; None while it is alive
		self._sock = sock
		self._inbox = bytearray()
		self._outbox = bytearray()

	def send(self, msg_type: int, body: bytes = b"") -> None:
		if self.error is None:
			self._outbox += encode_frame(msg_type, body)
			self.flush()

	def flush(self) -> None:
		"""Write as much of the queued data as the socket accepts right now."""
		try:
			while self._outbox and self.error is None:
				del self._outbox[: self._sock.send(self._outbox)]
		except BlockingIOError:
			if len(self._outbox) > MAX_UNSENT_BYTES:
				self.fail("remote host is not reading fast enough")
		except OSError as exc:
			self.fail(f"connection lost: {exc}")

	def receive(self) -> list[tuple[int, bytes]]:
		"""Return the (type, body) frames that arrived since the last call.

		Sets `error` once the connection is gone or the remote host sent garbage.
		"""
		if self.error is not None:
			return []
		try:
			data = self._sock.recv(65536)
		except BlockingIOError:
			return []
		except OSError as exc:
			self.fail(f"connection lost: {exc}")
			return []
		if not data:
			self.fail("connection closed by remote host")
			return []
		self._inbox += data
		try:
			return decode_frames(self._inbox)
		except ProtocolError as exc:
			self.fail(str(exc))
			return []

	def fail(self, reason: str) -> None:
		"""Mark the connection dead. The first reason wins."""
		if self.error is None:
			self.error = reason

	def close(self) -> None:
		self.fail("closed")
		self._sock.close()
