"""Manual smoke test for net_client against the dedicated server.

Start the server on this machine (`python -m net.dedicated_server`, from the project folder),
then run net_test.tscn in two game instances. Both connect to it and each greets the other.
"""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node

from net.protocol import DEFAULT_PORT


@gdclass
class net_test(Node):
	def _ready(self) -> None:
		self._client = self.get_node("NetClient").get_pyscript()
		self._client.connected_to_server.connect(self._on_connected_to_server)
		self._client.connection_failed.connect(self._on_connection_failed)
		self._client.server_disconnected.connect(self._on_server_disconnected)
		self._client.peer_connected.connect(self._on_peer_connected)
		self._client.peer_disconnected.connect(self._on_peer_disconnected)
		self._client.message_received.connect(self._on_message_received)

		self._log(f"connecting to 127.0.0.1:{DEFAULT_PORT}")
		self._client.connect_to_server("127.0.0.1", DEFAULT_PORT)

	def _log(self, text: str) -> None:
		# peer 0 until the server has given this instance its id
		print(f"[net_test peer {self._client.get_peer_id()}] {text}")

	def _on_connected_to_server(self, peer_id: int) -> None:
		self._log(f"connected as peer {peer_id}")

	def _on_connection_failed(self, reason: str) -> None:
		self._log(f"connection failed: {reason}")

	def _on_server_disconnected(self, reason: str) -> None:
		self._log(f"disconnected: {reason}")

	def _on_peer_connected(self, peer_id: int) -> None:
		self._log(f"peer {peer_id} connected")
		self._client.send(f"hello from peer {self._client.get_peer_id()}".encode(), peer_id)

	def _on_peer_disconnected(self, peer_id: int) -> None:
		self._log(f"peer {peer_id} disconnected")

	def _on_message_received(self, from_peer: int, data) -> None:
		self._log(f"peer {from_peer} says: {bytes(data.get_memory_view()).decode()}")
