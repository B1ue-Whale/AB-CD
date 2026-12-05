"""One player's input for one simulation frame, and its form on the network."""
import struct
from dataclasses import dataclass

ABILITY_KEYS = ("q", "w", "e", "r")

_MOUSE_HELD = 1
_FORMAT = struct.Struct("!Bhh")  # bit 0: mouse held, bits 1-4: q w e r pressed; cursor x; cursor y
_CURSOR_LIMIT = 32767  # largest coordinate the format can carry


@dataclass(frozen=True)
class PlayerInput:
	cursor_x: int = 0  # world position of the mouse cursor, in whole pixels
	cursor_y: int = 0
	mouse_held: bool = False  # left mouse button is down
	pressed: tuple[str, ...] = ()  # ability keys that went down since the previous frame

	def encode(self) -> bytes:
		buttons = _MOUSE_HELD if self.mouse_held else 0
		for bit, key in enumerate(ABILITY_KEYS, start=1):
			if key in self.pressed:
				buttons |= 1 << bit
		return _FORMAT.pack(buttons, _clamp(self.cursor_x), _clamp(self.cursor_y))

	@staticmethod
	def decode(data: bytes) -> "PlayerInput":
		"""Inverse of encode(). Anything that is not an encoded input, such as b"", gives an idle input."""
		if len(data) != _FORMAT.size:
			return PlayerInput()
		buttons, cursor_x, cursor_y = _FORMAT.unpack(data)
		pressed = tuple(key for bit, key in enumerate(ABILITY_KEYS, start=1) if buttons & (1 << bit))
		return PlayerInput(cursor_x, cursor_y, bool(buttons & _MOUSE_HELD), pressed)

	def without_presses(self) -> "PlayerInput":
		"""The same cursor and mouse button, with no key going down."""
		return PlayerInput(self.cursor_x, self.cursor_y, self.mouse_held)


def _clamp(coordinate: int) -> int:
	return max(-_CURSOR_LIMIT, min(_CURSOR_LIMIT, coordinate))
