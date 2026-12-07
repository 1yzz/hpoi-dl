import multiprocessing


def main() -> None:
    multiprocessing.freeze_support()
    # Imported here so image worker processes never load the GUI toolkit.
    from hpoi_dl.gui import run

    raise SystemExit(run())


if __name__ == "__main__":
    main()
