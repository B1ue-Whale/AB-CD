"""Godot node that keeps a two-player game in sync through a net_client with rollback netcode.

Call start() on both machines once the two players are connected. From then on the node runs one
pass of the rollback loop (net.rollback.RollbackSession) per physics frame. Put it after the
net_client in the scene tree, so inputs that arrive in a physics frame are used in that frame.

The session's messages start with the byte net.rollback.INPUT_MESSAGE. Anything else the game
sends through the same net_client has to start with a different byte.

The net_client sends over UDP, which may lose a message. The session makes up for that itself:
each of its messages repeats the inputs the remote player has not acknowledged.
"""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.signals import SignalArg, signal

from net.rollback import (
	FRAME_ADVANTAGE_LIMIT,
	INPUT_MESSAGE,
	MAX_ROLLBACK_FRAMES,
	RollbackError,
	RollbackGame,
	RollbackSession,
)


@gdclass
class net_rollback(Node):
	# Both players must use the same values.
	max_rollback_frames: int = MAX_ROLLBACK_FRAMES
	frame_advantage_limit: int = FRAME_ADVANTAGE_LIMIT

	# The session ended on its own: the connection was lost or the remote player sent bad data.
	session_stopped = signal([SignalArg("reason", str)])

	def __init__(self):
		super().__init__()
		self.session: RollbackSession | None = None  # the running session; its frame counters are readable
		self._client = None
		self._remote_peer = 0
		self._finished = False

	def start(self, game: RollbackGame, client, remote_peer: int) -> None:
		"""Start a session against `remote_peer` through `client`, a connected net_client.

		`game` must be in the same state on both machines when they call this.
		"""
		self.stop()
		self._client = client
		self._remote_peer = remote_peer
		self._finished = False
		self.session = RollbackSession(game, self._send, self.max_rollback_frames, self.frame_advantage_limit)
		client.message_received.connect(self._on_message_received)
		client.peer_disconnected.connect(self._on_peer_disconnected)
		client.server_disconnected.connect(self._on_server_disconnected)

	def finish(self) -> None:
		"""Run no more frames, but keep the session until stop().

		For when the game has ended here. The remote player may not have received the inputs for
		the last frames yet, and without them it never gets to the end of the game itself, so
		they keep being sent for as long as the session is there.
		"""
		self._finished = True

	def stop(self) -> None:
		"""End the session. Emits no signal."""
		if self.session is None:
			return
		self.session = None
		self._client.message_received.disconnect(self._on_message_received)
		self._client.peer_disconnected.disconnect(self._on_peer_disconnected)
		self._client.server_disconnected.disconnect(self._on_server_disconnected)
		self._client = None

	def is_running(self) -> bool:
		return self.session is not None

	def _physics_process(self, delta: float) -> None:
		if self.session is None:
			return
		if self._finished:
			self.session.send_inputs()
		else:
			self.session.advance()

	def _exit_tree(self) -> None:
		self.stop()

	def _send(self, message: bytes) -> None:
		self._client.send(message, self._remote_peer)

	def _on_message_received(self, from_peer: int, data) -> None:
		if self.session is None or from_peer != self._remote_peer:
			return
		message = bytes(data.get_memory_view())
		if message[0] != INPUT_MESSAGE:
			return  # one of the game's own messages
		try:
			self.session.receive(message)
		except RollbackError as exc:
			self._fail(str(exc))

	def _on_peer_disconnected(self, peer_id: int) -> None:
		if peer_id == self._remote_peer:
			self._fail("remote player disconnected")

	def _on_server_disconnected(self, reason: str) -> None:
		self._fail(f"disconnected from server: {reason}")

	def _fail(self, reason: str) -> None:
		if self.session is not None:
			self.stop()
			self.session_stopped.emit(reason)
