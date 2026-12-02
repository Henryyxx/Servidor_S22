"""Production entry point for Control Center."""

import os

from waitress import serve

from control_center import create_app


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("CC_BIND", "127.0.0.1")
    port = int(os.environ.get("CC_PORT", "8765"))
    serve(app, host=host, port=port, threads=4, ident="ControlCenter")
