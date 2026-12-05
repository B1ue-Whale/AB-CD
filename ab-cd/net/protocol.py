"""Wire format shared by the TCP server and client.

Every message is one frame, big-endian:

	u32 length | u8 type | body        (length counts the type byte and the body)
"""
import struct
from enum import IntEnum

DEFAULT_PORT = 7777
PROTOCOL_VERSION = 2
MAX_FRAME_SIZE = 1 << 20  # largest type + body a peer may send; bigger frames drop the connection
MAX_PAYLOAD_SIZE = MAX_FRAME_SIZE - 2  # DATA spends one byte on the type and one on the peer id
BROADCAST = 0  # DATA target meaning "every other peer"; real peer ids are 1..255


class Msg(IntEnum):
	HELLO = 1  # client -> server: HELLO_BODY
	WELCOME = 2  # server -> client: u8 id assigned to the client, then one u8 per peer already present
	REFUSED = 3  # server -> client: utf-8 reason; the server closes the connection afterwards
	PEER_JOINED = 4  # server -> client: u8 peer id
	PEER_LEFT = 5  # server -> client: u8 peer id
	# client -> server: u8 target id + payload; server -> client: u8 sender id + payload.
	# The payload is never empty: py4godot crashes the engine when an empty PackedByteArray is
	# read back into Python, which is how net_client hands payloads to the game.
	DATA = 6
	# Matchmaking. A client is idle, then queued, then in a match with one opponent:
	QUEUE = 7  # client -> server: no body; put me in the queue for a match
	MATCH_FOUND = 8  # server -> client: u8 id of the opponent the client is now in a match with
	READY = 9  # client -> server: no body; I have loaded the match I was put in
	MATCH_START = 10  # server -> client: u8 opponent id; both players are ready, so play begins now


HELLO_BODY = struct.pack("!4sH", b"ABCD", PROTOCOL_VERSION)

_LENGTH = struct.Struct("!I")


class ProtocolError(Exception):
	"""The byte stream is not a valid sequence of frames."""


def encode_frame(msg_type: int, body: bytes = b"") -> bytes:
	return _LENGTH.pack(len(body) + 1) + bytes([msg_type]) + body


def decode_frames(buffer: bytearray) -> list[tuple[int, bytes]]:
	"""Remove every complete frame from the front of `buffer` and return them as (type, body)."""
	frames = []
	while len(buffer) >= _LENGTH.size:
		(length,) = _LENGTH.unpack_from(buffer)
		if not 1 <= length <= MAX_FRAME_SIZE:
			raise ProtocolError(f"invalid frame length {length}")
		end = _LENGTH.size + length
		if len(buffer) < end:
			break
		frames.append((buffer[_LENGTH.size], bytes(buffer[_LENGTH.size + 1 : end])))
		del buffer[:end]
	return frames
