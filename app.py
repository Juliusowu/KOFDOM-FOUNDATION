"""Entry point for the KOFDOM Foundation website.

Local development:   python app.py
Flask CLI:           flask --app app run
Production (WSGI):   gunicorn "app:app"
"""

import os

from kofdom import create_app

app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")
    debug = os.environ.get("FLASK_DEBUG", "0").strip().lower() in ("1", "true", "yes")

    print()
    print("==========================================")
    print("       KOFDOM FOUNDATION APP")
    print("==========================================")
    print()
    print(f"Website: http://{host}:{port}")
    print(f"Admin:   http://{host}:{port}/admin/login")
    print()
    print("==========================================")
    print()

    app.run(host=host, port=port, debug=debug)
