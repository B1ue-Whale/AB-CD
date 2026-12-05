"""The simulation of one match: two players, advanced one frame at a time.

Everything a step changes is covered by save_state() / load_state(), and a step emits no
signals, so rollback netcode can re-run frames freely.
"""


class Match:
	def __init__(self, players: list):
		"""`players` are the two Playercontroller scripts, in an order that is the same on every machine."""
		self.players = players

	def step(self, inputs: list) -> list:
		"""Advance one frame. `inputs` holds one PlayerInput per player, in player order.

		Returns what happened as a list of (node, signal name, arguments), to pass to
		emit_events() once the frame is certain to stand.
		"""
		for player, player_input in zip(self.players, inputs):
			player.tick(player_input)
		events = []
		for attacker, defender in (self.players, self.players[::-1]):
			for hitbox in attacker.hitboxes:
				hitbox.resolve(defender.nullboxes, defender.hurtboxes, events)
		return events

	def save_state(self) -> tuple:
		return tuple(player.save_state() for player in self.players)

	def load_state(self, state: tuple) -> None:
		for player, player_state in zip(self.players, state):
			player.load_state(player_state)


def emit_events(events: list) -> None:
	for node, signal_name, arguments in events:
		getattr(node, signal_name).emit(*arguments)


def match_result(local_health: float, remote_health: float) -> str | None:
	"""The line to show once a confirmed frame has a player at 0 health, or None while both are alive.

	Both reaching 0 on the same frame is a draw: neither one outlasted the other.
	"""
	if local_health > 0.0 and remote_health > 0.0:
		return None
	if local_health <= 0.0 and remote_health <= 0.0:
		return "Draw"
	if remote_health <= 0.0:
		return "You Win!"
	return "You Lose"
