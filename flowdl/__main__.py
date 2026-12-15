import sys

from .service import open_argument

args = [a for a in sys.argv[1:] if a != "--background"]
item = open_argument(sys.argv[1:])
if item:  # a magnet link or a .torrent file
    from .service import run

    run(open_item=item)
elif args:
    from .cli import main as cli_main

    sys.exit(cli_main(args))
else:
    from .service import run

    run(background="--background" in sys.argv[1:])
