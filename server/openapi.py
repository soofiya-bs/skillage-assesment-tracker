"""Write the API's OpenAPI description, which the frontend's request types are generated from.

    python -m server.openapi web/openapi.json

`npm run types` runs this and then openapi-typescript, which turns it into web/src/lib/openapi.d.ts.
CI regenerates that file and fails when it differs from the committed one, so a change to a
request model in server/schemas.py shows up as a type error in the page that sends it.
"""
import json
import sys
from pathlib import Path


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from .app import app
    text = json.dumps(app.openapi(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    if argv:
        Path(argv[0]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
