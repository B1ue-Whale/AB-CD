from py4godot.classes import gdclass
from py4godot.classes.Node2D import Node2D

GAME_SCENE = "res://Assets/game_scene.tscn"
MENU_SCENE = "res://Assets/main_menu.tscn"

# shown once on the menu when a match sends the player back here
_notice = ""


def set_menu_notice(text: str) -> None:
	global _notice
	_notice = text


@gdclass
class Mainmenu(Node2D):
	"""Main menu. Start game queues the player on the server, which opens the game scene once it has made a match.

	The connection belongs to the Network autoload (net/network.tscn), so it stays up when
	this scene is replaced by the game scene.
	"""

	# address of the server to queue on. Leave empty to host it, or to use one already running on this machine
	join_address: str = ""

	def _ready(self) -> None:
		network = self.get_node("/root/Network")
		self._server = network.get_node("NetServer").get_pyscript()
		self._client = network.get_node("NetClient").get_pyscript()
		self._start_button = self.get_node("Startgame")
		self._status = self.get_node("Status")
		self._start_button.pressed.connect(self._on_start_pressed)
		self._client.connected_to_server.connect(self._on_connected_to_server)
		self._client.connection_failed.connect(self._on_connection_failed)
		self._client.server_disconnected.connect(self._on_server_disconnected)
		self._client.match_found.connect(self._on_match_found)
		self._show_notice()

	def _show_notice(self) -> None:
		global _notice
		if _notice:
			self._show(_notice)
			_notice = ""

	def _exit_tree(self) -> None:
		# the client outlives this scene and must not call back into it
		self._client.connected_to_server.disconnect(self._on_connected_to_server)
		self._client.connection_failed.disconnect(self._on_connection_failed)
		self._client.server_disconnected.disconnect(self._on_server_disconnected)
		self._client.match_found.disconnect(self._on_match_found)

	def _on_start_pressed(self) -> None:
		# one request at a time: the button comes back if the server cannot be reached or is lost
		self._start_button.disabled = True
		host = self.join_address
		if not host:
			# no room for a second server on this machine means one is already running here: use it
			if not self._server.is_running():
				self._server.start()
			host = "127.0.0.1"
		self._show(f"Connecting to {host}:{self._server.port}...")
		self._client.connect_to_server(host, self._server.port)

	def _on_connected_to_server(self, peer_id: int) -> None:
		self._client.queue_for_match()
		self._show("Queued. Waiting for an opponent...")

	def _on_connection_failed(self, reason: str) -> None:
		self._show(f"Could not connect: {reason}")
		self._start_button.disabled = False

	def _on_server_disconnected(self, reason: str) -> None:
		self._show(f"Lost the server: {reason}")
		self._start_button.disabled = False

	def _on_match_found(self, peer_id: int) -> None:
		self._show("Match found!")
		self.get_tree().change_scene_to_file(GAME_SCENE)

	def _show(self, text: str) -> None:
		self._status.text = text
		print(f"[menu] {text}")
