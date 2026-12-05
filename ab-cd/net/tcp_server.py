"""Relay server: assigns peer ids, announces joins and leaves, and forwards DATA between clients.

It is also the matchmaker. A client that sends QUEUE waits in the queue until a second one is
there; the two are then put in a match and each is told its opponent with MATCH_FOUND. Once
both have answered READY, both get MATCH_START and begin to play.

Pure Python (no Godot imports). Nothing here blocks or uses threads; call `poll()` regularly.
"""
import os
import socket
import time

from net.connection import Connection
from net.protocol import BROADCAST, DEFAULT_PORT, HELLO_BODY, Msg

HANDSHAKE_TIMEOUT = 5.0  # seconds a new connection gets to send HELLO


class TcpServer:
	def __init__(self):
		self._listener: socket.socket | None = None
		self._max_peers = 0
		self._pending: dict[Connection, float] = {}  # accepted but no HELLO yet -> handshake deadline
		self._peers: dict[int, Connection] = {}
		self._queue: list[int] = []  # peers waiting for a match, the one waiting longest first
		self._matches: dict[int, int] = {}  # peer in a match -> its opponent
		self._ready: set[int] = set()  # peers in a match that have loaded it

	@property
	def running(self) -> bool:
		return self._listener is not None

	@property
	def port(self) -> int:
		"""The port being listened on, or 0 when stopped."""
		return self._listener.getsockname()[1] if self._listener else 0

	@property
	def peers(self) -> list[int]:
		return list(self._peers)

	def start(self, port: int = DEFAULT_PORT, max_peers: int = 2, bind_address: str = "0.0.0.0") -> None:
		"""Listen for clients (IPv4). Raises OSError if the address cannot be bound."""
		if not 1 <= max_peers <= 255:
			raise ValueError("max_peers must be between 1 and 255")
		self.stop()
		listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		try:
			if os.name != "nt":
				# Lets the server restart right away on POSIX. On Windows the same option would
				# instead allow two servers to bind the same port, so it is left off there.
				listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
			listener.bind((bind_address, port))
			listener.listen()
			listener.setblocking(False)
		except OSError:
			listener.close()
			raise
		self._listener = listener
		self._max_peers = max_peers

	def stop(self) -> None:
		"""Stop listening and drop every client."""
		for conn in (*self._pending, *self._peers.values()):
			conn.close()
		self._pending.clear()
		self._peers.clear()
		self._queue.clear()
		self._matches.clear()
		self._ready.clear()
		if self._listener is not None:
			self._listener.close()
			self._listener = None

	def poll(self) -> list[tuple[str, int]]:
		"""Service the sockets. Returns ("peer_connected" | "peer_disconnected", peer_id) events."""
		events: list[tuple[str, int]] = []
		if self._listener is None:
			return events
		self._accept()

		now = time.monotonic()
		for conn, deadline in list(self._pending.items()):
			frames = conn.receive()
			if frames:
				del self._pending[conn]
				self._handshake(conn, frames, events)
			elif conn.error is not None or now > deadline:
				del self._pending[conn]
				conn.close()

		for peer_id, conn in list(self._peers.items()):
			for msg_type, body in conn.receive():
				if msg_type == Msg.DATA and len(body) > 1:  # target id + non-empty payload
					self._relay(peer_id, body)
				elif msg_type == Msg.QUEUE and not body:
					self._enqueue(peer_id)
				elif msg_type == Msg.READY and not body:
					self._mark_ready(peer_id)
				else:
					conn.fail("unexpected message")
			conn.flush()
			if conn.error is not None:
				del self._peers[peer_id]
				conn.close()
				self._leave_matchmaking(peer_id)
				# PEER_LEFT is also how the opponent of a peer in a match learns that the match is over.
				self._send_to_all(Msg.PEER_LEFT, bytes([peer_id]))
				events.append(("peer_disconnected", peer_id))
		return events

	def _accept(self) -> None:
		while True:
			try:
				sock, _address = self._listener.accept()
			except OSError:  # BlockingIOError when nobody is waiting; anything else can wait for the next poll
				return
			self._pending[Connection(sock)] = time.monotonic() + HANDSHAKE_TIMEOUT

	def _handshake(self, conn: Connection, frames: list[tuple[int, bytes]], events: list) -> None:
		# A client sends exactly one HELLO and then waits for the answer.
		if frames != [(Msg.HELLO, HELLO_BODY)]:
			reason = "incompatible protocol version"
		elif len(self._peers) >= self._max_peers:
			reason = "server is full"
		else:
			peer_id = next(i for i in range(1, self._max_peers + 1) if i not in self._peers)
			conn.send(Msg.WELCOME, bytes([peer_id, *self._peers]))
			self._send_to_all(Msg.PEER_JOINED, bytes([peer_id]))
			self._peers[peer_id] = conn
			events.append(("peer_connected", peer_id))
			return
		conn.send(Msg.REFUSED, reason.encode())
		conn.close()

	def _relay(self, sender: int, body: bytes) -> None:
		target, relayed = body[0], bytes([sender]) + body[1:]
		if target == BROADCAST:
			for peer_id, conn in self._peers.items():
				if peer_id != sender:
					conn.send(Msg.DATA, relayed)
		elif target in self._peers:
			self._peers[target].send(Msg.DATA, relayed)

	def _enqueue(self, peer_id: int) -> None:
		if peer_id in self._queue or peer_id in self._matches:
			return  # already waiting or playing
		self._queue.append(peer_id)
		if len(self._queue) < 2:
			return
		first, second = self._queue[:2]
		del self._queue[:2]
		self._matches[first], self._matches[second] = second, first
		self._peers[first].send(Msg.MATCH_FOUND, bytes([second]))
		self._peers[second].send(Msg.MATCH_FOUND, bytes([first]))

	def _mark_ready(self, peer_id: int) -> None:
		opponent = self._matches.get(peer_id)
		# No opponent: it left while this peer was loading, and PEER_LEFT is already on its way.
		if opponent is None or peer_id in self._ready:
			return
		self._ready.add(peer_id)
		if opponent in self._ready:
			# Both get MATCH_START before either can relay game data, so no client is sent
			# data for a match it has not been told to start.
			self._peers[peer_id].send(Msg.MATCH_START, bytes([opponent]))
			self._peers[opponent].send(Msg.MATCH_START, bytes([peer_id]))

	def _leave_matchmaking(self, peer_id: int) -> None:
		"""Forget a peer that disconnected. Its opponent, if it had one, is idle again and may queue."""
		if peer_id in self._queue:
			self._queue.remove(peer_id)
		opponent = self._matches.pop(peer_id, None)
		if opponent is not None:
			del self._matches[opponent]
			self._ready -= {peer_id, opponent}

	def _send_to_all(self, msg_type: int, body: bytes) -> None:
		for conn in self._peers.values():
			conn.send(msg_type, body)
