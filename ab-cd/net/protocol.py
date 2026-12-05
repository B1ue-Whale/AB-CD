"""Wire format shared by the UDP server and client.

Every message is one UDP datagram, big-endian:

	u8 type | u32 seq | u32 ack | body

UDP may lose a datagram, deliver it twice, or deliver it after one that was sent later. Messages
that must arrive are sent reliably: per direction they are numbered 1, 2, 3... in `seq`, sent
again until the remote host acknowledges them, and handed over in that order. `ack` is the
number of the last such message the sender has received in order; every datagram carries it.
The other messages have `seq` 0 and are sent once, so they may get lost or arrive out of order.
"""
import struct
from enum import IntEnum

_HEADER = struct.Struct("!BII")

DEFAULT_PORT = 7777
PROTOCOL_VERSION = 3
MAX_DATAGRAM_SIZE = 1200  # header + body; small enough to cross the internet in one piece
MAX_PAYLOAD_SIZE = MAX_DATAGRAM_SIZE - _HEADER.size - 1  # DATA spends one more byte on the peer id
BROADCAST = 0  # DATA target meaning "every other peer"; real peer ids are 1..255


class Msg(IntEnum):
	# Sent reliably, unless it says otherwise.
	HELLO = 1  # client -> server: HELLO_BODY; the first thing a client sends
	WELCOME = 2  # server -> client: u8 id assigned to the client, then one u8 per peer already present
	REFUSED = 3  # server -> client, not reliable: utf-8 reason; the answer to a HELLO the server turns down
	PEER_JOINED = 4  # server -> client: u8 peer id
	PEER_LEFT = 5  # server -> client: u8 peer id
	# Not reliable. client -> server: u8 target id + payload; server -> client: u8 sender id + payload.
	# The payload is never empty: py4godot crashes the engine when an empty PackedByteArray is
	# read back into Python, which is how net_client hands payloads to the game.
	DATA = 6
	# Matchmaking. A client is idle, then queued, then in a match with one opponent:
	QUEUE = 7  # client -> server: no body; put me in the queue for a match
	MATCH_FOUND = 8  # server -> client: u8 id of the opponent the client is now in a match with
	READY = 9  # client -> server: no body; I have loaded the match I was put in
	MATCH_START = 10  # server -> client: u8 opponent id; both players are ready, so play begins now
	# Not reliable, no body. Upkeep of the connection itself:
	PING = 11  # sent when nothing else is going out, to carry `ack` and to show the sender is still there
	BYE = 12  # the sender has ended the connection


HELLO_BODY = struct.pack("!4sH", b"ABCD", PROTOCOL_VERSION)


class ProtocolError(Exception):
	"""The datagram is not one this protocol produces."""


def encode_datagram(msg_type: int, seq: int, ack: int, body: bytes = b"") -> bytes:
	return _HEADER.pack(msg_type, seq, ack) + body


def decode_datagram(datagram: bytes) -> tuple[int, int, int, bytes]:
	"""Split a datagram into (type, seq, ack, body)."""
	if not _HEADER.size <= len(datagram) <= MAX_DATAGRAM_SIZE:
		raise ProtocolError(f"invalid datagram length {len(datagram)}")
	return (*_HEADER.unpack_from(datagram), datagram[_HEADER.size :])
