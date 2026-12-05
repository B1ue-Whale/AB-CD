"""Manual smoke test for net_rollback.

Start the dedicated server on this machine and run rollback_test.tscn in two game instances,
like net_test.tscn. The two play a tiny scripted game against each other through the server.
Each prints the game state every 120 frames, once both players' real inputs for that frame are
in. The frame, positions and checksum must be the same in both instances; the rollback counts
differ.
"""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node

from net.protocol import DEFAULT_PORT
from net.rollback import RollbackGame

REPORT_INTERVAL = 120  # frames


class _TestGame(RollbackGame):
	"""One counter per player, moved up or down by that player's scripted input."""

	def __init__(self, local_player: int):
		self.reports: dict[int, str] = {}  # frame -> state description, for every REPORT_INTERVAL-th frame
		self._local_player = local_player
		self._frame = 0
		self._positions = [0, 0]
		self._checksum = 0
		self._inputs_read = 0

	def read_local_input(self) -> bytes:
		# Changes every few frames, at a different pace per player, so predictions keep failing.
		self._inputs_read += 1
		return bytes([self._inputs_read // (7 + 4 * self._local_player) % 3])

	def predict_remote_input(self, last_remote_input: bytes) -> bytes:
		return last_remote_input or b"\x01"

	def update(self, local_input: bytes, remote_input: bytes) -> None:
		inputs = [local_input, remote_input] if self._local_player == 0 else [remote_input, local_input]
		self._frame += 1
		for player in (0, 1):
			self._positions[player] += inputs[player][0] - 1
		self._checksum = (self._checksum * 31 + self._positions[0] * 7 + self._positions[1]) % 1_000_003
		if self._frame % REPORT_INTERVAL == 0:
			self.reports[self._frame] = f"positions {self._positions} checksum {self._checksum}"

	def save_state(self) -> object:
		return (self._frame, tuple(self._positions), self._checksum)

	def load_state(self, state: object) -> None:
		self._frame, positions, self._checksum = state
		self._positions = list(positions)


@gdclass
class rollback_test(Node):
	def _ready(self) -> None:
		self._client = self.get_node("NetClient").get_pyscript()
		self._rollback = self.get_node("NetRollback").get_pyscript()
		self._game = None
		self._next_report = REPORT_INTERVAL
		self._client.connection_failed.connect(self._on_connection_failed)
		self._client.peer_connected.connect(self._on_peer_connected)
		self._rollback.session_stopped.connect(self._on_session_stopped)

		self._log(f"connecting to 127.0.0.1:{DEFAULT_PORT}")
		self._client.connect_to_server("127.0.0.1", DEFAULT_PORT)

	def _physics_process(self, delta: float) -> None:
		session = self._rollback.session
		if session is None:
			return
		while session.sync_frame >= self._next_report:
			report = self._game.reports.pop(self._next_report)
			self._log(f"frame {self._next_report}: {report} ({session.rollback_count} rollbacks so far)")
			self._next_report += REPORT_INTERVAL

	def _log(self, text: str) -> None:
		# peer 0 until the server has given this instance its id
		print(f"[rollback_test peer {self._client.get_peer_id()}] {text}")

	def _on_connection_failed(self, reason: str) -> None:
		self._log(f"connection failed: {reason}")

	def _on_peer_connected(self, peer_id: int) -> None:
		# The player with the lower peer id is player 0 on both machines.
		self._game = _TestGame(0 if self._client.get_peer_id() < peer_id else 1)
		self._next_report = REPORT_INTERVAL
		self._rollback.start(self._game, self._client, peer_id)
		self._log(f"session started against peer {peer_id}")

	def _on_session_stopped(self, reason: str) -> None:
		self._log(f"session stopped: {reason}")
