"""Godot node that runs the relay server. Add it to a scene and call start()."""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.signals import SignalArg, signal

from net.protocol import DEFAULT_PORT
from net.tcp_server import TcpServer


@gdclass
class net_server(Node):
	port: int = DEFAULT_PORT
	max_peers: int = 2
	bind_address: str = "0.0.0.0"  # every IPv4 interface; "127.0.0.1" accepts clients on this machine only

	peer_connected = signal([SignalArg("peer_id", int)])
	peer_disconnected = signal([SignalArg("peer_id", int)])

	def __init__(self):
		super().__init__()
		self._server = TcpServer()

	def start(self) -> bool:
		"""Start listening with the exported settings. Returns False if that is not possible."""
		try:
			self._server.start(self.port, self.max_peers, self.bind_address)
		except (OSError, ValueError) as exc:
			print(f"net_server: cannot listen on {self.bind_address}:{self.port}: {exc}")
			return False
		return True

	def stop(self) -> None:
		self._server.stop()

	def is_running(self) -> bool:
		return self._server.running

	def _physics_process(self, delta: float) -> None:
		# TcpServer event names are the names of this node's signals.
		for name, peer_id in self._server.poll():
			getattr(self, name).emit(peer_id)

	def _exit_tree(self) -> None:
		self.stop()
