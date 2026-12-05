"""The dedicated server: the one process every player connects to.

It queues players, pairs them into matches and relays their input to each other (see
net/udp_server.py). It needs Python only, not Godot. Run it from the project folder, the one
with project.godot in it:

	python -m net.dedicated_server [--port PORT] [--bind ADDRESS] [--max-peers COUNT]

Stop it with Ctrl+C.
"""
import argparse
import sys
import time

from net.protocol import DEFAULT_PORT
from net.udp_server import UdpServer

# Longest the server sleeps when no datagram arrives. Only in between does it send reliable
# messages again, notice clients that have gone silent, and notice Ctrl+C.
WAIT_TIMEOUT = 0.05


def main() -> None:
	parser = argparse.ArgumentParser(description="AB/CD dedicated server: matchmaking and relay for the game's clients.")
	parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="UDP port to listen on (default: %(default)s)")
	parser.add_argument(
		"--bind",
		default="0.0.0.0",
		metavar="ADDRESS",
		help='IPv4 address to listen on; "127.0.0.1" accepts clients on this machine only (default: every interface)',
	)
	parser.add_argument(
		"--max-peers",
		type=int,
		default=64,
		metavar="COUNT",
		help="most clients connected at once, 1 to 255 (default: %(default)s)",
	)
	args = parser.parse_args()

	server = UdpServer()
	try:
		server.start(args.port, args.max_peers, args.bind)
	except (OSError, OverflowError, ValueError) as exc:
		sys.exit(f"cannot listen on {args.bind}:{args.port}: {exc}")
	_log(f"listening on UDP {args.bind}:{server.port} for up to {args.max_peers} clients")
	try:
		while True:
			server.wait(WAIT_TIMEOUT)
			for name, peer_id in server.poll():
				_log(f"peer {peer_id} {'connected' if name == 'peer_connected' else 'disconnected'}")
	except KeyboardInterrupt:
		_log("stopped")
	finally:
		server.stop()


def _log(text: str) -> None:
	print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


if __name__ == "__main__":
	main()
