"""Relay server: assigns peer ids, announces joins and leaves, and forwards DATA between clients.
Two players never send to each other: everything one sends the other goes through here.

It is also the matchmaker. A client that sends QUEUE waits in the queue until a second one is
there; the two are then put in a match and each is told its opponent with MATCH_FOUND. Once
both have answered READY, both get MATCH_START and begin to play.

The server is a process of its own (net/dedicated_server.py) that every player connects to as a
client. No player's game runs it.

Everything goes through one UDP socket. A client is known by the address its datagrams come
from; net/connection.py makes a connection out of them. DATA is forwarded as it comes, so it
can get lost or arrive out of order. The other messages are reliable.

Pure Python (no Godot imports) and no threads. Call `poll()` regularly; it never blocks. `wait()`
sleeps until there is something for `poll()` to read.
"""
import functools
import select
import socket
import time

from net.connection import Connection
from net.protocol import BROADCAST, DEFAULT_PORT, HELLO_BODY, Msg, ProtocolError, decode_datagram, encode_datagram


class UdpServer:
	def __init__(self):
		self._sock: socket.socket | None = None
		self._max_peers = 0
		self._peers: dict[int, Connection] = {}
		self._addresses: dict[tuple, int] = {}  # where a peer's datagrams come from -> its id
		self._queue: list[int] = []  # peers waiting for a match, the one waiting longest first
		self._matches: dict[int, int] = {}  # peer in a match -> its opponent
		self._ready: set[int] = set()  # peers in a match that have loaded it

	@property
	def running(self) -> bool:
		return self._sock is not None

	@property
	def port(self) -> int:
		"""The port being listened on, or 0 when stopped."""
		return self._sock.getsockname()[1] if self._sock else 0

	@property
	def peers(self) -> list[int]:
		return list(self._peers)

	def start(self, port: int = DEFAULT_PORT, max_peers: int = 2, bind_address: str = "0.0.0.0") -> None:
		"""Listen for clients (IPv4). Raises OSError if the address cannot be bound."""
		if not 1 <= max_peers <= 255:
			raise ValueError("max_peers must be between 1 and 255")
		self.stop()
		sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
		try:
			sock.bind((bind_address, port))
			sock.setblocking(False)
		except OSError:
			sock.close()
			raise
		self._sock = sock
		self._max_peers = max_peers

	def stop(self) -> None:
		"""Stop listening and drop every client."""
		for conn in self._peers.values():
			conn.close()
		self._peers.clear()
		self._addresses.clear()
		self._queue.clear()
		self._matches.clear()
		self._ready.clear()
		if self._sock is not None:
			self._sock.close()
			self._sock = None

	def wait(self, timeout: float) -> None:
		"""Sleep until a datagram has arrived for `poll()`, or `timeout` seconds have passed.

		This is what lets the server relay a message the moment it arrives without spinning in
		between. Keep `timeout` short: only `poll()` sends reliable messages again and notices
		clients that have gone silent.
		"""
		if self._sock is None:
			time.sleep(timeout)
		else:
			select.select([self._sock], [], [], timeout)

	def poll(self) -> list[tuple[str, int]]:
		"""Service the socket. Returns ("peer_connected" | "peer_disconnected", peer_id) events."""
		events: list[tuple[str, int]] = []
		if self._sock is None:
			return events
		for datagram, address in self._read():
			peer_id = self._addresses.get(address)
			if peer_id is None:
				self._handshake(datagram, address, events)
				continue
			conn = self._peers[peer_id]
			message = conn.receive(datagram)
			if message is None:
				continue
			msg_type, body = message
			if msg_type == Msg.DATA and len(body) > 1:  # target id + non-empty payload
				self._relay(peer_id, body)
			elif msg_type == Msg.QUEUE and not body:
				self._enqueue(peer_id)
			elif msg_type == Msg.READY and not body:
				self._mark_ready(peer_id)
			else:
				conn.fail("unexpected message")

		for address, peer_id in list(self._addresses.items()):
			conn = self._peers[peer_id]
			conn.update()
			if conn.error is not None:
				del self._addresses[address], self._peers[peer_id]
				conn.close()
				self._leave_matchmaking(peer_id)
				# PEER_LEFT is also how the opponent of a peer in a match learns that the match is over.
				self._send_to_all(Msg.PEER_LEFT, bytes([peer_id]))
				events.append(("peer_disconnected", peer_id))
		return events

	def _read(self):
		"""Yield the (datagram, address) pairs that are waiting on the socket."""
		while True:
			try:
				yield self._sock.recvfrom(65535)
			except ConnectionResetError:
				# Windows saying that something sent earlier reached a closed port, without saying
				# whose. That client is gone and will time out; the datagrams behind this are fine.
				continue
			except OSError:  # BlockingIOError when nothing is waiting; anything else can wait for the next poll
				return

	def _send(self, address: tuple, datagram: bytes) -> None:
		try:
			self._sock.sendto(datagram, address)
		except OSError:
			# Not sent, which is no different from sent and lost. With one socket for every
			# client, an error here cannot be pinned on the client this datagram was for.
			pass

	def _handshake(self, datagram: bytes, address: tuple, events: list) -> None:
		"""Deal with a datagram from an address that is not a peer's: a new client has to open with HELLO."""
		try:
			msg_type, _seq, _ack, body = decode_datagram(datagram)
		except ProtocolError:
			return
		if msg_type != Msg.HELLO:
			return  # typically a client that was dropped and has not noticed yet
		if body != HELLO_BODY:
			reason = "incompatible protocol version"
		elif len(self._peers) >= self._max_peers:
			reason = "server is full"
		else:
			peer_id = next(i for i in range(1, self._max_peers + 1) if i not in self._peers)
			conn = Connection(functools.partial(self._send, address))
			conn.receive(datagram)  # so that the HELLO gets acknowledged
			conn.send(Msg.WELCOME, bytes([peer_id, *self._peers]))
			self._send_to_all(Msg.PEER_JOINED, bytes([peer_id]))
			self._peers[peer_id] = conn
			self._addresses[address] = peer_id
			events.append(("peer_connected", peer_id))
			return
		# No connection is kept for a client that is turned down. If this gets lost, the client
		# sends HELLO again and gets the same answer.
		self._send(address, encode_datagram(Msg.REFUSED, 0, 0, reason.encode()))

	def _relay(self, sender: int, body: bytes) -> None:
		target, relayed = body[0], bytes([sender]) + body[1:]
		if target == BROADCAST:
			for peer_id, conn in self._peers.items():
				if peer_id != sender:
					conn.send(Msg.DATA, relayed, reliable=False)
		elif target in self._peers:
			self._peers[target].send(Msg.DATA, relayed, reliable=False)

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
			# One player's MATCH_START can reach it later than the other's first game data. That
			# data is not missed: the rollback session sends an input until it is acknowledged.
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
