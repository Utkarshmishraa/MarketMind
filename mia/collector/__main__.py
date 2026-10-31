"""``python -m collector`` (the CPU guard runs first inside ``service.main``)."""
from .service import main

if __name__ == "__main__":
    main()
