from py4godot.signals import signal, SignalArg
from py4godot.classes import gdclass
from py4godot.classes.Area2D import Area2D

from Assets.Scripts.Boxgeometry import overlaps, read_shapes, world_shapes

@gdclass
class Hitbox(Area2D):

	# emitted once per opponent hurtbox this hitbox damages
	hit_landed = signal([SignalArg("damage", float)])
	# emitted when an opponent nullbox cancels this hitbox
	nullified = signal()

	damage: float = 10.0
	# a nullbox cancels this hitbox only if the nullbox's priority is at least this high
	priority: int = 0
	# hitboxes only resolve collisions while active; change it with activate() / deactivate()
	active: bool = True

	def _ready(self) -> None:
		self.add_to_group("hitbox")
		self.is_nullified = False
		self._hit_owner_ids = frozenset()
		self._shapes = read_shapes(self)
		# hidden while inactive, so debug collision shapes and child effects only show during the attack
		self.visible = self.active

	def resolve(self, nullboxes: list, hurtboxes: list, events: list) -> None:
		"""Check this hitbox against one opponent's nullboxes and hurtboxes for the current frame.

		No signal is emitted here, because rollback netcode may re-run or undo the frame. Each
		one is added to `events` as (node, signal name, arguments) for the match to emit later.
		"""
		if not self.active or self.is_nullified:
			return
		shapes = self.world_shapes()

		# nullboxes are always checked before hurtboxes, so a nullbox wins when both are touched
		for nullbox in nullboxes:
			if nullbox.active and nullbox.priority >= self.priority and overlaps(shapes, nullbox.world_shapes()):
				self.is_nullified = True
				events.append((nullbox, "hitbox_nullified", (self.damage,)))
				events.append((self, "nullified", ()))
				return

		for hurtbox in hurtboxes:
			owner_id = hurtbox.get_owner_id()
			# one attack hits each opponent once, even if it overlaps several of their hurtboxes
			if not hurtbox.active or owner_id in self._hit_owner_ids:
				continue
			if overlaps(shapes, hurtbox.world_shapes()):
				self._hit_owner_ids |= {owner_id}
				# health changes here, with the rest of the frame's state, so a rollback undoes it
				owner = hurtbox.get_parent().get_pyscript()
				owner.take_damage(self.damage)
				events.append((hurtbox, "hurt", (self.damage, self.priority, owner.health)))
				events.append((self, "hit_landed", (self.damage,)))

	def activate(self) -> None:
		self.reset()
		self.active = True
		self.visible = True

	def deactivate(self) -> None:
		self.active = False
		self.visible = False

	def reset(self) -> None:
		self.is_nullified = False
		self._hit_owner_ids = frozenset()

	def world_shapes(self) -> list:
		return world_shapes(self, self._shapes)

	def get_owner_id(self) -> int:
		return self.get_parent().get_instance_id()

	def save_state(self) -> tuple:
		return (self.active, self.is_nullified, self._hit_owner_ids, self.rotation)

	def load_state(self, state: tuple) -> None:
		self.active, self.is_nullified, self._hit_owner_ids, self.rotation = state
		self.visible = self.active
