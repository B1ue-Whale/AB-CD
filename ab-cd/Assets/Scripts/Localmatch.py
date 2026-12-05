from py4godot.classes import gdclass
from py4godot.classes.Node2D import Node2D

from Assets.Scripts.Match import Match, emit_events, match_result

@gdclass
class Localmatch(Node2D):
	"""Offline match on one machine: both players follow the local mouse and keyboard."""

	def _ready(self) -> None:
		self._input_manager = self.get_node("Inputmanager").get_pyscript()
		self._match = Match([
			self.get_node("Playermain").get_pyscript(),
			self.get_node("PlayerOpponent").get_pyscript(),
		])
		self._hud = self.get_node("HealthHud").get_pyscript()
		self._over = False

	def _physics_process(self, delta:float) -> None:
		if self._over:
			return
		player_input = self._input_manager.read_player_input()
		emit_events(self._match.step([player_input, player_input]))
		# Playermain is the local player, the same one the online match calls "you"
		local, remote = self._match.players
		result = match_result(local.health, remote.health)
		if result is not None:
			self._over = True
			self._hud.show_result(result)
