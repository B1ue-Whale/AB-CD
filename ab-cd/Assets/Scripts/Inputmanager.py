from py4godot.methods import private
from py4godot.signals import signal, SignalArg
from py4godot.classes import gdclass
from py4godot.classes.core import Vector2, Vector2i
from py4godot.classes.Node import Node
from py4godot.classes.Input import Input
from py4godot.classes.DisplayServer import DisplayServer
from py4godot.enums.enums import Key, MouseButton

from Assets.Scripts.Playerinput import ABILITY_KEYS, PlayerInput

@gdclass
class Inputmanager(Node):

	# emitted once when one of q, w, e, r goes from released to pressed
	key_pressed = signal([SignalArg("key", str)])
	left_click = signal([SignalArg("world_position", Vector2)])

	def _ready(self) -> None:
		self.add_to_group("input_manager")
		# not named _input: that would shadow Godot's _input(event) callback
		self._godot_input = Input.instance()
		self._display = DisplayServer.instance()
		self._tracked_keys = {
			"q": Key.KEY_Q,
			"w": Key.KEY_W,
			"e": Key.KEY_E,
			"r": Key.KEY_R,
		}
		self._was_down = {name: False for name in self._tracked_keys}
		# keys pressed since the last read_player_input()
		self._unread_presses = set()
		self.left_mouse_down = False
		self.left_mouse_just_pressed = False
		self.mouse_position = self.get_mouse_position()

	def _process(self, delta:float) -> None:
		self.mouse_position = self.get_mouse_position()

		for name, keycode in self._tracked_keys.items():
			is_down = self._godot_input.is_physical_key_pressed(keycode)
			if is_down and not self._was_down[name]:
				self._on_press(name)
			self._was_down[name] = is_down

		is_left_down = self._godot_input.is_mouse_button_pressed(MouseButton.MOUSE_BUTTON_LEFT)
		self.left_mouse_just_pressed = is_left_down and not self.left_mouse_down
		self.left_mouse_down = is_left_down
		if self.left_mouse_just_pressed:
			self.left_click.emit(self.get_world_mouse_position())

	def get_mouse_position(self) -> Vector2i:
		return self._display.mouse_get_position()

	def get_world_mouse_position(self) -> Vector2:
		# screen coordinates can't be used to move 2D nodes, so convert through the viewport's canvas transform
		viewport = self.get_viewport()
		return viewport.get_canvas_transform().affine_inverse() * viewport.get_mouse_position()

	def read_player_input(self) -> PlayerInput:
		# the local player's input for one simulation frame: the cursor and mouse button as they are now,
		# plus every key pressed since the previous call, so a press is handed out exactly once
		cursor = self.get_world_mouse_position()
		pressed = tuple(key for key in ABILITY_KEYS if key in self._unread_presses)
		self._unread_presses.clear()
		return PlayerInput(round(cursor.x), round(cursor.y), self.left_mouse_down, pressed)

	@private
	def _on_press(self, key: str) -> None:
		self._unread_presses.add(key)
		handler = getattr(self, f"on_press_{key}", None)
		if handler is not None:
			handler()
		self.key_pressed.emit(key)

	@private
	def on_press_q(self) -> None:
		print("q pressed")

	@private
	def on_press_w(self) -> None:
		print("w pressed")

	@private
	def on_press_e(self) -> None:
		print("e pressed")

	@private
	def on_press_r(self) -> None:
		print("r pressed")
