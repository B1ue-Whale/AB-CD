"""One end of a connection over UDP: what is sent to and received from a single remote host.

UDP only delivers separate datagrams, and not always. This adds the parts of a connection the
server and client rely on (see net/protocol.py): reliable messages are sent again until they
are acknowledged and are handed over in the order they were sent, and a remote host that has
gone silent is given up on.

The socket belongs to the caller, which passes in each datagram that arrives. Nothing here
blocks or uses threads; call `update()` regularly.
"""
import time

from net.protocol import Msg, ProtocolError, decode_datagram, encode_datagram

RESEND_INTERVAL = 0.2  # seconds after which reliable messages that are still unacknowledged are sent again
KEEPALIVE_INTERVAL = 1.0  # seconds without sending anything after which a PING shows we are still here
CONNECTION_TIMEOUT = 5.0  # seconds without receiving anything after which the remote host counts as gone
MAX_UNACKED = 256  # a remote host that leaves this many reliable messages unacknowledged is dropped
UNREACHABLE = "nothing is listening at that address"


class Connection:
	def __init__(self, send_datagram):
		"""`send_datagram` is called with the bytes of each datagram for the remote host."""
		self.error: str | None = None  # why the connection died; None while it is alive
		self._send_datagram = send_datagram
		self._sent = 0  # seq of the last reliable message sent
		self._unacked: dict[int, tuple[int, bytes]] = {}  # seq -> (type, body) of those not acknowledged yet
		self._received = 0  # seq of the last reliable message received in order
		self._ack_due = False  # the remote host is waiting to hear that a reliable message arrived
		self._closed_by_remote = False
		self._resend_at = 0.0
		self._last_sent = self._last_received = time.monotonic()

	def send(self, msg_type: int, body: bytes = b"", reliable: bool = True) -> None:
		if self.error is not None:
			return
		if not reliable:
			self._transmit(msg_type, 0, body)
			return
		if not self._unacked:
			self._resend_at = time.monotonic() + RESEND_INTERVAL
		self._sent += 1
		self._unacked[self._sent] = (msg_type, body)
		if len(self._unacked) > MAX_UNACKED:
			self.fail("remote host is not acknowledging messages")
		else:
			self._transmit(msg_type, self._sent, body)

	def receive(self, datagram: bytes) -> tuple[int, bytes] | None:
		"""Take in a datagram from the remote host.

		Returns the (type, body) of the message it brought, or None if there is nothing to act
		on: a PING, or a reliable message that is a repeat or has arrived ahead of its turn.
		Sets `error` if the remote host ended the connection or sent garbage.
		"""
		if self.error is not None:
			return None
		try:
			msg_type, seq, ack, body = decode_datagram(datagram)
		except ProtocolError as exc:
			self.fail(str(exc))
			return None
		if ack > self._sent:
			self.fail("remote host acknowledged a message that was never sent")
			return None
		self._last_received = time.monotonic()
		for acked in [seq_sent for seq_sent in self._unacked if seq_sent <= ack]:
			del self._unacked[acked]
		if msg_type == Msg.BYE:
			self._closed_by_remote = True
			self.fail("connection closed by remote host")
			return None
		if msg_type == Msg.PING:
			return None
		if seq == 0:
			return msg_type, body
		# Also for a repeat: the remote host sent it again because our acknowledgement got lost.
		self._ack_due = True
		if seq != self._received + 1:
			return None  # one that is ahead of its turn is dropped: the remote host will send it again
		self._received = seq
		return msg_type, body

	def update(self) -> None:
		"""Send what is due, and give up on a remote host that has gone silent."""
		if self.error is not None:
			return
		now = time.monotonic()
		if now - self._last_received > CONNECTION_TIMEOUT:
			self.fail("timed out")
			return
		if self._unacked and now >= self._resend_at:
			self._resend_at = now + RESEND_INTERVAL
			for seq, (msg_type, body) in list(self._unacked.items()):
				self._transmit(msg_type, seq, body)
		if self.error is None and (self._ack_due or now - self._last_sent >= KEEPALIVE_INTERVAL):
			self._transmit(Msg.PING, 0, b"")

	def fail(self, reason: str) -> None:
		"""Mark the connection dead. The first reason wins."""
		if self.error is None:
			self.error = reason

	def close(self) -> None:
		"""End the connection. The remote host is told, unless it was the one to end it.

		It is told once and may miss it, in which case it finds out by CONNECTION_TIMEOUT.
		"""
		if not self._closed_by_remote:
			self._transmit(Msg.BYE, 0, b"")
		self.fail("closed")

	def _transmit(self, msg_type: int, seq: int, body: bytes) -> None:
		self._ack_due = False  # every datagram carries the acknowledgement
		self._last_sent = time.monotonic()
		try:
			self._send_datagram(encode_datagram(msg_type, seq, self._received, body))
		except ConnectionError:
			self.fail(UNREACHABLE)  # the remote machine turned an earlier datagram away
		except OSError:
			pass  # not sent, which is no different from sent and lost
