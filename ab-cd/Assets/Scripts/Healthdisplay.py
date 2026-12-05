from py4godot.classes import gdclass
from py4godot.classes.CanvasLayer import CanvasLayer


@gdclass
class Healthdisplay(CanvasLayer):
	"""The two health bars. Playermain is the bar on the left, PlayerOpponent the bar on the right.

	Reads the health the simulation currently has, so a rollback puts the bars back
	together with the players.
	"""

	def _ready(self) -> None:
		match = self.get_parent()
		self._local = match.get_node("Playermain").get_pyscript()
		self._remote = match.get_node("PlayerOpponent").get_pyscript()
		self._local_bar = self.get_node("LocalHealth")
		self._remote_bar = self.get_node("RemoteHealth")
		self._local_label = self.get_node("LocalHealth/Label")
		self._remote_label = self.get_node("RemoteHealth/Label")
		self._local_bar.max_value = self._local.max_health
		self._remote_bar.max_value = self._remote.max_health
		self._result = self.get_node("Result")
		self._result_shade = self.get_node("ResultShade")
		self._show()

	def show_result(self, text: str) -> None:
		"""Show the outcome of the match in the middle of the screen."""
		self._result.text = text
		self._result.visible = True
		self._result_shade.visible = True

	def _process(self, delta: float) -> None:
		self._show()

	def _show(self) -> None:
		self._local_bar.value = self._local.health
		self._remote_bar.value = self._remote.health
		self._local_label.text = f"{self._local.health:.0f}"
		self._remote_label.text = f"{self._remote.health:.0f}"
