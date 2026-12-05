"""Client side of the relay protocol.

Pure Python (no Godot imports). Nothing here blocks or uses threads; call `poll()` regularly.
"""
import socket

from net.connection import UNREACHABLE, Connection
from net.protocol import BROADCAST, DEFAULT_PORT, HELLO_BODY, MAX_PAYLOAD_SIZE, Msg


class UdpClient:
	def __init__(self):
		self.peer_id = 0  # id the server gave us; 0 until the server has welcomed us
		self.peers: list[int] = []  # ids of the other connected clients
		self.opponent = 0  # id of the peer the server put us in a match with; 0 while not in a match
		self._sock: socket.socket | None = None
		self._conn: Connection | None = None  # to the server, from connect() on: before the server has answered too
		self._events: list[tuple] = []

	@property
	def connected(self) -> bool:
		return self.peer_id != 0

	@property
	def connecting(self) -> bool:
		return not self.connected and self._conn is not None

	def connect(self, host: str, port: int = DEFAULT_PORT) -> None:
		"""Start connecting (IPv4). The outcome arrives through `poll()`.

		Nothing here waits for the server, but resolving a host name blocks, so prefer IP
		addresses where a stall would hurt.
		"""
		self.close()
		try:
			address = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
		except OSError as exc:
			self._events.append(("connection_failed", f"cannot resolve {host}: {exc}"))
			return
		sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
		try:
			sock.setblocking(False)
			# Sends nothing. It makes the server's address the only one this socket talks to, and
			# has the system report it when that machine turns a datagram away.
			sock.connect(address)
		except OSError as exc:
			sock.close()
			self._events.append(("connection_failed", f"cannot reach {host}: {exc}"))
			return
		self._sock = sock
		self._conn = Connection(sock.send)
		self._conn.send(Msg.HELLO, HELLO_BODY)

	def close(self) -> None:
		"""Disconnect, or abandon a connect attempt. Produces no event."""
		if self._conn is not None:
			self._conn.close()
			self._sock.close()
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

		It goes out once, in one datagram: it may get lost, arrive twice or arrive after a
		payload that was sent later. Returns False (and sends nothing) while not connected.
		"""
		if not 1 <= len(payload) <= MAX_PAYLOAD_SIZE:
			raise ValueError(f"payload must be 1 to {MAX_PAYLOAD_SIZE} bytes, got {len(payload)}")
		if not self.connected:
			return False
		self._conn.send(Msg.DATA, bytes([to_peer]) + payload, reliable=False)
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
		if self._conn is not None:
			self._read(events)
			self._conn.update()
			if self._conn.error is not None:
				self._fail(self._conn.error, events)
		return events

	def _read(self, events: list[tuple]) -> None:
		while self._conn.error is None:
			try:
				datagram = self._sock.recv(65535)
			except BlockingIOError:
				return
			except ConnectionError:
				self._conn.fail(UNREACHABLE)  # the server's machine turned an earlier datagram away
			except OSError as exc:
				self._conn.fail(f"connection lost: {exc}")
			else:
				message = self._conn.receive(datagram)
				if message is not None:
					self._handle(*message, events)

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
