"""
Both players must start from the same game state and use the same three constants below.
"""
import struct

MAX_ROLLBACK_FRAMES = 8  # most frames the local player may run ahead of the remote one, so the most ever resimulated
FRAME_ADVANTAGE_LIMIT = 3  # how lopsided the two players' frame advantages may get before the local player waits
INITIAL_FRAME = 0

INPUT_MESSAGE = 1  # first byte of every message a session sends
_HEADER = struct.Struct("!BIh")  # INPUT_MESSAGE, frame, sender's frame advantage; the input bytes follow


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

		Messages must arrive complete and in the order they were sent.
		"""
		self.local_frame = initial_frame  # latest frame simulated here
		self.remote_frame = initial_frame  # latest frame whose input arrived from the remote player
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
		self._oldest_frame = initial_frame  # nothing older than this is stored

	def receive(self, message: bytes) -> None:
		"""[Update Network] Take in one message from the remote player. Raises RollbackError if it is invalid."""
		try:
			message_type, frame, frame_advantage = _HEADER.unpack_from(message)
		except struct.error:
			raise RollbackError("malformed message from remote player") from None
		if message_type != INPUT_MESSAGE:
			raise RollbackError(f"unknown message type {message_type} from remote player")
		if frame != self.remote_frame + 1:
			raise RollbackError(f"expected input for frame {self.remote_frame + 1}, got frame {frame}")
		# A remote player that follows [Time Synced] can never be further ahead than this.
		if frame > self.local_frame + self._max_rollback_frames:
			raise RollbackError("remote player is too far ahead")
		self.remote_frame = frame
		self.remote_frame_advantage = frame_advantage
		self._remote_inputs[frame] = self._last_remote_input = message[_HEADER.size :]

	def advance(self) -> bool:
		"""Run one pass of the pseudo code's loop.

		Returns False if the game did not move on to a new frame because the local player is too
		far ahead and has to wait for the remote player.
		"""
		self._update_synchronization()
		if not self._time_synced():
			return False
		# [Normal Update]
		self.local_frame += 1
		local_input = self._game.read_local_input()
		self._local_inputs[self.local_frame] = local_input
		self._send(_HEADER.pack(INPUT_MESSAGE, self.local_frame, self.local_frame - self.remote_frame) + local_input)
		self._simulate(self.local_frame)
		return True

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
			for inputs in (self._local_inputs, self._remote_inputs, self._used_remote_inputs):
				inputs.pop(self._oldest_frame, None)
			self._oldest_frame += 1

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
