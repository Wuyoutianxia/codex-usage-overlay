"""Windows portable distribution entry point."""
import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--watch"]:
        from watch_codex import main
    else:
        from overlay import main
    main()
