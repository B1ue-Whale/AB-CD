"""
Both players must start from the same game state and use the same three constants below.
"""
import struct

MAX_ROLLBACK_FRAMES = 8  # most frames the local player may run ahead of the remote one, so the most ever resimulated
FRAME_ADVANTAGE_LIMIT = 3  # how lopsided the two players' frame advantages may get before the local player waits
INITIAL_FRAME = 0

INPUT_MESSAGE = 1  # first byte of every message a session sends
# INPUT_MESSAGE, frame of the newest input in the message, sender's frame advantage, newest frame
# the sender has the receiver's input for, number of inputs. The inputs follow, oldest first and
# one per frame, each as its length (_LENGTH) and its bytes.
_HEADER = struct.Struct("!BIhIH")
_LENGTH = struct.Struct("!H")


class RollbackError(Exception):
	"""The remote player sent something a correct session never sends. The session cannot continue."""


class RollbackGame:
	"""What the game provides to a RollbackSession.

	`update` must be deterministic: the same state and the same two inputs have to produce the
	same next state on both machines. It is called again for old frames during a rollback, so
	anything it does besides changing the game state (sounds, logging, signals) repeats too.
	"""

	def read_local_input(self) -> bytes:
		"""Return the local player's input for the next frame. Called once per frame, never during a rollback."""
		raise NotImplementedError

	def predict_remote_input(self, last_remote_input: bytes) -> bytes:
		"""Guess the remote player's input for a frame whose real input has not arrived.

		`last_remote_input` is the newest real one, or b"" before the first one arrives.
		"""
		return last_remote_input

	def update(self, local_input: bytes, remote_input: bytes) -> None:
		"""Advance the game state by one frame."""
		raise NotImplementedError

	def save_state(self) -> object:
		"""Return a snapshot of the game state that later changes to the game do not alter."""
		raise NotImplementedError

	def load_state(self, state: object) -> None:
		"""Put the game back into a state returned by save_state()."""
		raise NotImplementedError


class RollbackSession:
	def __init__(
		self,
		game: RollbackGame,
		send,
		max_rollback_frames: int = MAX_ROLLBACK_FRAMES,
		frame_advantage_limit: int = FRAME_ADVANTAGE_LIMIT,
		initial_frame: int = INITIAL_FRAME,
	):
		"""`send` is called with the bytes of each message for the remote player's `receive()`.

		A message has to arrive whole, but it may get lost, arrive twice or arrive after one that
		was sent later, as happens over UDP. An input is therefore repeated in every message
		until the remote player has acknowledged it. Those are never more than
		2 * max_rollback_frames inputs, and `send` has to be able to carry that many at once.
		"""
		self.local_frame = initial_frame  # latest frame simulated here
		self.remote_frame = initial_frame  # latest frame up to which every input of the remote player has arrived
		self.sync_frame = initial_frame  # latest frame simulated with the remote player's real inputs
		self.remote_frame_advantage = 0  # how far ahead of us the remote player last said it was
		self.rollback_count = 0  # how many times frames had to be resimulated
		self._game = game
		self._send = send
		self._max_rollback_frames = max_rollback_frames
		self._frame_advantage_limit = frame_advantage_limit
		self._local_inputs: dict[int, bytes] = {}
		self._remote_inputs: dict[int, bytes] = {}  # real inputs, as received
		self._used_remote_inputs: dict[int, bytes] = {}  # what each frame was simulated with: real or predicted
		self._last_remote_input = b""
		self._states = {initial_frame: game.save_state()}  # frame -> game state after that frame
		self._oldest_frame = initial_frame  # nothing older than this is stored, except local inputs
		self._acked_frame = initial_frame  # latest frame the remote player has said it has our input for
		self._oldest_local_input = initial_frame  # no local input older than this is stored

	def receive(self, message: bytes) -> None:
		"""[Update Network] Take in one message from the remote player. Raises RollbackError if it is invalid.

		Inputs that arrived before are skipped, and a message that is older than the last one is
		of no use any more, so repeats and late arrivals do no harm.
		"""
		try:
			message_type, frame, frame_advantage, acked_frame, count = _HEADER.unpack_from(message)
			inputs, end = [], _HEADER.size
			for _ in range(count):
				(length,) = _LENGTH.unpack_from(message, end)
				start, end = end + _LENGTH.size, end + _LENGTH.size + length
				inputs.append(message[start:end])
		except struct.error:
			raise RollbackError("malformed message from remote player") from None
		if end != len(message):
			raise RollbackError("malformed message from remote player")
		if message_type != INPUT_MESSAGE:
			raise RollbackError(f"unknown message type {message_type} from remote player")
		if acked_frame > self.local_frame:
			raise RollbackError("remote player acknowledged a frame that was never sent")
		# A remote player that follows [Time Synced] can never be further ahead than this.
		if frame > self.local_frame + self._max_rollback_frames:
			raise RollbackError("remote player is too far ahead")
		new_inputs = frame - self.remote_frame
		# The remote player sends everything from the frame after the last one it knows we have.
		if new_inputs > count:
			raise RollbackError(f"input for frame {self.remote_frame + 1} is missing")
		self._acked_frame = max(self._acked_frame, acked_frame)
		if new_inputs < 0:
			return  # sent before the last message that arrived
		self.remote_frame_advantage = frame_advantage
		for new_input in inputs[count - new_inputs :]:
			self.remote_frame += 1
			self._remote_inputs[self.remote_frame] = self._last_remote_input = new_input

	def advance(self) -> bool:
		"""Run one pass of the pseudo code's loop.

		Returns False if the game did not move on to a new frame because the local player is too
		far ahead and has to wait for the remote player.
		"""
		self._update_synchronization()
		if not self._time_synced():
			# Waiting must not mean going silent: what the remote player is waiting for may be
			# an input of ours that got lost.
			self.send_inputs()
			return False
		# [Normal Update]
		self.local_frame += 1
		self._local_inputs[self.local_frame] = self._game.read_local_input()
		self.send_inputs()
		self._simulate(self.local_frame)
		return True

	def send_inputs(self) -> None:
		"""[Send input to remote client] Send every input the remote player has not acknowledged.

		advance() does this on every pass. Call it instead of advance() to stop running frames
		while the remote player may still be missing inputs for the ones that were run.
		"""
		frames = range(self._acked_frame + 1, self.local_frame + 1)
		message = _HEADER.pack(
			INPUT_MESSAGE, self.local_frame, self.local_frame - self.remote_frame, self.remote_frame, len(frames)
		)
		for frame in frames:
			local_input = self._local_inputs[frame]
			message += _LENGTH.pack(len(local_input)) + local_input
		self._send(message)

	def _update_synchronization(self) -> None:
		# [Determine the sync_frame]
		final_frame = min(self.remote_frame, self.local_frame)
		self.sync_frame = next(
			(
				frame - 1
				for frame in range(self.sync_frame + 1, final_frame + 1)
				if self._used_remote_inputs[frame] != self._remote_inputs[frame]
			),
			final_frame,
		)
		# [Rollback Condition]: true exactly when a prediction turned out wrong.
		if self.local_frame > self.sync_frame and self.remote_frame > self.sync_frame:
			# [Execute Rollbacks]
			self.rollback_count += 1
			self._game.load_state(self._states[self.sync_frame])
			for frame in range(self.sync_frame + 1, self.local_frame + 1):
				self._simulate(frame)
		# Nothing before sync_frame is ever needed again.
		while self._oldest_frame < self.sync_frame:
			del self._states[self._oldest_frame]
			for inputs in (self._remote_inputs, self._used_remote_inputs):
				inputs.pop(self._oldest_frame, None)
			self._oldest_frame += 1
		# A local input also has to stay until the remote player has it, so that it can be sent again.
		while self._oldest_local_input < min(self.sync_frame, self._acked_frame):
			self._local_inputs.pop(self._oldest_local_input, None)
			self._oldest_local_input += 1

	def _time_synced(self) -> bool:
		local_frame_advantage = self.local_frame - self.remote_frame
		frame_advantage_difference = local_frame_advantage - self.remote_frame_advantage
		return (
			local_frame_advantage < self._max_rollback_frames
			and frame_advantage_difference <= self._frame_advantage_limit
		)

	def _simulate(self, frame: int) -> None:
		# [Update Input]
		remote_input = self._remote_inputs.get(frame)
		if remote_input is None:
			remote_input = self._game.predict_remote_input(self._last_remote_input)
		self._used_remote_inputs[frame] = remote_input
		# [Update Game]
		self._game.update(self._local_inputs[frame], remote_input)
		# [Store Game State]
		self._states[frame] = self._game.save_state()
