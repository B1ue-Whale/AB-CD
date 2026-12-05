from py4godot.methods import private
from py4godot.classes import gdclass
from py4godot.classes.core import Vector2
from py4godot.classes.CharacterBody2D import CharacterBody2D

# seconds per simulation frame; one frame runs per physics tick, at Godot's default of 60 per second
TICK = 1.0 / 60.0

@gdclass
class Playercontroller(CharacterBody2D):

	# top speed in pixels per second
	max_speed: float = 300.0
	# how fast the player speeds up / turns toward the target (pixels per second^2); lower = more inertia
	acceleration: float = 600.0
	# how fast the player slows down once it has no target (pixels per second^2); lower = more glide
	friction: float = 900.0
	# distance from the target at which the player starts easing off its speed
	slowdown_radius: float = 120.0
	# distance at which the target counts as reached
	stop_distance: float = 4.0

	# A: how long the sweep hitbox stays out (seconds)
	sweep_duration: float = 0.2
	# B: how long the guard nullbox stays up (seconds)
	guard_duration: float = 0.6
	# C and D: dash speed (pixels per second) and how long the dash lasts (seconds)
	dash_speed: float = 900.0
	dash_duration: float = 0.25

	# health at the start of a match; hits take it down and it never goes below zero
	max_health: float = 150.0

	def _ready(self) -> None:
		self._sweep_hitbox = self.get_node("SweepHitbox").get_pyscript()
		self._guard_nullbox = self.get_node("GuardNullbox").get_pyscript()
		self._dash_hitbox = self.get_node("DashHitbox").get_pyscript()
		self._dash_nullbox = self.get_node("DashNullbox").get_pyscript()
		# what a match checks against the opponent's boxes
		self.hitboxes = [self._sweep_hitbox, self._dash_hitbox]
		self.nullboxes = [self._guard_nullbox, self._dash_nullbox]
		self.hurtboxes = [self.get_node("Hurtbox").get_pyscript()]
		self._boxes = self.hitboxes + self.nullboxes + self.hurtboxes
		self._abilities = {
			"q": self.ability_a,
			"w": self.ability_b,
			"e": self.ability_c,
			"r": self.ability_d,
		}
		# where this frame's input points; set at the start of every tick
		self._cursor = self.global_position
		self._sweep_time_left = 0.0
		self._guard_time_left = 0.0
		self._dash_time_left = 0.0
		self._dash_direction = Vector2.new3(1.0, 0.0)
		# the hitbox or nullbox that is out for the current dash
		self._dash_box = None
		self.health = self.max_health

		# the signal only reports a hit once the frame stands; take_damage() already changed health
		self.hurtboxes[0].hurt.connect(self._on_hurt)
		self._guard_nullbox.hitbox_nullified.connect(self._on_hitbox_nullified)
		self._dash_nullbox.hitbox_nullified.connect(self._on_hitbox_nullified)

		# arena walls are static, so the inside edge and this body's radius can be cached
		self._arena_bounds = self._read_arena_bounds()
		self._body_radius = self._read_body_radius()
		self._keep_inside_arena()
		self._start_state = self.save_state()

	def tick(self, player_input) -> None:
		"""Advance this player by one simulation frame, driven by its own PlayerInput for that frame.

		Together with save_state() / load_state() this is everything rollback netcode needs:
		nothing here reads live input, and every value it changes is part of the saved state.
		"""
		self._cursor = Vector2.new3(float(player_input.cursor_x), float(player_input.cursor_y))
		for key in player_input.pressed:
			self._abilities[key]()
		self._update_box_timers()

		if self._dash_time_left > 0.0:
			self._update_dash()
			return

		to_target = self._cursor - self.global_position
		distance = to_target.length()

		if player_input.mouse_held and distance > self.stop_distance:
			desired_speed = self.max_speed * min(1.0, distance / self.slowdown_radius)
			desired_velocity = to_target.normalized() * float(desired_speed)
			self.velocity = self.velocity.move_toward(desired_velocity, self.acceleration * TICK)
		else:
			self.velocity = self.velocity.move_toward(Vector2.new3(0.0, 0.0), self.friction * TICK)

		self._move()

	# A: sweeping attack, a cone hitbox (priority 0) aimed at the cursor
	def ability_a(self) -> None:
		self._sweep_hitbox.rotation = self._get_aim_direction().angle()
		self._sweep_hitbox.activate()
		self._sweep_time_left = self.sweep_duration

	# B: a nullbox (priority 1) around the player for guard_duration seconds
	def ability_b(self) -> None:
		self._guard_nullbox.activate()
		self._guard_time_left = self.guard_duration

	# C: dash toward the cursor with a hitbox (priority 1) the same shape as the hurtbox
	def ability_c(self) -> None:
		self._start_dash(self._dash_hitbox)

	# D: dash toward the cursor with a nullbox (priority 0) slightly bigger than the hurtbox
	def ability_d(self) -> None:
		self._start_dash(self._dash_nullbox)

	def take_damage(self, amount: float) -> None:
		"""Lose `amount` health. A hit cannot take the player below zero."""
		self.health = max(0.0, self.health - float(amount))

	def save_state(self) -> tuple:
		position = self.global_position
		velocity = self.velocity
		return (
			position.x, position.y, velocity.x, velocity.y, self.health,
			self._sweep_time_left, self._guard_time_left, self._dash_time_left,
			self._dash_direction.x, self._dash_direction.y, self._dash_box,
			tuple(box.save_state() for box in self._boxes),
		)

	def load_state(self, state: tuple) -> None:
		(
			x, y, velocity_x, velocity_y, self.health,
			self._sweep_time_left, self._guard_time_left, self._dash_time_left,
			dash_x, dash_y, self._dash_box,
			box_states,
		) = state
		self.global_position = Vector2.new3(x, y)
		self.velocity = Vector2.new3(velocity_x, velocity_y)
		self._dash_direction = Vector2.new3(dash_x, dash_y)
		for box, box_state in zip(self._boxes, box_states):
			box.load_state(box_state)

	def reset(self, position: Vector2) -> None:
		"""Go back to how the player was when the scene loaded, standing at `position`."""
		self.load_state(self._start_state)
		self.global_position = position
		self._keep_inside_arena()

	def _on_hurt(self, damage, priority, health) -> None:
		print(f"{self.get_name()} was hit for {damage} damage (hitbox priority {priority}), {health:.0f} hp left")

	def _on_hitbox_nullified(self, damage) -> None:
		print(f"{self.get_name()} nullified a hit worth {damage} damage")

	@private
	def _move(self) -> None:
		self.global_position = self.global_position + self.velocity * TICK
		# movement is applied by hand so rollback can re-run frames; the arena's wall shapes
		# still decide where the body stops
		self._keep_inside_arena()

	@private
	def _read_arena_bounds(self):
		"""World-space inside edge of the arena's wall rectangles: (min_x, max_x, min_y, max_y).

		Each wall is a rectangle that sits entirely to one side of the arena center. The inner
		edge is the side of that wall that faces the middle.
		"""
		arena = self.get_parent().get_node("Arena")
		inner_left = inner_right = inner_top = inner_bottom = None
		for index in range(arena.get_child_count()):
			child = arena.get_child(index)
			if child.get_class() != "CollisionShape2D" or child.shape is None:
				continue
			if child.shape.get_class() != "RectangleShape2D":
				continue
			half = child.shape.size * 0.5
			center_x = float(child.position.x)
			center_y = float(child.position.y)
			half_x = float(half.x)
			half_y = float(half.y)
			if center_x + half_x < 0.0:
				edge = center_x + half_x
				inner_left = edge if inner_left is None else max(inner_left, edge)
			elif center_x - half_x > 0.0:
				edge = center_x - half_x
				inner_right = edge if inner_right is None else min(inner_right, edge)
			if center_y + half_y < 0.0:
				edge = center_y + half_y
				inner_top = edge if inner_top is None else max(inner_top, edge)
			elif center_y - half_y > 0.0:
				edge = center_y - half_y
				inner_bottom = edge if inner_bottom is None else min(inner_bottom, edge)
		if None in (inner_left, inner_right, inner_top, inner_bottom):
			print(f"{self.get_name()}: arena has no enclosing walls, so it will not contain the player")
			return None
		origin = arena.global_position
		return (
			float(origin.x) + inner_left,
			float(origin.x) + inner_right,
			float(origin.y) + inner_top,
			float(origin.y) + inner_bottom,
		)

	@private
	def _read_body_radius(self) -> float:
		"""World radius of this body's circle, the shape that has to stay inside the arena."""
		for index in range(self.get_child_count()):
			child = self.get_child(index)
			if child.get_class() != "CollisionShape2D" or child.shape is None:
				continue
			if child.shape.get_class() == "CircleShape2D":
				return float(child.shape.radius) * abs(float(self.global_scale.x))
		return 0.0

	@private
	def _keep_inside_arena(self) -> None:
		if self._arena_bounds is None:
			return
		min_x, max_x, min_y, max_y = self._arena_bounds
		radius = self._body_radius
		position = self.global_position
		velocity = self.velocity
		x, y = float(position.x), float(position.y)
		vx, vy = float(velocity.x), float(velocity.y)
		if x < min_x + radius:
			x = min_x + radius
			if vx < 0.0:
				vx = 0.0
		elif x > max_x - radius:
			x = max_x - radius
			if vx > 0.0:
				vx = 0.0
		if y < min_y + radius:
			y = min_y + radius
			if vy < 0.0:
				vy = 0.0
		elif y > max_y - radius:
			y = max_y - radius
			if vy > 0.0:
				vy = 0.0
		self.global_position = Vector2.new3(x, y)
		self.velocity = Vector2.new3(vx, vy)

	@private
	def _start_dash(self, box) -> None:
		# a dash can't be interrupted by another dash
		if self._dash_time_left > 0.0:
			return
		self._dash_direction = self._get_aim_direction()
		self._dash_time_left = self.dash_duration
		self._dash_box = box
		box.activate()

	@private
	def _update_dash(self) -> None:
		self.velocity = self._dash_direction * float(self.dash_speed)
		self._move()
		self._dash_time_left -= TICK
		if self._dash_time_left <= 0.0:
			self._dash_box.deactivate()
			self._dash_box = None
			# drop back to normal top speed so the player doesn't keep gliding at dash speed
			self.velocity = self._dash_direction * float(self.max_speed)

	@private
	def _update_box_timers(self) -> None:
		if self._sweep_time_left > 0.0:
			self._sweep_time_left -= TICK
			if self._sweep_time_left <= 0.0:
				self._sweep_hitbox.deactivate()
		if self._guard_time_left > 0.0:
			self._guard_time_left -= TICK
			if self._guard_time_left <= 0.0:
				self._guard_nullbox.deactivate()

	@private
	def _get_aim_direction(self) -> Vector2:
		to_cursor = self._cursor - self.global_position
		# with the cursor right on the player there is no direction to take, so keep the last one
		if to_cursor.length() < 0.001:
			return self._dash_direction
		return to_cursor.normalized()
