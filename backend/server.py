"""Signal SSE streams before Uvicorn starts draining connections."""

import argparse
import uvicorn
from lifecycle import stopping


class Server(uvicorn.Server):
    def run(self, sockets=None):
        try:
            super().run(sockets)
        except KeyboardInterrupt:
            # Uvicorn replays SIGINT after its lifespan and connection drain complete.
            if not self.should_exit or self.force_exit:
                raise

    def handle_exit(self, sig, frame):
        stopping.set()
        super().handle_exit(sig, frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8710)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    Server(
        uvicorn.Config(
            "main:app", host=args.host, port=args.port, access_log=False, timeout_graceful_shutdown=15
        )
    ).run()
