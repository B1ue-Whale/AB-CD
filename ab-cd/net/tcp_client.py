"""Client side of the relay protocol.

Pure Python (no Godot imports). Nothing here blocks or uses threads; call `poll()` regularly.
"""
import errno
import select
import socket
import time

from net.connection import Connection
from net.protocol import BROADCAST, DEFAULT_PORT, HELLO_BODY, MAX_PAYLOAD_SIZE, Msg


class TcpClient:
	def __init__(self):
		self.peer_id = 0  # id the server gave us; 0 until the server has welcomed us
		self.peers: list[int] = []  # ids of the other connected clients
		self.opponent = 0  # id of the peer the server put us in a match with; 0 while not in a match
		self._sock: socket.socket | None = None  # TCP connect still in progress
		self._conn: Connection | None = None  # TCP connect done
		self._deadline = 0.0  # when an unfinished connect attempt is given up
		self._events: list[tuple] = []

	@property
	def connected(self) -> bool:
		return self.peer_id != 0

	@property
	def connecting(self) -> bool:
		return not self.connected and (self._sock is not None or self._conn is not None)

	def connect(self, host: str, port: int = DEFAULT_PORT, timeout: float = 5.0) -> None:
		"""Start connecting (IPv4). The outcome arrives through `poll()`.

		The TCP connect itself is asynchronous, but resolving a host name blocks, so prefer IP
		addresses where a stall would hurt.
		"""
		self.close()
		try:
			address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
		except OSError as exc:
			self._events.append(("connection_failed", f"cannot resolve {host}: {exc}"))
			return
		self._deadline = time.monotonic() + timeout
		self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		self._sock.setblocking(False)
		error = self._sock.connect_ex(address)
		if error not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK):
			self._fail(_connect_error(error), self._events)

	def close(self) -> None:
		"""Disconnect, or abandon a connect attempt. Produces no event."""
		if self._sock is not None:
			self._sock.close()
		if self._conn is not None:
			self._conn.close()
		self._sock = self._conn = None
		self.peer_id = 0
		self.peers = []
		self.opponent = 0

	def queue(self) -> bool:
		"""Ask the server for a match. "match_found" follows once an opponent has queued too.

		Returns False (and sends nothing) while not connected.
		"""
		if not self.connected:
			return False
		self._conn.send(Msg.QUEUE)
		return True

	def ready(self) -> bool:
		"""Tell the server the match is loaded. "match_started" follows once the opponent is ready too.

		Returns False (and sends nothing) while not in a match.
		"""
		if not self.opponent:
			return False
		self._conn.send(Msg.READY)
		return True

	def send(self, payload: bytes, to_peer: int = BROADCAST) -> bool:
		"""Send a non-empty `payload` to one peer, or to every other peer by default.

		Returns False (and sends nothing) while not connected.
		"""
		if not 1 <= len(payload) <= MAX_PAYLOAD_SIZE:
			raise ValueError(f"payload must be 1 to {MAX_PAYLOAD_SIZE} bytes, got {len(payload)}")
		if not self.connected:
			return False
		self._conn.send(Msg.DATA, bytes([to_peer]) + payload)
		return True

	def poll(self) -> list[tuple]:
		"""Service the socket and return what happened since the last call, in order:

		("connected_to_server", own_peer_id)
		("connection_failed", reason)       the attempt started by connect() did not succeed
		("server_disconnected", reason)     an established connection was lost
		("peer_connected", peer_id)         also reported for peers that were already there
		("peer_disconnected", peer_id)       if it is our opponent, the match is over
		("message_received", from_peer_id, payload)
		("match_found", opponent_id)        the server put us in a match; answer with ready()
		("match_started", opponent_id)      both players are ready
		"""
		events, self._events = self._events, []
		if self._sock is not None:
			self._poll_connect(events)
		if self._conn is not None:
			for msg_type, body in self._conn.receive():
				if self._conn.error is None:
					self._handle(msg_type, body, events)
			self._conn.flush()
			if self._conn.error is not None:
				self._fail(self._conn.error, events)
		if self.connecting and time.monotonic() > self._deadline:
			self._fail("timed out", events)
		return events

	def _poll_connect(self, events: list[tuple]) -> None:
		# A finished connect makes the socket writable; Windows reports a failed one as exceptional.
		_, writable, failed = select.select([], [self._sock], [self._sock], 0)
		if not writable and not failed:
			return
		error = self._sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
		if failed or error:
			self._fail(_connect_error(error), events)
		else:
			self._conn, self._sock = Connection(self._sock), None
			self._conn.send(Msg.HELLO, HELLO_BODY)

	def _handle(self, msg_type: int, body: bytes, events: list[tuple]) -> None:
		if not body:
			self._conn.fail("malformed message from server")
		elif msg_type == Msg.WELCOME and not self.connected:
			self.peer_id, self.peers = body[0], list(body[1:])
			events.append(("connected_to_server", self.peer_id))
			events.extend(("peer_connected", peer_id) for peer_id in self.peers)
		elif msg_type == Msg.REFUSED and not self.connected:
			self._conn.fail(f"refused by server: {body.decode(errors='replace')}")
		elif msg_type == Msg.PEER_JOINED and self.connected:
			self.peers.append(body[0])
			events.append(("peer_connected", body[0]))
		elif msg_type == Msg.PEER_LEFT and self.connected:
			if body[0] in self.peers:
				self.peers.remove(body[0])
			if body[0] == self.opponent:
				self.opponent = 0
			events.append(("peer_disconnected", body[0]))
		elif msg_type == Msg.DATA and self.connected and len(body) > 1:  # sender id + non-empty payload
			events.append(("message_received", body[0], body[1:]))
		elif msg_type == Msg.MATCH_FOUND and self.connected:
			self.opponent = body[0]
			events.append(("match_found", body[0]))
		elif msg_type == Msg.MATCH_START and self.connected and body[0] == self.opponent:
			events.append(("match_started", body[0]))
		else:
			self._conn.fail("unexpected message from server")

	def _fail(self, reason: str, events: list[tuple]) -> None:
		was_connected = self.connected
		self.close()
		events.append(("server_disconnected" if was_connected else "connection_failed", reason))


def _connect_error(error: int) -> str:
	return f"connection failed ({errno.errorcode.get(error, error)})"
