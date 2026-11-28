"""Start the demo screen:  python -m app   (then open the address it prints)."""

from app.ui import build_demo, launch_kwargs

if __name__ == "__main__":
    build_demo().queue().launch(inbrowser=True, **launch_kwargs())
