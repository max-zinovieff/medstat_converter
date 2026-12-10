from datetime import timedelta
from pathlib import Path
from threading import BoundedSemaphore

from flask import Flask


def create_app(test_config=None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        APP_VERSION=Path(app.root_path, "VERSION").read_text(encoding="utf-8").strip(),
        MAX_CONTENT_LENGTH=100 * 1024 * 1024,
        CONVERSION_TIMEOUT=120,
        MAX_UPLOAD_FILES=100,
        RESULT_TTL=3600,
        RESULT_DIRECTORY=Path(app.instance_path) / "downloads",
        PRESET_DATABASE=Path(app.instance_path) / "presets" / "rules.sqlite3",
        SESSION_COOKIE_NAME="medstat_editor",
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    app.config.from_prefixed_env(prefix="XLS")
    if test_config is not None:
        app.config.update(test_config)

    directory = Path(app.config["RESULT_DIRECTORY"]).resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    app.config["RESULT_DIRECTORY"] = directory
    app.extensions["conversion_slots"] = BoundedSemaphore(2)
    app.extensions["conversion_progress"] = {}

    from .editor import bp as editor_bp
    from .routes import bp

    app.register_blueprint(editor_bp)
    app.register_blueprint(bp)
    return app
