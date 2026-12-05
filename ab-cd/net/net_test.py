"""Manual smoke test for net_server and net_client.

Run net_test.tscn in two game instances on the same machine. The first one finds the port free
and hosts; the second one cannot bind it and joins the first. Each greets the other.
"""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node


@gdclass
class net_test(Node):
	def _ready(self) -> None:
		server = self.get_node("NetServer").get_pyscript()
		self._client = self.get_node("NetClient").get_pyscript()
		self._client.connected_to_server.connect(self._on_connected_to_server)
		self._client.connection_failed.connect(self._on_connection_failed)
		self._client.server_disconnected.connect(self._on_server_disconnected)
		self._client.peer_connected.connect(self._on_peer_connected)
		self._client.peer_disconnected.connect(self._on_peer_disconnected)
		self._client.message_received.connect(self._on_message_received)

		self._role = "host" if server.start() else "guest"
		self._log(f"connecting to 127.0.0.1:{server.port}")
		self._client.connect_to_server("127.0.0.1", server.port)

	def _log(self, text: str) -> None:
		print(f"[net_test {self._role}] {text}")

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
