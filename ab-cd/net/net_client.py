"""Godot node that connects to the dedicated server and exchanges messages with the other clients.

This is the game's whole share of the network: it never listens for connections itself. The
server (net/dedicated_server.py) runs on its own and relays every message between the clients.

The server also makes the matches: queue_for_match() puts this client in its queue,
`match_found` names the opponent, and after both have called ready_for_match() each gets
`match_started`.

Payloads are raw, non-empty bytes. `message_received` delivers them as a PackedByteArray; turn
that back into Python bytes with `bytes(data.get_memory_view())`.

The connection is UDP. Everything about peers and matches is delivered reliably and in order,
but a payload travels in a single datagram: it can be at most net.protocol.MAX_PAYLOAD_SIZE
bytes, and it may get lost, arrive twice or arrive after one that was sent later.
"""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.core import PackedByteArray
from py4godot.signals import SignalArg, signal

from net.protocol import BROADCAST, DEFAULT_PORT
from net.udp_client import UdpClient


@gdclass
class net_client(Node):
	connected_to_server = signal([SignalArg("peer_id", int)])  # peer_id is our own id
	connection_failed = signal([SignalArg("reason", str)])
	server_disconnected = signal([SignalArg("reason", str)])
	peer_connected = signal([SignalArg("peer_id", int)])  # also emitted for peers that were already there
	peer_disconnected = signal([SignalArg("peer_id", int)])
	message_received = signal([SignalArg("from_peer", int), SignalArg("data", PackedByteArray)])
	match_found = signal([SignalArg("peer_id", int)])  # peer_id is the opponent; load the match, then ready_for_match()
	match_started = signal([SignalArg("peer_id", int)])  # the opponent is ready too: start playing

	def __init__(self):
		super().__init__()
		self._client = UdpClient()

	def connect_to_server(self, host: str, port: int = DEFAULT_PORT) -> None:
		"""Start connecting. Answers with connected_to_server or connection_failed."""
		self._client.connect(host, port)

	def disconnect_from_server(self) -> None:
		"""Leave the server, or give up connecting. Emits no signal."""
		self._client.close()

	def is_connected_to_server(self) -> bool:
		return self._client.connected

	def get_peer_id(self) -> int:
		"""Our id on the server (1 or higher), or 0 while not connected."""
		return self._client.peer_id

	def get_peers(self) -> list[int]:
		"""Ids of the other connected clients."""
		return list(self._client.peers)

	def queue_for_match(self) -> bool:
		"""Join the server's queue. Answers with match_found once a second player is queued. Returns False while not connected."""
		return self._client.queue()

	def get_opponent(self) -> int:
		"""Id of the peer we are in a match with, or 0 while not in a match."""
		return self._client.opponent

	def ready_for_match(self) -> bool:
		"""Tell the server the match is loaded. Answers with match_started. Returns False while not in a match."""
		return self._client.ready()

	def send(self, data: bytes | PackedByteArray, to_peer: int = BROADCAST) -> bool:
		"""Send non-empty data to one peer, or to every other peer by default. It is sent once and may not arrive.

		Returns False while not connected. Raises ValueError for empty or oversized data.
		"""
		if isinstance(data, PackedByteArray):
			# get_memory_view() crashes the engine on an empty array.
			data = bytes(data.get_memory_view()) if data.size() else b""
		return self._client.send(data, to_peer)

	def _physics_process(self, delta: float) -> None:
		# UdpClient event names are the names of this node's signals.
		for name, *args in self._client.poll():
			if name == "message_received":
				# Signals cannot carry Python bytes (emitting them crashes the engine).
				args[1] = PackedByteArray.from_memory_view(memoryview(args[1]))
			getattr(self, name).emit(*args)

	def _exit_tree(self) -> None:
		self.disconnect_from_server()
