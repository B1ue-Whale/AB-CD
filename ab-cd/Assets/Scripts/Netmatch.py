from py4godot.classes import gdclass
from py4godot.classes.Node2D import Node2D

from Assets.Scripts.Mainmenu import MENU_SCENE, set_menu_notice
from Assets.Scripts.Match import Match, emit_events, match_result
from Assets.Scripts.Playerinput import PlayerInput
from net.rollback import RollbackGame

# how long the result stays on screen before the main menu
RESULT_HOLD = 3.0


class _RollbackMatch(RollbackGame):
	"""Plugs a Match into the rollback netcode.

	Input comes in as two separate streams: the local player's, read from the Inputmanager and
	sent out, and the opponent's, which only ever arrives from the network (or is predicted
	until it does). Each stream drives one player and nothing else.
	"""

	def __init__(self, match: Match, input_manager, local_player: int):
		self._match = match
		self._input_manager = input_manager
		self._local_player = local_player  # index of the local player in match.players
		self._frame = 0
		self._events = {}  # frame -> what happened in it, kept until the frame can no longer be rolled back
		self._health = {}  # frame -> (player 0 health, player 1 health) after that frame
		self._states = {}  # frame -> match state after that frame, so a knockout can be shown as it stood
		self._next_event_frame = 1

	def read_local_input(self) -> bytes:
		return self._input_manager.read_player_input().encode()

	def predict_remote_input(self, last_remote_input: bytes) -> bytes:
		# Expect the opponent to keep the mouse as it is, but not to press a key again every frame.
		return PlayerInput.decode(last_remote_input).without_presses().encode()

	def update(self, local_input: bytes, remote_input: bytes) -> None:
		inputs = [PlayerInput.decode(local_input), PlayerInput.decode(remote_input)]
		if self._local_player == 1:
			inputs.reverse()
		self._frame += 1
		self._events[self._frame] = self._match.step(inputs)
		self._health[self._frame] = tuple(player.health for player in self._match.players)
		self._states[self._frame] = self._match.save_state()

	def save_state(self) -> object:
		return (self._frame, self._match.save_state())

	def load_state(self, state: object) -> None:
		self._frame, match_state = state
		self._match.load_state(match_state)

	def emit_confirmed_events(self, sync_frame: int) -> str | None:
		"""Emit the signals of every frame up to `sync_frame`, each frame once.

		Those frames were simulated with the opponent's real input, so what happened in them
		is final. Later frames may still be re-run with different results.

		Returns the result line for the first confirmed frame in which a player reached 0
		health, and puts the match back to how that frame ended. None while both are alive.
		"""
		while self._next_event_frame <= sync_frame:
			frame = self._next_event_frame
			emit_events(self._events.pop(frame))
			health = self._health.pop(frame)
			state = self._states.pop(frame)
			self._next_event_frame += 1
			result = match_result(health[self._local_player], health[1 - self._local_player])
			if result is not None:
				self._match.load_state(state)
				return result
		return None


@gdclass
class Netmatch(Node2D):
	"""Online match with rollback netcode: Playermain is the local player, PlayerOpponent the remote one.

	The main menu opens this scene once the server has put the player in a match. The scene
	tells the server when it has loaded, and play begins when the opponent's has too. The
	connection is the Network autoload's (net/network.tscn), the one the menu queued on.
	"""

	def _ready(self) -> None:
		self._players = [self.get_node("Playermain").get_pyscript(), self.get_node("PlayerOpponent").get_pyscript()]
		# where the first and the second player start, on both machines
		self._start_positions = [player.global_position for player in self._players]
		self._input_manager = self.get_node("Inputmanager").get_pyscript()
		self._client = self.get_node("/root/Network/NetClient").get_pyscript()
		self._rollback = self.get_node("NetRollback").get_pyscript()
		self._game = None
		self._leaving = False
		self._result_text = ""
		self._result_time = 0.0
		self._opponent = self._client.get_opponent()
		self._client.match_started.connect(self._on_match_started)
		self._client.peer_disconnected.connect(self._on_peer_disconnected)
		self._client.server_disconnected.connect(self._on_server_disconnected)
		self._rollback.session_stopped.connect(self._on_session_stopped)

		if self._client.ready_for_match():
			self._log("loaded, waiting for the opponent")
		else:
			self._log("not in a match: this scene is opened by the main menu once the server has made one")

	def _exit_tree(self) -> None:
		# the client outlives this scene and must not call back into it
		self._client.match_started.disconnect(self._on_match_started)
		self._client.peer_disconnected.disconnect(self._on_peer_disconnected)
		self._client.server_disconnected.disconnect(self._on_server_disconnected)

	def _physics_process(self, delta:float) -> None:
		if self._result_text:
			self._result_time += delta
			if self._result_time >= RESULT_HOLD:
				self._leave(self._result_text, notice=self._result_text)
			return
		session = self._rollback.session
		if session is not None:
			result = self._game.emit_confirmed_events(session.sync_frame)
			if result is not None:
				self._show_result(result)

	def _log(self, text: str) -> None:
		print(f"[game] {text}")

	def _on_peer_disconnected(self, peer_id: int) -> None:
		# once the match runs, NetRollback reports this through session_stopped
		if peer_id == self._opponent and self._game is None:
			self._leave("remote player disconnected")

	def _on_server_disconnected(self, reason: str) -> None:
		# once the match runs, NetRollback reports this through session_stopped
		if self._game is None:
			self._leave(f"disconnected from server: {reason}")

	def _on_match_started(self, peer_id: int) -> None:
		# The simulation must run the two players in the same order on both machines:
		# the one with the lower peer id first.
		local_player = 0 if self._client.get_peer_id() < peer_id else 1
		players = self._players if local_player == 0 else self._players[::-1]
		for player, position in zip(players, self._start_positions):
			player.reset(position)
		self._input_manager.read_player_input()  # drop keys pressed before the match
		self._game = _RollbackMatch(Match(players), self._input_manager, local_player)
		self._rollback.start(self._game, self._client, peer_id)
		self._log("opponent ready, match started")

	def _on_session_stopped(self, reason: str) -> None:
		# a knockout already has its own result, and the connection closing afterwards is expected
		if not self._result_text:
			self._leave(reason)

	def _show_result(self, text: str) -> None:
		"""Stop play and show `text`. The main menu follows once it has been up long enough to read."""
		self._result_text = text
		self._log(f"match result: {text}")
		# not stop(): the opponent may still be missing our inputs for the frames up to this one,
		# and can only reach the same result once it has them
		self._rollback.finish()
		self.get_node("HealthHud").get_pyscript().show_result(text)

	def _leave(self, reason: str, notice: str | None = None) -> None:
		"""The match is over: drop the connection and go back to the main menu."""
		if self._leaving:
			return
		self._leaving = True
		self._log(f"match stopped: {reason}")
		set_menu_notice(notice if notice is not None else f"Match ended: {reason}")
		self._rollback.stop()
		self._client.disconnect_from_server()
		self.get_tree().change_scene_to_file(MENU_SCENE)
