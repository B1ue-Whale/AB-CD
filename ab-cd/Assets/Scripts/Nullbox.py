from py4godot.signals import signal, SignalArg
from py4godot.classes import gdclass
from py4godot.classes.Area2D import Area2D

from Assets.Scripts.Boxgeometry import read_shapes, world_shapes

@gdclass
class Nullbox(Area2D):

	# emitted when this nullbox cancels an opponent hitbox
	hitbox_nullified = signal([SignalArg("damage", float)])

	# cancels opponent hitboxes whose priority is this value or lower
	priority: int = 0
	# nullboxes only cancel hitboxes while active; change it with activate() / deactivate()
	active: bool = True

	def _ready(self) -> None:
		self.add_to_group("nullbox")
		self._shapes = read_shapes(self)
		# hidden while inactive, so debug collision shapes and child effects only show while it is up
		self.visible = self.active

	def activate(self) -> None:
		self.active = True
		self.visible = True

	def deactivate(self) -> None:
		self.active = False
		self.visible = False

	def world_shapes(self) -> list:
		return world_shapes(self, self._shapes)

	def get_owner_id(self) -> int:
		return self.get_parent().get_instance_id()

	def save_state(self) -> bool:
		return self.active

	def load_state(self, state: bool) -> None:
		self.active = state
		self.visible = state
