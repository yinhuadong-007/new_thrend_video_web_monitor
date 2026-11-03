from pathlib import Path

from sitemap_monitor.web import create_app


app = create_app(Path("data") / "monitor.db")


if __name__ == "__main__":
    app.run(debug=False, port=5000)
