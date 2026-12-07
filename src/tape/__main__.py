"""Entry point: `tape`."""

from __future__ import annotations

from .audio import make_engine
from .config import load_config
from .storage import Storage
from .ui.app import TapeApp


def main() -> None:
    config = load_config()
    storage = Storage(config.storage_dir)
    engine = make_engine(config)
    app = TapeApp(config=config, storage=storage, engine=engine)
    app.run()


if __name__ == "__main__":
    main()
