from py4godot.signals import signal, SignalArg
from py4godot.classes import gdclass
from py4godot.classes.Area2D import Area2D

from Assets.Scripts.Boxgeometry import read_shapes, world_shapes

@gdclass
class Hurtbox(Area2D):

	# emitted when an opponent hitbox lands on this hurtbox
	hurt = signal([SignalArg("damage", float), SignalArg("priority", int), SignalArg("health", float)])

	# inactive hurtboxes can't be hit (e.g. invincibility frames)
	active: bool = True

	def _ready(self) -> None:
		self.add_to_group("hurtbox")
		self._shapes = read_shapes(self)

	def world_shapes(self) -> list:
		return world_shapes(self, self._shapes)

	def get_owner_id(self) -> int:
		return self.get_parent().get_instance_id()

	def save_state(self) -> bool:
		return self.active

	def load_state(self, state: bool) -> None:
		self.active = state
