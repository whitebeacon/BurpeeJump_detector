"""Camera-only desktop entry point. Shared UI and training engine live in ui.py."""
from ui import main


if __name__ == "__main__":
    raise SystemExit(main(camera_only=True))
